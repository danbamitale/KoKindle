import os
from pathlib import PurePosixPath

from .config import BOOK_EXTS, Config, IndexerError, is_store
from .meta_names import title_author_from_filename
from .scan import refresh_book_authors

STORE_ERROR = "store books cannot be moved"


FORBIDDEN = '/\\:*?"<>|'


def _check_name(name: str, whole: bool = True) -> str:
    """Errors are shown to the user as is. whole: the name is the entry's full name (not a book's stem)."""
    if not name.strip():
        raise IndexerError("Enter a name")
    if name in (".", ".."):
        raise IndexerError("Names can't be . or ..")
    for c in name:
        if c in FORBIDDEN:
            raise IndexerError(f"Names can't contain {c}")
        if ord(c) < 32 or ord(c) == 127:
            raise IndexerError("Names can't contain control characters")
    # The scanner skips dot entries and .sdr folders, so such a name would vanish from the library.
    if name.startswith("."):
        raise IndexerError("Names can't start with a dot")
    if name.endswith(".sdr"):
        raise IndexerError("Names can't end with .sdr")
    # Windows and vfat hosts (USB, MTP) drop trailing spaces and dots; the Kindle's own filesystem keeps them,
    # but the entry would not survive a copy to a PC.
    if whole and name[-1] in " .":
        raise IndexerError("Names can't end with a space or a dot")
    return name


def _check_free(cfg: Config, parent: str, names: list[str], own: tuple[str, ...] = ()) -> None:
    """/mnt/us (fuse.fsp over ext4) is case-sensitive, but USB hosts are not: any case variant clashes. `own` are the entries being renamed."""
    try:
        entries = os.listdir(cfg.documents / parent)
    except OSError as e:
        raise IndexerError(f"not a folder: {parent}") from e
    for name in names:
        for entry in entries:
            if entry not in own and entry.casefold() == name.casefold():
                raise IndexerError(f'"{entry}" already exists in this folder')


def _join(parent: str, name: str) -> str:
    return f"{parent}/{name}" if parent else name


def _folder(cfg: Config, rel: str) -> str:
    parts = rel.split("/") if rel else []
    target = cfg.documents / rel
    if any(p in ("", ".", "..") for p in parts) or not target.is_dir() or target.is_symlink():
        raise IndexerError(f"not a folder: {rel}")
    return rel


def _book(conn, cfg: Config, path: str):
    row = conn.execute("select * from books where path = ?", (path,)).fetchone()
    if row is None or not (cfg.documents / path).is_file():
        raise IndexerError(f"not found: {path}")
    return row


def _rename_all(cfg: Config, ops: list[tuple[str, str]]) -> None:
    done: list[tuple[str, str]] = []
    try:
        for src, dst in ops:
            os.rename(cfg.documents / src, cfg.documents / dst)
            done.append((src, dst))
    except OSError as e:
        for src, dst in reversed(done):
            try:
                os.rename(cfg.documents / dst, cfg.documents / src)
            except OSError:
                pass
        raise IndexerError(f"rename failed: {e}") from e


def _ensure_free(cfg: Config, *rels: str) -> None:
    for rel in rels:
        if os.path.lexists(cfg.documents / rel):
            raise IndexerError(f"already exists: {PurePosixPath(rel).name}")


def _sidecar(cfg: Config, path: str) -> str | None:
    p = PurePosixPath(path)
    sdr = str(p.with_name(p.stem + ".sdr"))
    if not (cfg.documents / sdr).is_dir():
        return None
    # KOReader keeps metadata for Foo.pdf and Foo.epub in the same Foo.sdr; moving it would strand the other.
    for entry in sorted(os.listdir((cfg.documents / path).parent)):
        other = PurePosixPath(entry)
        if entry != p.name and other.stem == p.stem and other.suffix.lstrip(".").lower() in BOOK_EXTS:
            raise IndexerError(f"shared sidecar: {p.stem}.sdr is also used by {entry}")
    return sdr


