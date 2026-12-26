import json
import os
import re
import time

from . import db
from .config import Config, IndexerError
from .scan import refresh_book_authors

VIEW_MODES = frozenset({"mosaic", "list"})
SORTS = frozenset({"title", "author", "recent", "added", "progress"})
_FIELDS = ("content_id", "title", "authors_json", "series", "series_index", "orphaned_at")


def _content_id(conn, path: str) -> str:
    row = conn.execute("select content_id from books where path = ?", (path,)).fetchone()
    if row is None:
        raise IndexerError(f"not found: {path}")
    return row[0]


def _upsert(cfg: Config, conn, cid: str, **values) -> None:
    conn.execute("insert or ignore into overrides(content_id) values (?)", (cid,))
    conn.execute(f"update overrides set {', '.join(k + ' = ?' for k in values)} where content_id = ?",
                 list(values.values()) + [cid])
    conn.execute("delete from overrides where content_id = ? and title is null and authors_json is null "
                 "and series is null", (cid,))
    for (path,) in conn.execute("select path from books where content_id = ?", (cid,)).fetchall():
        refresh_book_authors(conn, path)
    conn.commit()
    export_overrides(cfg, conn)


def set_series(cfg: Config, conn, path: str, series: str | None, index: float | None) -> dict:
    """series None removes the override (the file's own series shows); "" or blank is an explicit "no series"
    (stored as '', which hides a series that comes from the file); anything else sets it."""
    cid = _content_id(conn, path)
    series = None if series is None else series.strip()
    _upsert(cfg, conn, cid, series=series, series_index=index if series else None)
    return {"path": path}


def set_authors(cfg: Config, conn, path: str, authors: list[str] | None) -> dict:
    cid = _content_id(conn, path)
    if authors is not None:
        authors = [a.strip() for a in authors if isinstance(a, str) and a.strip()]
    _upsert(cfg, conn, cid, authors_json=None if not authors else json.dumps(authors, ensure_ascii=False))
    return {"path": path}


def _set_folder(conn, folder: str, column: str, value: str) -> dict:
    cur = conn.execute(f"update folders set {column} = ? where path = ?", (value, folder))
    if cur.rowcount == 0:
        raise IndexerError(f"not a folder: {folder}")
    conn.commit()
    return {"path": folder}


def set_view(conn, folder: str, mode: str) -> dict:
    if mode not in VIEW_MODES:
        raise IndexerError(f"invalid view mode: {mode}")
    return _set_folder(conn, folder, "view_mode", mode)


def set_sort(conn, folder: str, sort: str) -> dict:
    if sort not in SORTS:
        raise IndexerError(f"invalid sort: {sort}")
    return _set_folder(conn, folder, "sort", sort)


def touch(conn, path: str) -> dict:
    now = int(time.time())
    cur = conn.execute("update books set last_opened = ? where path = ?", (now, path))
    if cur.rowcount == 0:
        raise IndexerError(f"not found: {path}")
    conn.commit()
    return {"path": path, "last_opened": now}


def _localtime() -> time.struct_time:
    return time.localtime()


def atomic_write(dest, text: str) -> None:
    tmp = dest.with_name(dest.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, dest)


_DAILY = re.compile(r"overrides-\d{8}\.json")
DAILY_KEEP = 7


def _daily_copy(cfg: Config, text: str) -> None:
    """One copy per day, rewritten by later edits that day; the newest DAILY_KEEP are kept."""
    folder = cfg.state / "backup"
    folder.mkdir(exist_ok=True)
    atomic_write(folder / time.strftime("overrides-%Y%m%d.json", _localtime()), text)
    names = sorted(p.name for p in folder.iterdir() if _DAILY.fullmatch(p.name))
    for name in names[:-DAILY_KEEP]:
        (folder / name).unlink(missing_ok=True)


def export_overrides(cfg: Config, conn) -> None:
    rows = [dict(zip(_FIELDS, r)) for r in
            conn.execute(f"select {', '.join(_FIELDS)} from overrides order by content_id")]
    text = json.dumps(rows, ensure_ascii=False, indent=1)
    atomic_write(cfg.state / "overrides.json", text)
    try:
        _daily_copy(cfg, text)
    except OSError:
        pass  # the dated copy is a convenience; the edit itself is already saved


def import_overrides(conn, cfg: Config) -> None:
    src = cfg.state / "overrides.json"
    try:
        rows = json.loads(src.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    for r in rows if isinstance(rows, list) else []:
        if isinstance(r, dict) and isinstance(r.get("content_id"), str):
            conn.execute(f"insert or replace into overrides({', '.join(_FIELDS)}) values "
                         f"({', '.join('?' * len(_FIELDS))})", [r.get(k) for k in _FIELDS])
    conn.commit()


