"""EPUB/CBZ -> MOBI6 (EPUB: KF8 unless KOKINDLE_KF8=0) for the stock reader, cached by content id
under <state>/converted/."""
import contextlib
import fcntl
import os
import re
import sys
import zipfile
import zlib
from pathlib import Path, PurePosixPath

from . import epub, kf8, kf8_html, mobi, mobi_html, posmap
from .config import Config, IndexerError

# Bump to re-convert every book on its next open. The file name stays, so the reader's .sdr
# (reading position) next to it survives.
VERSION = 6
# KF8 output is <id>.azw3: the reader rejects KF8 bytes named .mobi.
KF8_STAMP = "8-kf8"  # 8: writes <id>.posmap


CONVERTIBLE = {".epub", ".cbz"}
_PAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif"}


def _natural(name: str):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]


def _comic_pages(z: zipfile.ZipFile) -> tuple[bytes, list, int]:
    """CBZ: one image per page in natural file order; the first page is the cover.
    Pages are (size, read) pairs so they are read one at a time while writing."""
    infos = sorted((i for i in z.infolist()
                    if PurePosixPath(i.filename).suffix.lower() in _PAGE_EXTS and not i.filename.startswith("__MACOSX/")
                    and not PurePosixPath(i.filename).name.startswith(".")), key=lambda i: _natural(i.filename))
    if not infos:
        raise IndexerError("CBZ has no pages")
    if bad := next((i for i in infos if not epub.zip_readable(i)), None):
        raise epub.unreadable_member(bad.filename)
    pages = "<mbp:pagebreak/>".join(f'<p align="center"><img recindex="{i:05d}" /></p>'
                                    for i in range(1, len(infos) + 1))
    images = [(i.file_size, lambda i=i: z.read(i)) for i in infos]
    return f"<html><head></head><body>{pages}</body></html>".encode(), images, 1


def _write_mobi(f, src: Path, info: dict) -> None:
    title, authors, language = info["title"] or src.stem, info["authors"], "en"
    ident, uid = f"kokindle-{info['content_id']}", mobi.uid_for(info["content_id"])
    try:
        if src.suffix.lower() == ".cbz":
            with zipfile.ZipFile(src) as z:
                html, images, cover = _comic_pages(z)
                mobi.write_mobi(f, html, images, title=title, authors=authors, language=language,
                                cover_index=cover, identifier=ident, uid=uid)
            return
        with epub.open_epub(src) as book:
            if not book.spine:
                raise IndexerError(f"EPUB has no readable chapters: {info['path']}")
            html, images, cover = mobi_html.flatten(book)
            mobi.write_mobi(f, html, images, title=info["title"] or book.title or src.stem,
                            authors=authors or book.authors, language=book.language,
                            cover_index=cover, identifier=ident, uid=uid)
    except (zipfile.BadZipFile, zlib.error, NotImplementedError, EOFError) as e:
        raise IndexerError(f"not a readable book file: {type(e).__name__}: {e}") from e


def _write_kf8(f, src: Path, info: dict, posmap_path: Path | None = None) -> None:
    try:
        with epub.open_epub(src) as book:
            if not book.spine:
                raise IndexerError(f"EPUB has no readable chapters: {info['path']}")
            kb = kf8_html.build(book)
            kb.title = info["title"] or book.title or src.stem
            kb.authors = info["authors"] or book.authors
            kb.identifier = f"kokindle-{info['content_id']}"
            kb.uid = mobi.uid_for(info["content_id"])
            kf8.write_kf8(f, kb)
            if posmap_path is not None:
                _write_posmap(posmap_path, kb.posmap)
    except (zipfile.BadZipFile, zlib.error, NotImplementedError, EOFError) as e:
        raise IndexerError(f"not a readable book file: {type(e).__name__}: {e}") from e


def _write_posmap(path: Path, entries: list) -> None:
    """Sync is optional: a book that opens without its map is better than one that does not open, but a map
    left from an older copy would point at the wrong text, so a failed write removes it."""
    try:
        posmap.write(path, entries)
    except OSError:
        with contextlib.suppress(OSError):
            path.unlink(missing_ok=True)


def converted_dir(cfg: Config) -> Path:
    return cfg.state / "converted"


