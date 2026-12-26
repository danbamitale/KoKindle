import argparse
import importlib
import json
import sqlite3
import sys

from . import db
from .config import Config, IndexerError


class _Lazy:
    """Import a sibling module on first use. Python start-up on the Kindle is about 1 s with every module loaded;
    the launch refresh needs only db and refresh."""

    def __init__(self, name: str):
        self._name = name

    def __getattr__(self, attr):
        return getattr(importlib.import_module(f".{self._name}", __package__), attr)


backup, cache, convert, edits, fsops, kosync, open_prep_mod, readest, readest_close, refresh_mod, scan_mod = (
    _Lazy(n) for n in ("backup", "cache", "convert", "edits", "fsops", "kosync", "open_prep", "readest",
                       "readest_close", "refresh", "scan"))


class _UsageError(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise _UsageError(message)


def _index(raw: str | None) -> float | None:
    if raw is None:
        return None
    try:
        return float(raw)
    except ValueError:
        raise IndexerError(f"invalid series index: {raw}") from None


def _authors(raw: str) -> list[str] | None:
    if raw == "-":
        return None
    try:
        value = json.loads(raw)
    except ValueError:
        value = None
    if not isinstance(value, list) or not all(isinstance(a, str) for a in value):
        raise IndexerError("authors must be a JSON array of strings or '-'")
    return value


def _parser() -> argparse.ArgumentParser:
    p = _Parser(prog="kokindle-index")
    sub = p.add_subparsers(dest="command", required=True, parser_class=_Parser)
    sub.add_parser("scan")
    sub.add_parser("refresh")
    sub.add_parser("progress")
    sub.add_parser("gc")
    sub.add_parser("backup")
    for name, args in (("move", ("path", "dest_dir")), ("rename", ("path", "new_stem")),
                       ("mkdir", ("parent", "name")), ("move-folder", ("path", "dest_parent")),
                       ("rename-folder", ("path", "new_name")), ("set-authors", ("path", "authors")),
                       ("set-view", ("folder", "mode")), ("set-sort", ("folder", "sort")),
                       ("touch", ("path",)), ("convert", ("path",)), ("restore", ("path",)),
                       ("check-name", ("check", "target", "name"))):
        s = sub.add_parser(name)
        for a in args:
            s.add_argument(a)
    s = sub.add_parser("kosync-login")
    for a in ("url", "username", "key"):
        s.add_argument(a)
    sub.add_parser("kosync-pull").add_argument("path")
    s = sub.add_parser("open-prep")
    s.add_argument("path")
    for flag in ("--convert", "--sync", "--lookup", "--manual"):
        s.add_argument(flag, action="store_true")
    s = sub.add_parser("kosync-candidates")
    s.add_argument("path")
    s.add_argument("--force", action="store_true")
    s = sub.add_parser("kosync-link")
    s.add_argument("path")
    s.add_argument("document")
    s = sub.add_parser("kosync-push")
    s.add_argument("path")
    s.add_argument("--force", action="store_true")
    s.add_argument("--jumped-to", type=int, default=None)
    sub.add_parser("kosync-source").add_argument("source", choices=("readest", "custom"))
    sub.add_parser("kosync-enable").add_argument("state", choices=("on", "off"))
    sub.add_parser("kosync-auto").add_argument("state", choices=("on", "off"))
    sub.add_parser("kosync-status").add_argument("--test", action="store_true")
    for name in ("readest-signin-start", "readest-signin-poll", "readest-signout", "readest-status",
                 "readest-uploads-start", "readest-uploads-poll", "readest-uploads-off"):
        sub.add_parser(name)
    sub.add_parser("readest-upload").add_argument("path")
    sub.add_parser("readest-highlights").add_argument("path")
    s = sub.add_parser("readest-close")
    s.add_argument("path")
    s.add_argument("--opened-at", type=int, required=True)
    s.add_argument("--opened-uptime", type=float, default=None)
    s.add_argument("--closed-at", type=int, default=None)
    s.add_argument("--closed-uptime", type=float, default=None)
    s.add_argument("--no-push", action="store_true")
    s.add_argument("--force", action="store_true")
    s.add_argument("--jumped-to", type=int, default=None)
    s = sub.add_parser("readest-option")
    s.add_argument("name", choices=("highlights", "sessions"))
    s.add_argument("state", choices=("on", "off"))
    s = sub.add_parser("readest-books")
    s.add_argument("--page", type=int, default=1)
    s.add_argument("--q", default="")
    s = sub.add_parser("readest-download")
    s.add_argument("id")
    s.add_argument("--title", default="")
    s.add_argument("--author", default="")
    s = sub.add_parser("set-series")
    s.add_argument("path")
    s.add_argument("series")
    s.add_argument("index", nargs="?")
    return p


def _dispatch(cfg: Config, conn, a) -> dict:
    match a.command:
        case "scan":
            result = refresh_mod.full_scan(cfg, conn)
            _quiet(lambda: cache.gc(cfg, cache.read_index(conn)))
            return result
        case "refresh":
            result = refresh_mod.refresh(cfg, conn)
            if result["mode"] == "scan":
                _quiet(lambda: cache.gc(cfg, cache.read_index(conn)))
            return result
        case "gc":
            return cache.gc(cfg, cache.read_index(conn))
        case "backup":
            return {"path": str(backup.make_backup(cfg, conn))}
        case "restore":
            return backup.restore(cfg, conn, a.path)
        case "progress":
            changed = scan_mod.join_converted(conn, cfg)
            conn.commit()
            return {"changed": changed}
        case "move":
            return fsops.move_book(cfg, conn, a.path, a.dest_dir)
        case "rename":
            return fsops.rename_book(cfg, conn, a.path, a.new_stem)
        case "mkdir":
            return fsops.make_folder(cfg, conn, a.parent, a.name)
        case "move-folder":
            return fsops.move_folder(cfg, conn, a.path, a.dest_parent)
        case "rename-folder":
            return fsops.rename_folder(cfg, conn, a.path, a.new_name)
        case "set-series":
            # "-" is "no series" (also hides a series from the file); "=" drops the override.
            series = None if a.series == "=" else "" if a.series == "-" else a.series
            return edits.set_series(cfg, conn, a.path, series, _index(a.index) if series else None)
        case "set-authors":
            return edits.set_authors(cfg, conn, a.path, _authors(a.authors))
        case "set-view":
            return edits.set_view(conn, a.folder, a.mode)
        case "set-sort":
            return edits.set_sort(conn, a.folder, a.sort)
        case "touch":
            return edits.touch(conn, a.path)
    raise IndexerError(f"unknown command: {a.command}")


def _kosync(cfg: Config, a) -> dict:
    """These take the index lock themselves, only around database access: the network must not hold it."""
    match a.command:
        case "kosync-login":
            return kosync.login(cfg, a.url, a.username, a.key)
        case "kosync-push":
            return kosync.push(cfg, a.path, a.force, a.jumped_to)
        case "kosync-pull":
            return kosync.pull(cfg, a.path)
        case "kosync-candidates":
            return kosync.candidates(cfg, a.path, a.force)
        case "kosync-link":
            return kosync.link(cfg, a.path, a.document)
        case "kosync-source":
            return kosync.set_source(cfg, a.source)
        case "kosync-enable":
            return kosync.set_enabled(cfg, a.state == "on")
        case "kosync-auto":
            return kosync.set_auto(cfg, a.state == "on")
        case "kosync-status":
            return kosync.status(cfg, a.test)
    raise IndexerError(f"unknown command: {a.command}")


def _readest(cfg: Config, a) -> dict:
    """Like _kosync: the network never runs under the index lock; readest takes it only around database access."""
    match a.command:
        case "readest-signin-start":
            return readest.signin_start(cfg)
        case "readest-signin-poll":
            return readest.signin_poll(cfg)
        case "readest-signout":
            return readest.signout(cfg)
        case "readest-status":
            return readest.status(cfg)
        case "readest-uploads-start":
            return readest.uploads_start(cfg)
        case "readest-uploads-poll":
            return readest.uploads_poll(cfg)
        case "readest-uploads-off":
            return readest.uploads_off(cfg)
        case "readest-upload":
            return readest.upload(cfg, a.path)
        case "readest-highlights":
            return readest.send_highlights(cfg, a.path)
        case "readest-close":
            return readest_close.close(cfg, a.path, a.opened_at, a.opened_uptime, a.force, a.jumped_to,
                                       not a.no_push, a.closed_at, a.closed_uptime)
        case "readest-option":
            return readest.set_option(cfg, a.name, a.state == "on")
        case "readest-books":
            return readest.books(cfg, a.page, a.q)
        case "readest-download":
            return readest.download(cfg, a.id, a.title, a.author)
    raise IndexerError(f"unknown command: {a.command}")


def _convert(cfg: Config, path: str) -> dict:
    with db.lock(cfg):
        conn = db.open_db(cfg)
        try:
            info = convert.book_info(conn, path)
            index = _quiet(cache.read_index, conn)
        finally:
            conn.close()
    # Outside the lock: conversion can take a while and only reads the book file.
    cid = info["content_id"]
    result = convert.convert_book(cfg, info)
    if index is not None and not result["cached"]:
        # A cached open wrote nothing, so it skips gc. The snapshot may predate a scan, so it must
        # not decide that a book is gone.
        _quiet(cache.gc, cfg, index, protect=cid, orphans=False)
    return result


def _quiet(fn, *args, **kwargs):
    """The cache limit must never fail the scan or convert it follows: errors go to stderr."""
    try:
        return fn(*args, **kwargs)
    except Exception as e:  # noqa: BLE001
        print(f"kokindle: cache gc failed: {type(e).__name__}: {e}".replace("\n", " "), file=sys.stderr)
        return None


def _emit(result: dict) -> None:
    line = json.dumps(result, ensure_ascii=False) + "\n"
    buf = getattr(sys.stdout, "buffer", None)
    if buf is not None:
        sys.stdout.flush()
        buf.write(line.encode("utf-8"))
        buf.flush()
    else:
        sys.stdout.write(line)


def main(argv: list[str] | None = None) -> int:
    try:
        args = _parser().parse_args(argv)
        cfg = Config.from_env()
        if args.command == "check-name":
            # Filesystem only and outside the lock: the UI validates while the user types, even during a scan.
            _emit({"ok": True, **fsops.check_name(cfg, args.check, args.target, args.name)})
            return 0
        if args.command.startswith("kosync-"):
            result = {"ok": True, **_kosync(cfg, args)}
            _emit(result)
            return 0 if result["ok"] else 1
        if args.command.startswith("readest-"):
            result = {"ok": True, **_readest(cfg, args)}
            _emit(result)
            return 0 if result["ok"] else 1
        if args.command == "open-prep":
            result = open_prep_mod.open_prep(cfg, args.path, lambda: _convert(cfg, args.path), convert=args.convert,
                                             sync=args.sync, lookup=args.lookup, manual=args.manual)
        elif args.command == "convert":
            result = _convert(cfg, args.path)
        else:
            with db.lock(cfg):
                conn = db.open_db(cfg)
                try:
                    result = _dispatch(cfg, conn, args)
                finally:
                    conn.close()
    except (IndexerError, OSError, _UsageError) as e:
        _emit({"ok": False, "error": str(e)})
        return 1
    except sqlite3.OperationalError as e:
        _emit({"ok": False, "error": f"database error: {e}"})
        return 1
    except Exception as e:  # noqa: BLE001  (the UI needs one JSON line no matter what)
        _emit({"ok": False, "error": f"internal error: {type(e).__name__}"})
        return 1
    _emit({"ok": True, **result})
    return 0


if __name__ == "__main__":
    sys.exit(main())
