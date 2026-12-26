import json
import os
import sqlite3
import time
from pathlib import Path

from . import db, thumbs
from .config import BOOK_EXTS, ORPHAN_TTL_S, READABLE_EXTS, Config, is_store, utf8_name
from .identity import content_id
from .merge import _state_from_progress, merge
from .meta_names import author_sort_key
from .meta_sources import MOBI_EXTS, CcIndex, extract_cover, extract_mobi_cover, read_koreader, read_opf
from .reader_state import kf8_progress

BATCH = 25


def _walk(root: Path):
    """Yield ('dir', rel), ('error', rel) and ('file', rel, size, mtime) for indexable entries."""
    stack = [""]
    while stack:
        rel_dir = stack.pop()
        yield ("dir", rel_dir)
        try:
            entries = list(os.scandir(root / rel_dir if rel_dir else root))
        except OSError:
            yield ("error", rel_dir)
            continue
        for e in entries:
            if e.name.startswith(".") or not _utf8(e.name):
                continue
            rel = f"{rel_dir}/{e.name}" if rel_dir else e.name
            try:
                if e.is_dir(follow_symlinks=False):
                    if e.name.endswith(".sdr") or (not rel_dir and e.name == "dictionaries"):
                        continue
                    stack.append(rel)
                elif e.is_file(follow_symlinks=False):
                    if e.name.rsplit(".", 1)[-1].lower() not in BOOK_EXTS or "." not in e.name:
                        continue
                    st = e.stat(follow_symlinks=False)
                    yield ("file", rel, st.st_size, st.st_mtime)
            except OSError:
                continue


_utf8 = utf8_name


def _under(rel: str, dirs: set[str]) -> bool:
    return any(d == "" or rel == d or rel.startswith(d + "/") for d in dirs)


def _split(rel: str) -> tuple[str, str]:
    d, _, name = rel.rpartition("/")
    return d, name


def _ext(name: str) -> str:
    return name.rsplit(".", 1)[-1].lower()


def sidecar_mtime(book: Path) -> float | None:
    lua = book.with_name(book.stem + ".sdr") / f"metadata{book.suffix.lower()}.lua"
    try:
        return lua.stat().st_mtime
    except OSError:
        return None


def refresh_book_authors(conn, path: str) -> None:
    """book_authors holds the effective list: override if present, else scanned."""
    row = conn.execute(
        "select b.authors, o.authors_json from books b left join overrides o on o.content_id = b.content_id "
        "where b.path = ?", (path,)).fetchone()
    conn.execute("delete from book_authors where path = ?", (path,))
    if row is None:
        return
    if row["authors_json"] is not None:
        authors = json.loads(row["authors_json"])
    else:
        authors = [a for a in (row["authors"] or "").split(" & ") if a]
    conn.executemany("insert into book_authors(path, author, sort_key, position) values (?, ?, ?, ?)",
                     [(path, a, author_sort_key(a), i) for i, a in enumerate(authors)])


def _metadata(cfg: Config, rel: str, abs_path: Path, cid: str, cc: dict | None, cover: str | None) -> dict:
    ext = _ext(rel)
    opf = read_opf(abs_path) if ext == "epub" else {}
    m = merge(rel, ext, cc, read_koreader(abs_path), opf)
    if not (cover and Path(cover).is_file() and thumbs.plausible_cover(cover)):
        cover = None
        if opf.get("cover_member"):
            dest = cfg.covers / f"{cid}.{opf['cover_ext']}"
            if dest.is_file() or extract_cover(abs_path, opf["cover_member"], dest):
                thumbs.shrink(dest)
                cover = str(dest)
        if cover is None and m.cover and Path(m.cover).is_file() and thumbs.plausible_cover(m.cover):
            cover = m.cover
    return {"title": m.title, "authors": " & ".join(m.authors), "series": m.series,
            "series_index": m.series_index, "meta_source": m.meta_source, "progress": m.progress,
            "read_state": m.read_state, "cover": cover}


_META_COLS = ("title", "authors", "series", "series_index", "meta_source", "progress", "read_state", "cover")