def _relocate_book(cfg: Config, conn, row, new_path: str, retitle: bool) -> dict:
    d, _, name = new_path.rpartition("/")
    # A stale row (file removed outside KoKindle, no rescan yet) would block the path update.
    conn.execute("delete from books where path = ?", (new_path,))
    conn.execute("delete from book_authors where path = ?", (new_path,))
    conn.execute("delete from kosync_state where path = ?", (new_path,))
    conn.execute("update books set path = ?, dir = ?, filename = ?, moved = 1 where path = ?",
                 (new_path, d, name, row["path"]))
    conn.execute("update book_authors set path = ? where path = ?", (new_path, row["path"]))
    # Sync state (link, "Never", last position, queue) is keyed by path and follows the book.
    conn.execute("update kosync_state set path = ? where path = ?", (new_path, row["path"]))
    conn.execute("delete from readest_highlights where path = ?", (new_path,))
    conn.execute("update readest_highlights set path = ? where path = ?", (new_path, row["path"]))
    conn.execute("delete from reading_marks where path = ?", (new_path,))
    conn.execute("update reading_marks set path = ? where path = ?", (new_path, row["path"]))
    conn.execute("update readest_sessions_pending set path = ? where path = ?", (new_path, row["path"]))
    if retitle:
        old_title, _ = title_author_from_filename(row["filename"])
        title, authors = title_author_from_filename(name)
        if row["meta_source"] == "filename":
            conn.execute("update books set title = ?, authors = ? where path = ?",
                         (title, " & ".join(authors), new_path))
            refresh_book_authors(conn, new_path)
        elif row["title"] == old_title:
            # cc.db titles of sideloaded files mirror the file name; the stock rescan lags, so follow the rename now.
            conn.execute("update books set title = ? where path = ?", (title, new_path))
    conn.commit()
    return {"path": new_path}


def move_book(cfg: Config, conn, path: str, dest_dir: str) -> dict:
    if is_store(path) or is_store(dest_dir):
        raise IndexerError(STORE_ERROR)
    row = _book(conn, cfg, path)
    dest = _folder(cfg, dest_dir)
    if is_store(dest):
        raise IndexerError(STORE_ERROR)
    p = PurePosixPath(path)
    new_path = _join(dest, p.name)
    if new_path == path:
        return {"path": path}
    sdr = _sidecar(cfg, path)
    new_sdr = _join(dest, p.stem + ".sdr")
    _ensure_free(cfg, new_path, new_sdr)
    _rename_all(cfg, [(path, new_path)] + ([(sdr, new_sdr)] if sdr else []))
    return _relocate_book(cfg, conn, row, new_path, retitle=False)


def _plan_rename_book(cfg: Config, path: str, new_stem: str):
    """Validates a book rename; returns (new_path, sdr, new_sdr) or None when the name is unchanged."""
    _check_name(new_stem, whole=False)
    p = PurePosixPath(path)
    parent = "" if str(p.parent) == "." else str(p.parent)
    new_path = _join(parent, new_stem + p.suffix)
    if new_path == path:
        return None
    sdr = _sidecar(cfg, path)
    _check_free(cfg, parent, [new_stem + p.suffix, new_stem + ".sdr"], own=(p.name, p.stem + ".sdr"))
    return new_path, sdr, _join(parent, new_stem + ".sdr")


def rename_book(cfg: Config, conn, path: str, new_stem: str) -> dict:
    if is_store(path):
        raise IndexerError(STORE_ERROR)
    row = _book(conn, cfg, path)
    plan = _plan_rename_book(cfg, path, new_stem)
    if plan is None:
        return {"path": path}
    new_path, sdr, new_sdr = plan
    p = PurePosixPath(path)
    ops = [(path, new_path)]
    if sdr:
        ops.append((sdr, new_sdr))
        prefix = p.stem + "."
        for entry in sorted(os.listdir(cfg.documents / sdr)):
            if entry.startswith(prefix):
                ops.append((f"{new_sdr}/{entry}", f"{new_sdr}/{new_stem}.{entry[len(prefix):]}"))
    _rename_all(cfg, ops)
    return _relocate_book(cfg, conn, row, new_path, retitle=True)


def _plan_make_folder(cfg: Config, parent: str, name: str) -> str:
    if is_store(parent):
        raise IndexerError(STORE_ERROR)
    parent = _folder(cfg, parent)
    _check_name(name)
    new = _join(parent, name)
    if is_store(new):
        raise IndexerError(STORE_ERROR)
    _check_free(cfg, parent, [name])
    return new


