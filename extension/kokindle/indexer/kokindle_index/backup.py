import json
import time

from . import edits
from .config import Config, IndexerError
from .edits import SORTS, VIEW_MODES, _FIELDS
from .scan import refresh_book_authors

FORMAT = "kokindle-backup"
VERSION = 1
_TEXT = ("title", "series")


def _localtime() -> time.struct_time:
    return time.localtime()


def _settings(cfg: Config):
    try:
        data = json.loads(cfg.settings.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def make_backup(cfg: Config, conn):
    data = {
        "format": FORMAT,
        "version": VERSION,
        "overrides": [dict(zip(_FIELDS, r)) for r in
                      conn.execute(f"select {', '.join(_FIELDS)} from overrides order by content_id")],
        "folders": [{"path": r[0], "view_mode": r[1], "sort": r[2]} for r in
                    conn.execute("select path, view_mode, sort from folders order by path")],
        "settings": _settings(cfg),
    }
    folder = cfg.state / "backup"
    folder.mkdir(exist_ok=True)
    stem = time.strftime("kokindle-backup-%Y%m%d-%H%M%S", _localtime())
    dest, n = folder / f"{stem}.json", 1
    while dest.exists():  # a restore saves one right after the file it reads may have been made
        dest, n = folder / f"{stem}-{n}.json", n + 1
    edits.atomic_write(dest, json.dumps(data, ensure_ascii=False, indent=1))
    return dest


def _bad(why: str):
    return IndexerError(f"not a valid KoKindle backup: {why}")


def _opt(row: dict, key: str, types) -> object:
    v = row.get(key)
    if v is not None and (isinstance(v, bool) or not isinstance(v, types)):
        raise _bad(f"overrides.{key} has the wrong type")
    return v


def _override(row) -> list:
    if not isinstance(row, dict) or not isinstance(row.get("content_id"), str):
        raise _bad("an override has no content_id")
    for k in _TEXT:
        _opt(row, k, str)
    _opt(row, "series_index", (int, float))
    _opt(row, "orphaned_at", int)
    aj = _opt(row, "authors_json", str)
    if aj is not None:
        try:
            names = json.loads(aj)
        except ValueError:
            names = None
        if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
            raise _bad("overrides.authors_json is not a JSON array of strings")
    return [row.get(k) for k in _FIELDS]


def _folder(row) -> tuple:
    if (not isinstance(row, dict) or not isinstance(row.get("path"), str)
            or row.get("view_mode") not in VIEW_MODES or row.get("sort") not in SORTS):
        raise _bad("a folder entry is invalid")
    return row["view_mode"], row["sort"], row["path"]


def _load(path: str) -> tuple[list, list]:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        if isinstance(e, ValueError):
            raise _bad("not JSON") from None
        raise IndexerError(f"cannot read {path}: {e.strerror or type(e).__name__}") from None
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise _bad("wrong format")
    if data.get("version") != VERSION or isinstance(data.get("version"), bool):
        raise _bad(f"unsupported version {data.get('version')!r}")
    if not isinstance(data.get("overrides"), list) or not isinstance(data.get("folders"), list):
        raise _bad("overrides and folders must be lists")
    return [_override(r) for r in data["overrides"]], [_folder(r) for r in data["folders"]]


def restore(cfg: Config, conn, path: str) -> dict:
    """Replace the overrides and per-folder prefs with the file's. All or nothing. The current state is
    saved first as a full backup ("previous"): the daily overrides copy is rewritten with the restored data.
    "warning" is set when the restore worked but overrides.json could not be rewritten."""
    overrides, folders = _load(path)
    previous = make_backup(cfg, conn)
    try:
        conn.execute("delete from overrides")
        conn.executemany(f"insert or replace into overrides({', '.join(_FIELDS)}) "
                         f"values ({', '.join('?' * len(_FIELDS))})", overrides)
        conn.execute("update folders set view_mode = 'mosaic', sort = 'title'")
        applied = sum(conn.execute("update folders set view_mode = ?, sort = ? where path = ?", f).rowcount
                      for f in folders)
        for (p,) in conn.execute("select path from books").fetchall():
            refresh_book_authors(conn, p)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    result = {"overrides": len(overrides), "folders": applied, "skipped_folders": len(folders) - applied,
              "previous": str(previous)}
    try:
        edits.export_overrides(cfg, conn)
    except OSError as e:
        result["warning"] = f"restored, but overrides.json could not be updated ({e.strerror or e}); restore again to update it"
    return result
