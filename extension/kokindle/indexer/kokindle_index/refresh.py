"""Launch refresh: a full scan only when the documents tree changed; otherwise just the stock reader's progress."""
import hashlib
import os
from pathlib import Path

from . import db, power
from .config import Config, utf8_name


def docs_signature(root: Path) -> str:
    """Digest of every folder's path and mtime (the folders scan walks). Adding, removing or renaming a book
    changes its folder's mtime; replacing a file in place does not (Refresh covers that)."""
    h = hashlib.md5()
    stack = [""]
    while stack:
        rel = stack.pop()
        path = root / rel if rel else root
        try:
            mtime = path.stat().st_mtime_ns
            entries = list(os.scandir(path))
        except OSError:
            h.update(f"{rel}\0error\n".encode("utf-8", "surrogateescape"))
            continue
        h.update(f"{rel}\0{mtime}\n".encode("utf-8", "surrogateescape"))
        for e in sorted(entries, key=lambda e: e.name):
            if e.name.startswith(".") or not utf8_name(e.name) or e.name.endswith(".sdr"):
                continue
            if not rel and e.name == "dictionaries":
                continue
            try:
                if e.is_dir(follow_symlinks=False):
                    stack.append(f"{rel}/{e.name}" if rel else e.name)
            except OSError:
                continue
    return h.hexdigest()


# Bumped when scans change how covers are stored, so an update gets one full scan.
# 1: covers at display size. 2: placeholder cc thumbnails dropped, MOBI covers extracted.
COVERS_VERSION = "2"

# _join_cc rewrites every catalogued row with the same values, so count real differences, not row writes.
_SHOWN = "path, progress, read_state, last_opened, cover, cc_uuid"


def _snapshot(conn) -> dict:
    return {r[0]: tuple(r) for r in conn.execute(f"select {_SHOWN} from books")}


def full_scan(cfg: Config, conn, sig: str | None = None) -> dict:
    """Scan and remember the tree it saw. The signature is taken before the walk, so a change during the scan
    makes the next refresh scan again."""
    from .scan import scan
    sig = docs_signature(cfg.documents) if sig is None else sig
    result = scan(cfg, conn)
    db.set_meta(conn, "docs_signature", sig)
    db.set_meta(conn, "covers_version", COVERS_VERSION)
    conn.commit()
    return result


def refresh(cfg: Config, conn) -> dict:
    s = power.state()
    if not power.awake(s):
        return {"mode": "asleep", "state": s}
    result = _refresh(cfg, conn)
    # Import only when there is something to send: the launch refresh stays free of the sync code.
    if cfg.kosync_path.is_file() and conn.execute("select 1 from kosync_state where pending = 1").fetchone():
        from .kosync import retry_pending
        retried = retry_pending(cfg, conn)  # after the scan: it reads books.kosync_id
        if retried is not None:
            result = {**result, "kosync": retried}
    if conn.execute("select 1 from readest_sessions_pending").fetchone():
        from .readest import retry_sessions
        sessions = retry_sessions(cfg, conn)
        if sessions is not None:
            result = {**result, "readest_sessions": sessions}
    return result


def _refresh(cfg: Config, conn) -> dict:
    sig = docs_signature(cfg.documents)
    if sig != db.get_meta(conn, "docs_signature") or db.get_meta(conn, "covers_version") != COVERS_VERSION:
        return {"mode": "scan", **full_scan(cfg, conn, sig)}
    from .meta_sources import CcIndex
    from .scan import _join_cc, join_converted
    before = _snapshot(conn)
    _join_cc(conn, CcIndex(cfg.cc_db, cfg.documents), cfg)
    join_converted(conn, cfg)
    after = _snapshot(conn)
    changed = sum(1 for k, v in after.items() if before.get(k) != v)
    conn.commit()
    return {"mode": "quick", "changed": changed}