def book_info(conn, path: str) -> dict:
    """Reads what conversion needs, so the caller can release the index lock before converting."""
    row = conn.execute("select path, content_id, title, authors from v_books where path = ?", (path,)).fetchone()
    if row is None:
        raise IndexerError(f"not found: {path}")
    if PurePosixPath(path).suffix.lower() not in CONVERTIBLE:
        raise IndexerError(f"not an EPUB or CBZ: {path}")
    authors = [a.strip() for a in (row["authors"] or "").split(" & ") if a.strip()]
    return {"path": path, "content_id": row["content_id"], "title": row["title"], "authors": authors}


@contextlib.contextmanager
def _book_lock(path: Path):
    """Serialises conversions of one book across processes (a second tap runs a second convert): the
    waiter then finds the finished copy. A killed holder releases it with its descriptor. The file stays:
    unlinking a lock file races with a waiter that already opened it."""
    with open(path, "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def _remove_dead_tmp(out: Path) -> None:
    """Removes <id>.azw3/.mobi temp files of conversions that were killed (a UI timeout runs no cleanup).
    Called under the book lock, so every other writer of this book is gone: its pid may be reused."""
    stem = out.name.rsplit(".", 1)[0]
    for p in out.parent.glob(f"{stem}.*.tmp"):
        m = re.fullmatch(rf"{re.escape(stem)}\.(?:azw3|mobi|posmap)\.(\d+)\.tmp", p.name)
        if m and int(m[1]) != os.getpid():
            p.unlink(missing_ok=True)


def _publish(out: Path, stamp: Path, version: str, write) -> dict:
    _remove_dead_tmp(out)
    tmp = out.with_name(f"{out.name}.{os.getpid()}.tmp")
    try:
        with open(tmp, "wb") as f:
            write(f)
        os.replace(tmp, out)
    except BaseException:
        tmp.unlink(missing_ok=True)  # never leave partial files behind, e.g. on a full disk
        raise
    stamp.write_text(version)
    return {"out": str(out), "cached": False}


def _is_cached(out: Path, stamp: Path, version: str, src: Path) -> bool:
    return (out.is_file() and out.stat().st_mtime >= src.stat().st_mtime
            and stamp.is_file() and stamp.read_text().strip() == version)


def sdr_state_strict(sdr: Path) -> str | None:
    """Which format the reader's state in <id>.sdr is for (".azw3f" KF8, ".mbs" MOBI6); the newest wins.
    None without an .sdr; raises OSError when it cannot be read."""
    try:
        names = os.listdir(sdr)
    except FileNotFoundError:
        return None
    files = [sdr / n for n in names if (sdr / n).suffix in (".azw3f", ".mbs") and (sdr / n).is_file()]
    return max(files, key=lambda p: p.stat().st_mtime).suffix if files else None


def sdr_state(sdr: Path) -> str | None:
    """sdr_state_strict, with an unreadable .sdr as no state."""
    try:
        return sdr_state_strict(sdr)
    except OSError:
        return None


def _mtime_ns(p: Path) -> int | None:
    try:
        return p.stat().st_mtime_ns
    except OSError:
        return None


def _warn(error: Exception, fallback: str, kind: str = "KF8") -> None:
    print(f"kokindle: {kind} conversion failed, {fallback}: {type(error).__name__}: {error}".replace("\n", " "),
          file=sys.stderr)


def convert_book(cfg: Config, info: dict) -> dict:
    """Each format has its own file and stamp (<id>.version for MOBI6, <id>.kf8.version for KF8), so a
    stale file of the other format is never served and toggling KOKINDLE_KF8 only converts what is missing.
    A book with a MOBI6 copy and a reader state dir (<id>.sdr) holding no state stays on MOBI6 unless a KF8 file
    exists (even a stale one: KF8 is then the format in use, and <id>.sdr is shared).
    MOBI6 state (.mbs newest in <id>.sdr) keeps a book on MOBI6 even without a cached copy of either format;
    KF8 state (.azw3f newest) builds KF8 even when only a MOBI6 copy exists.
    A failed KF8 build leaves "fail-<KF8_STAMP>" in the KF8 stamp: while it is newer than the source, KF8
    is not retried and the cached MOBI6 is served, or the stale KF8 copy if <id>.sdr holds KF8 state (.azw3f). The
    marker is written before the attempt, so a build killed mid-way (UI timeout) also falls back; a
    successful build overwrites it. An OSError (I/O, full disk) is not a build failure: it removes the
    marker, so the next open tries again, and an older copy in the same format is served; without one it is raised. Runs under a per-book lock in converted/ (<id>.lock); a cached hit sets its mtime."""
    out_dir = converted_dir(cfg)
    out_dir.mkdir(parents=True, exist_ok=True)
    lock = out_dir / f"{info['content_id']}.lock"
    with _book_lock(lock):
        r = _convert(cfg.documents / info["path"], out_dir, info)
        if r["cached"]:
            # Marks the open for gc until the UI's touch lands; the copy's mtime gates progress, so not that.
            with contextlib.suppress(OSError):
                os.utime(lock)
        return r


def _convert(src: Path, out_dir: Path, info: dict) -> dict:
    mobi_out = out_dir / f"{info['content_id']}.mobi"
    mobi_stamp = mobi_out.with_suffix(".version")
    done = {"path": info["path"], "cached": True}
    if src.suffix.lower() == ".epub" and os.environ.get("KOKINDLE_KF8", "1") == "1":
        out, stamp = mobi_out.with_suffix(".azw3"), mobi_out.with_suffix(".kf8.version")
        if _is_cached(out, stamp, KF8_STAMP, src):
            return {**done, "out": str(out)}
        sdr = mobi_out.with_suffix(".sdr")
        has_sdr, state = sdr.is_dir(), sdr_state(sdr)
        # MOBI6 state (.mbs newest) stays MOBI6, rebuilt if the cache limit removed the .mobi, so the position
        # stays usable. An .sdr with no state keeps a MOBI6 copy unless a KF8 file (even stale) exists. KF8
        # state (.azw3f) with no .azw3 rebuilds KF8: the MOBI6 copy would open at the start.
        if has_sdr and (state == ".mbs" or (state is None and mobi_out.is_file() and not out.is_file())):
            return _mobi6(mobi_out, mobi_stamp, src, info, done)
        failed = stamp.is_file() and stamp.read_text().strip() == f"fail-{KF8_STAMP}"
        error = None
        if not (failed and stamp.stat().st_mtime >= src.stat().st_mtime):
            try:
                stamp.write_text(f"fail-{KF8_STAMP}")
            except OSError:
                pass
            pos = out.with_suffix(".posmap")
            pos_before = _mtime_ns(pos)
            try:
                return {**done, **_publish(out, stamp, KF8_STAMP, lambda f: _write_kf8(f, src, info, pos))}
            except OSError as e:
                with contextlib.suppress(OSError):
                    stamp.unlink(missing_ok=True)
                if not out.is_file():
                    raise
                if _mtime_ns(pos) != pos_before:  # the map of the unpublished build does not fit the old copy
                    with contextlib.suppress(OSError):
                        pos.unlink(missing_ok=True)
                _warn(e, "using the previous KF8 copy")
                return {**done, "out": str(out)}
            except Exception as e:
                error = e
        if out.is_file() and state == ".azw3f":  # KF8 state: a MOBI6 copy would open at the wrong place
            if error is not None:
                _warn(error, "using the previous KF8 copy")
            return {**done, "out": str(out)}
        # An IndexerError is the source being unreadable, which MOBI6 then raises too: warn only if it is not.
        if error is not None and not isinstance(error, IndexerError):
            _warn(error, "using MOBI6")
        r = _mobi6(mobi_out, mobi_stamp, src, info, done)
        if isinstance(error, IndexerError):
            _warn(error, "using MOBI6")
        return r
    return _mobi6(mobi_out, mobi_stamp, src, info, done)


def _mobi6(mobi_out: Path, mobi_stamp: Path, src: Path, info: dict, done: dict) -> dict:
    if _is_cached(mobi_out, mobi_stamp, str(VERSION), src):
        return {**done, "out": str(mobi_out)}
    mobi_out.parent.mkdir(parents=True, exist_ok=True)
    try:
        return {**done, **_publish(mobi_out, mobi_stamp, str(VERSION), lambda f: _write_mobi(f, src, info))}
    except OSError as e:
        if not mobi_out.is_file():
            raise
        _warn(e, "using the previous MOBI6 copy", "MOBI6")
        return {**done, "out": str(mobi_out)}
