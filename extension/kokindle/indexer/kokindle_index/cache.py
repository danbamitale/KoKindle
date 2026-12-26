"""Limit on converted/: removes the copies of books gone from the index and leftover MOBI6 copies, then
evicts the least recently opened books while the folder is over the cap. Each book is handled only while
its convert lock (<id>.lock) is free; a busy book is skipped this run."""
import contextlib
import fcntl
import os
import re
import shutil
import stat
import time
from pathlib import Path

from .config import Config, IndexerError
from .convert import KF8_STAMP, converted_dir, sdr_state_strict

DEFAULT_CAP_MB = 2048
RECENT_S = 86400
_ENTRY = re.compile(r"([^.]+)\.(mobi|azw3|version|kf8\.version|posmap|sdr|lock|(?:azw3|mobi|posmap)\.\d+\.tmp)")


def cap_bytes() -> int:
    raw = os.environ.get("KOKINDLE_CACHE_MAX_MB", str(DEFAULT_CAP_MB))
    if not re.fullmatch(r"[0-9]+", raw):
        raise IndexerError(f"invalid KOKINDLE_CACHE_MAX_MB: {raw}")
    return int(raw) * 1024 * 1024


def read_index(conn) -> dict[str, int | None]:
    """content id -> newest last_opened of its rows (None: never opened)."""
    return {r[0]: r[1] for r in conn.execute("select content_id, max(last_opened) from books group by content_id")}


def _entries(out: Path) -> dict[str, list[Path]]:
    found: dict[str, list[Path]] = {}
    try:
        names = os.listdir(out)
    except FileNotFoundError:
        return found
    for name in names:
        if m := _ENTRY.fullmatch(name):
            found.setdefault(m[1], []).append(out / name)
    return found


def _size(p: Path) -> int:
    try:
        st = os.lstat(p)
    except OSError:
        return 0
    if stat.S_ISREG(st.st_mode):
        return st.st_size
    if not stat.S_ISDIR(st.st_mode):
        return 0
    total = 0
    for root, _dirs, files in os.walk(p):
        for f in files:
            with contextlib.suppress(OSError):
                st = os.lstat(os.path.join(root, f))
                total += st.st_size if stat.S_ISREG(st.st_mode) else 0
    return total


def _remove(p: Path) -> int:
    size = _size(p)
    if p.is_dir() and not p.is_symlink():
        shutil.rmtree(p)
    else:
        p.unlink(missing_ok=True)
    return size


def _read(p: Path) -> str | None:
    try:
        return p.read_text().strip()
    except OSError:
        return None


@contextlib.contextmanager
def _try_lock(path: Path):
    """Yields whether the book's convert lock was taken; never waits. A lock this creates gets mtime 0, so
    it does not look like a recent open to _fresh."""
    try:
        os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
        created = True
    except FileExistsError:
        created = False
    with open(path, "a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            held = False
        else:
            held = True
            if created:  # under the lock, so it cannot undo a convert's touch
                os.utime(path, (0, 0))
        yield held


def _is_tmp(p: Path) -> bool:
    return p.name.endswith(".tmp")


_UNREADABLE = "unreadable"


def _state(out: Path, cid: str) -> str | None:
    """convert's sdr_state, but an .sdr that cannot be read is _UNREADABLE: gc then keeps the book."""
    try:
        return sdr_state_strict(out / f"{cid}.sdr")
    except OSError:
        return _UNREADABLE


def _mobi6_unused(out: Path, cid: str) -> bool:
    """convert serves the current KF8 copy unless the reader's newest state is MOBI6 (.mbs)."""
    return ((out / f"{cid}.mobi").is_file() and (out / f"{cid}.azw3").is_file()
            and _read(out / f"{cid}.kf8.version") == KF8_STAMP and _state(out, cid) not in (".mbs", _UNREADABLE))


def _unrebuildable(out: Path, cid: str) -> bool:
    """convert could not rebuild the copy in the format the .sdr state needs: KF8 state with a fail marker
    gets MOBI6 on rebuild, so the stale .azw3 is the only usable copy. An unreadable .sdr is not known safe."""
    state = _state(out, cid)
    return state == _UNREADABLE or (state == ".azw3f" and (out / f"{cid}.azw3").is_file()
                                    and (_read(out / f"{cid}.kf8.version") or "").startswith("fail-"))


def _fresh(out: Path, cid: str, since: float) -> bool:
    """A copy written since then shows an open the index may not know yet (stock Library opens); a lock
    touched since then shows a cached open (convert sets its mtime)."""
    for name in (f"{cid}.azw3", f"{cid}.mobi", f"{cid}.lock"):
        with contextlib.suppress(OSError):
            if os.lstat(out / name).st_mtime >= since:
                return True
    return False


def _evictable(out: Path, cid: str) -> list[Path]:
    """Everything but the reader's state (.sdr), the lock, and a KF8 fail marker (it may be set by hand
    to keep the book on MOBI6)."""
    kf8_stamp = out / f"{cid}.kf8.version"
    keep_stamp = (_read(kf8_stamp) or "").startswith("fail-")
    return [p for p in _entries(out).get(cid, [])
            if not p.name.endswith((".sdr", ".lock")) and not (keep_stamp and p == kf8_stamp)]


def gc(cfg: Config, index: dict[str, int | None], *, protect: str | None = None, orphans: bool = True,
       now: int | None = None) -> dict:
    """index is read_index(). orphans=False (or an empty index) keeps the files of books not in the index:
    only a fresh, non-empty index may say a book is gone. protect is the book being opened now.
    An OSError on one book skips the rest of that book and counts in "errors"."""
    now = int(time.time()) if now is None else now
    cap = cap_bytes()
    out = converted_dir(cfg)
    skip_orphans = not orphans or not index
    kf8_on = os.environ.get("KOKINDLE_KF8", "1") == "1"
    freed = removed = errors = kept = 0

    def drop(p: Path) -> None:
        nonlocal freed
        freed += _remove(p)

    for cid, paths in sorted(_entries(out).items()):
        live = cid in index
        if not live and skip_orphans:
            continue
        lock = out / f"{cid}.lock"
        try:
            with _try_lock(lock) as held:
                if not held:
                    continue
                if not live:
                    for p in paths:
                        if p != lock:
                            drop(p)
                    drop(lock)
                    removed += 1
                    continue
                for p in paths:
                    if _is_tmp(p):
                        drop(p)
                if kf8_on and _mobi6_unused(out, cid):
                    drop(out / f"{cid}.mobi")
                    drop(out / f"{cid}.version")
        except OSError:
            errors += 1

    size = _size(out)
    evicted = []
    if size > cap:
        since = now - RECENT_S
        candidates = sorted((cid for cid in _entries(out) if cid in index and cid != protect
                             and (index[cid] is None or index[cid] < since)),
                            key=lambda c: (index[c] is not None, index[c] or 0, c))
        for cid in candidates:
            if size <= cap:
                break
            before = freed
            try:
                with _try_lock(out / f"{cid}.lock") as held:
                    if not held or _fresh(out, cid, since):
                        continue
                    if _unrebuildable(out, cid):
                        kept += 1
                        continue
                    files = _evictable(out, cid)
                    for p in files:
                        drop(p)
                if files:
                    evicted.append(cid)
            except OSError:
                errors += 1
            size -= freed - before
        size = _size(out)

    return {"bytes_freed": freed, "evicted": len(evicted), "evicted_ids": evicted, "orphans_removed": removed,
            "orphans_skipped": skip_orphans, "kept_unrebuildable": kept, "errors": errors, "size": size,
            "cap": cap, "over_cap": size > cap}