def scan(cfg: Config, conn, now: int | None = None) -> dict:
    started = time.monotonic()
    now = int(time.time()) if now is None else now
    cc = CcIndex(cfg.cc_db, cfg.documents)
    counts = {"added": 0, "updated": 0, "moved": 0, "removed": 0, "skipped": 0}

    dirs, files, failed = [], {}, set()
    for item in _walk(cfg.documents):
        if item[0] == "dir":
            dirs.append(item[1])
        elif item[0] == "error":
            failed.add(item[1])
        else:
            files[item[1]] = (item[2], item[3])

    conn.executemany("insert or ignore into folders(path, parent, name) values (?, ?, ?)",
                     [(d, _split(d)[0] if d else None, _split(d)[1]) for d in dirs])
    seen_dirs = set(dirs)
    conn.executemany("delete from folders where path = ?",
                     [(r[0],) for r in conn.execute("select path from folders").fetchall()
                      if r[0] not in seen_dirs and not _under(r[0], failed)])

    existing = {r["path"]: dict(r) for r in conn.execute("select * from books")}
    by_cid: dict[str, list[str]] = {}
    for p, r in existing.items():
        by_cid.setdefault(r["content_id"], []).append(p)
    # Rows whose file is gone: candidates for move detection, deleted if unclaimed.
    gone = {p for p in existing if p not in files and not _under(p, failed)}

    try:
        db.set_meta(conn, "scan_state", "running")
        db.set_meta(conn, "scan_total", len(files))
        db.set_meta(conn, "scan_done", 0)
        conn.commit()

        # Until one scan has finished, every book is new, so only the file date says when it arrived.
        scanned_before = db.get_meta(conn, "last_scan_at") is not None
        done = 0
        for rel in sorted(files):
            if not conn.in_transaction:
                conn.execute("begin")
            conn.execute("savepoint book")
            try:
                size, mtime = files[rel]
                abs_path = cfg.documents / rel
                cc_row = cc.get(str(abs_path))
                row = existing.get(rel)
                side = sidecar_mtime(abs_path)
                file_changed = row is None or row["size"] != size or row["mtime"] != mtime
                if not file_changed:
                    cc_changed = cc_row is not None and (cc_row["cc_uuid"] != row["cc_uuid"] or (
                        cc_row["progress"] is not None and cc_row["progress"] != row["progress"]))
                    if side != row["sidecar_mtime"] or cc_changed:
                        meta = _metadata(cfg, rel, abs_path, row["content_id"], cc_row, row["cover"])
                        conn.execute(f"update books set {', '.join(c + ' = ?' for c in _META_COLS)}, sidecar_mtime = ? "
                                     "where path = ?", [meta[c] for c in _META_COLS] + [side, rel])
                        refresh_book_authors(conn, rel)
                        counts["updated"] += 1
                else:
                    cid = content_id(abs_path)
                    d, name = _split(rel)
                    src = next((p for p in by_cid.get(cid, []) if p in gone), None) if row is None else None
                    if src is not None:
                        gone.discard(src)
                        conn.execute("update books set path = ?, dir = ?, filename = ?, ext = ?, mtime = ?, moved = 1, "
                                     "store = ? where path = ?", (rel, d, name, _ext(name), mtime, int(is_store(rel)), src))
                        conn.execute("update book_authors set path = ? where path = ?", (rel, src))
                        # Sync choices (link, "Never", last push) follow the book when it was moved outside KoKindle.
                        conn.execute("delete from kosync_state where path = ?", (rel,))
                        conn.execute("update kosync_state set path = ? where path = ?", (rel, src))
                        conn.execute("delete from readest_highlights where path = ?", (rel,))
                        conn.execute("update readest_highlights set path = ? where path = ?", (rel, src))
                        conn.execute("delete from reading_marks where path = ?", (rel,))
                        conn.execute("update reading_marks set path = ? where path = ?", (rel, src))
                        conn.execute("update readest_sessions_pending set path = ? where path = ?", (rel, src))
                        counts["moved"] += 1
                    else:
                        meta = _metadata(cfg, rel, abs_path, cid, cc_row, None)
                        if row is None:
                            conn.execute(
                                "insert into books(path, content_id, dir, filename, ext, size, mtime, readable, store, "
                                f"sidecar_mtime, added_at, {', '.join(_META_COLS)}) values "
                                f"({', '.join('?' * (11 + len(_META_COLS)))})",
                                [rel, cid, d, name, _ext(name), size, mtime, int(_ext(name) in READABLE_EXTS),
                                 int(is_store(rel)), side, now if scanned_before else min(int(mtime), now)]
                                + [meta[c] for c in _META_COLS])
                            counts["added"] += 1
                        else:
                            conn.execute(f"update books set content_id = ?, size = ?, mtime = ?, sidecar_mtime = ?, "
                                         f"kosync_id = null, {', '.join(c + ' = ?' for c in _META_COLS)} where path = ?",
                                         [cid, size, mtime, side] + [meta[c] for c in _META_COLS] + [rel])
                            counts["updated"] += 1
                        refresh_book_authors(conn, rel)
                conn.execute("release book")
            except (OSError, ValueError, sqlite3.Error):
                # One unreadable file (EIO, permissions) must not block indexing the rest.
                conn.execute("rollback to book")
                conn.execute("release book")
                counts["skipped"] += 1
            done += 1
            if done % BATCH == 0:
                db.set_meta(conn, "scan_done", done)
                conn.commit()

        for p in gone:
            conn.execute("delete from books where path = ?", (p,))
            conn.execute("delete from book_authors where path = ?", (p,))
        counts["removed"] = len(gone)

        conn.execute("delete from kosync_state where path not in (select path from books)")
        conn.execute("delete from readest_highlights where path not in (select path from books)")
        conn.execute("delete from reading_marks where path not in (select path from books)")
        conn.execute("delete from readest_sessions_pending where path not in (select path from books)")
        _fill_kosync_ids(conn, cfg)
        _clear_missing_covers(conn)
        _drop_placeholder_covers(conn, cfg)
        thumbs.shrink_covers(cfg.covers)
        thumbs.remove_orphans(cfg.covers, conn)
        _join_cc(conn, cc, cfg)
        _fill_mobi_covers(conn, cfg)
        join_converted(conn, cfg)

        conn.execute("update overrides set orphaned_at = null "
                     "where content_id in (select content_id from books)")
        conn.execute("update overrides set orphaned_at = ? where orphaned_at is null "
                     "and content_id not in (select content_id from books)", (now,))
        conn.execute("delete from overrides where orphaned_at is not null and orphaned_at < ?", (now - ORPHAN_TTL_S,))
        total = conn.execute("select count(*) from books").fetchone()[0]
        ms = int((time.monotonic() - started) * 1000)
        db.set_meta(conn, "scan_done", done)
        db.set_meta(conn, "last_scan_at", now)
        db.set_meta(conn, "last_scan_ms", ms)
        conn.commit()
    finally:
        conn.rollback()
        db.set_meta(conn, "scan_state", "idle")
        conn.commit()
    return {**counts, "total": total, "ms": ms}