def make_folder(cfg: Config, conn, parent: str, name: str) -> dict:
    new = _plan_make_folder(cfg, parent, name)
    parent = new.rpartition("/")[0]
    try:
        os.mkdir(cfg.documents / new)
    except OSError as e:
        raise IndexerError(f"mkdir failed: {e}") from e
    conn.execute("insert or replace into folders(path, parent, name) values (?, ?, ?)", (new, parent, name))
    conn.commit()
    return {"path": new}


def _relocate_folder(cfg: Config, conn, old: str, new: str) -> dict:
    _rename_all(cfg, [(old, new)])
    n = len(old)
    under = "substr(path, 1, ?) = ?"
    args = (n + 1, old + "/")
    new_parent, _, new_name = new.rpartition("/")
    stale = (len(new) + 1, new + "/")
    conn.execute(f"delete from books where {under}", stale)
    conn.execute(f"delete from book_authors where {under}", stale)
    conn.execute(f"delete from kosync_state where {under}", stale)
    conn.execute(f"delete from readest_highlights where {under}", stale)
    conn.execute(f"delete from reading_marks where {under}", stale)
    conn.execute(f"delete from folders where {under} or path = ?", stale + (new,))
    conn.execute(f"update books set path = ? || substr(path, ?), dir = ? || substr(dir, ?), moved = 1 "
                 f"where {under}", (new, n + 1, new, n + 1) + args)
    conn.execute(f"update book_authors set path = ? || substr(path, ?) where {under}", (new, n + 1) + args)
    conn.execute(f"update kosync_state set path = ? || substr(path, ?) where {under}", (new, n + 1) + args)
    conn.execute(f"update readest_highlights set path = ? || substr(path, ?) where {under}", (new, n + 1) + args)
    conn.execute(f"update reading_marks set path = ? || substr(path, ?) where {under}", (new, n + 1) + args)
    conn.execute(f"update readest_sessions_pending set path = ? || substr(path, ?) where {under}", (new, n + 1) + args)
    conn.execute(f"update folders set path = ? || substr(path, ?), parent = ? || substr(parent, ?) "
                 f"where {under}", (new, n + 1, new, n + 1) + args)
    conn.execute("update folders set path = ?, parent = ?, name = ? where path = ?",
                 (new, new_parent, new_name, old))
    conn.commit()
    return {"path": new}


def _source_folder(cfg: Config, path: str) -> str:
    if is_store(path):
        raise IndexerError(STORE_ERROR)
    path = _folder(cfg, path)
    if path == "":
        raise IndexerError("cannot move the documents folder")
    return path


def move_folder(cfg: Config, conn, path: str, dest_parent: str) -> dict:
    path = _source_folder(cfg, path)
    if is_store(dest_parent):
        raise IndexerError(STORE_ERROR)
    dest = _folder(cfg, dest_parent)
    if dest == path or dest.startswith(path + "/"):
        raise IndexerError("cannot move a folder into itself")
    new = _join(dest, PurePosixPath(path).name)
    if new == path:
        return {"path": path}
    if is_store(new):
        raise IndexerError(STORE_ERROR)
    _ensure_free(cfg, new)
    return _relocate_folder(cfg, conn, path, new)


def _plan_rename_folder(cfg: Config, path: str, new_name: str) -> tuple[str, str]:
    path = _source_folder(cfg, path)
    _check_name(new_name)
    parent, _, old_name = path.rpartition("/")
    new = _join(parent, new_name)
    if new != path:
        if is_store(new):
            raise IndexerError(STORE_ERROR)
        _check_free(cfg, parent, [new_name], own=(old_name,))
    return path, new


def rename_folder(cfg: Config, conn, path: str, new_name: str) -> dict:
    path, new = _plan_rename_folder(cfg, path, new_name)
    if new == path:
        return {"path": path}
    return _relocate_folder(cfg, conn, path, new)


def check_name(cfg: Config, command: str, target: str, name: str) -> dict:
    """Dry run of rename / mkdir / rename-folder: the same checks, filesystem only, nothing written.
    Raises IndexerError with the message the command would give."""
    if command == "rename":
        if is_store(target):
            raise IndexerError(STORE_ERROR)
        if not (cfg.documents / target).is_file():
            raise IndexerError(f"not found: {target}")
        _plan_rename_book(cfg, target, name)
    elif command == "mkdir":
        _plan_make_folder(cfg, target, name)
    elif command == "rename-folder":
        _plan_rename_folder(cfg, target, name)
    else:
        raise IndexerError(f"unknown check: {command}")
    return {}