def _fill_kosync_ids(conn, cfg: Config) -> None:
    """EPUBs and MOBIs are the books another KOSync app can hold byte-identically (the MOBI is read in place);
    covers new, changed and migrated rows."""
    from .kosync_id import partial_md5
    for (p,) in conn.execute("select path from books where ext in ('epub', 'mobi') and kosync_id is null").fetchall():
        try:
            conn.execute("update books set kosync_id = ? where path = ?", (partial_md5(cfg.documents / p), p))
        except OSError:
            pass


def _clear_missing_covers(conn) -> None:
    """Null covers whose file is gone, so the UI (which cannot stat) draws the generated cover.
    One listdir per cover folder, not a stat per book; an unreadable folder keeps its paths."""
    listed: dict[str, set[str] | None] = {}
    gone = []
    for path, cover in conn.execute("select path, cover from books where cover is not null").fetchall():
        folder, name = os.path.split(cover)
        if folder not in listed:
            try:
                listed[folder] = set(os.listdir(folder))
            except (FileNotFoundError, NotADirectoryError):
                listed[folder] = set()
            except OSError:
                listed[folder] = None
        names = listed[folder]
        if names is not None and name not in names:
            gone.append((path,))
    conn.executemany("update books set cover = null where path = ?", gone)


def _drop_placeholder_covers(conn, cfg: Config) -> None:
    """Null stock-placeholder covers (cc.db's 60 x 40 thumbnails) that an earlier scan stored."""
    ours = str(cfg.covers).rstrip("/") + "/"
    bad = [(p,) for p, c in conn.execute("select path, cover from books where cover is not null").fetchall()
           if not c.startswith(ours) and not thumbs.plausible_cover(c)]
    conn.executemany("update books set cover = null where path = ?", bad)


def _fill_mobi_covers(conn, cfg: Config) -> None:
    """MOBI/AZW3 books with no usable cover get the one embedded in the file (DRM and KFX have none)."""
    for path, cid, ext in conn.execute("select path, content_id, ext from books where cover is null").fetchall():
        if ext not in MOBI_EXTS:
            continue
        try:
            dest = next((cfg.covers / f"{cid}.{e}" for e in ("jpg", "png", "gif") if (cfg.covers / f"{cid}.{e}").is_file()),
                        None) or extract_mobi_cover(cfg.documents / path, cfg.covers / cid)
            if dest is not None and not thumbs.plausible_cover(dest):
                dest.unlink(missing_ok=True)
                dest = None
        except OSError:
            continue
        if dest is not None:
            thumbs.shrink(dest)
            conn.execute("update books set cover = ? where path = ?", (str(dest), path))


def _join_cc(conn, cc: CcIndex, cfg: Config) -> None:
    rows = conn.execute("select path, moved, cc_access_seen, last_opened, cover from books").fetchall()
    for r in rows:
        c = cc.get(str(cfg.documents / r["path"]))
        if c is None:
            continue
        access, sets = c["last_access"], {"cc_uuid": c["cc_uuid"]}
        if c["progress"] is not None:
            sets["progress"] = c["progress"]
        if r["moved"]:
            # The stock scanner resets p_lastAccess on re-catalogue; that value is not a real open.
            sets.update(cc_access_seen=access, moved=0)
        elif access is not None and access != r["cc_access_seen"]:
            sets.update(last_opened=access, cc_access_seen=access)
        if not r["cover"] and c["thumbnail"] and Path(c["thumbnail"]).is_file() and thumbs.plausible_cover(c["thumbnail"]):
            sets["cover"] = c["thumbnail"]
        conn.execute(f"update books set {', '.join(k + ' = ?' for k in sets)} where path = ?",
                     list(sets.values()) + [r["path"]])


def join_converted(conn, cfg: Config) -> int:
    """Progress of converted EPUBs from the stock reader's KF8 state; returns rows changed."""
    out = cfg.state / "converted"
    if os.environ.get("KOKINDLE_KF8", "1") != "1":
        return 0  # the reader is served MOBI6, whose state is not this file
    try:
        cids = {n[:-5] for n in os.listdir(out) if n.endswith(".azw3")}
    except OSError:
        return 0
    changed = 0
    rows = conn.execute("select path, content_id, progress, read_state, sidecar_mtime from books "
                        "where ext = 'epub'").fetchall()
    for r in rows:
        if r["content_id"] not in cids:
            continue
        got = kf8_progress(out, r["content_id"])
        if got is None:
            continue
        progress, state_mtime = got
        # A KOReader percent saved after the stock reader's state is the more recent reading.
        if r["sidecar_mtime"] and r["sidecar_mtime"] > state_mtime and \
                read_koreader(cfg.documents / r["path"]).get("progress") is not None:
            continue
        state = _state_from_progress(progress)
        if (r["progress"], r["read_state"]) != (progress, state):
            conn.execute("update books set progress = ?, read_state = ? where path = ?", (progress, state, r["path"]))
            changed += 1
    return changed
