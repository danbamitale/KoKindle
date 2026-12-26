"""KOSync client: pushes and pulls the reading position of an EPUB served as KF8, or of a sideloaded MOBI the stock
reader opens in place, as a CRe XPointer.

Settings live in <state>/kosync.json (mode 0600): url, username, key (md5 of the password: the protocol's
credential; the UI computes it, the password never reaches the indexer), device_id, enabled, and source: "readest"
(Readest's KOSync API; a missing field is "custom"). Switching to Readest parks the custom login in
<state>/kosync-custom.json. push, pull and
status read what they need under the index lock, release it, talk to the server, then lock again to record.
The one exception is retry_pending, which refresh calls with the lock held; its first network failure ends
the pass. Nothing here ever sends a DELETE."""
import bisect
import hashlib
import http.client
import json
import os
import re
import secrets
import struct
import threading
import time
import unicodedata
from pathlib import Path
from urllib.parse import quote, urlsplit

from . import db, mobi_posmap, power, readest
from .config import Config, IndexerError
from .convert import KF8_STAMP, converted_dir, sdr_state
from .posmap import PosMap, load as load_posmap
from .reader_state import _text_length, kf8_position, native_position

CONNECT_TIMEOUT = 2.0
READ_TIMEOUT = 5.0
STATUS_LOCK_S = 0.5
# open-prep: the whole network part of one open (fetch and lookup) may take this long, wall time.
def _env_budget(default: float = 7.0) -> float:
    try:
        v = float(os.environ.get("KOKINDLE_NET_BUDGET_S", ""))  # test-only override
    except ValueError:
        return default
    return v if v > 0 else default


NET_BUDGET_S = _env_budget()
DEVICE = "KoKindle"
ACCEPT = "application/vnd.koreader.v1+json"
# A posmap and its book are written within seconds of each other; a larger gap means they are not a pair.
PAIR_SLACK_S = 300
_KEY = re.compile(r"[0-9a-f]{32}")
AUTH_ERROR = "Wrong username or password"
READEST_AUTH_ERROR = "Sign in to Readest again"
STATE_ERROR = "Could not read sync state"
_SKIPPED_OK = {"enabled": True}
_SYNC_EXTS = ("epub", "mobi")


class _Unreachable(Exception):
    """Timeout, refused connection, TLS failure or a malformed answer. Carries no detail: it could echo a header."""


class _Unauthorized(Exception):
    pass


class _ReadestSignedOut(IndexerError):
    """A 401 from Readest: the key was revoked. Raised without side effects; the caller switches back."""


def _auth_error(s: dict) -> IndexerError:
    return _ReadestSignedOut(READEST_AUTH_ERROR) if s.get("source") == "readest" else IndexerError(AUTH_ERROR)


def _rejected(cfg: Config, s: dict, conn=None) -> IndexerError:
    """The error for a 401. A revoked Readest key also ends Readest sync (conn: the caller holds the index lock)."""
    err = _auth_error(s)
    if isinstance(err, _ReadestSignedOut):
        _key_revoked(cfg, conn)
    return err


def _key_revoked(cfg: Config, conn=None) -> None:
    """A Readest 401: sync leaves Readest and the dead key goes, even when the switch fails (busy)."""
    try:
        leave_readest(cfg, conn)
    finally:
        cfg.readest_path.unlink(missing_ok=True)


# ---- settings -------------------------------------------------------------------------------------------------

def _now() -> int:
    return int(time.time())


def _read_settings(cfg: Config) -> dict | None:
    try:
        data = json.loads(cfg.kosync_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not all(isinstance(data.get(k), str) and data[k]
                                             for k in ("url", "username", "key", "device_id")):
        return None
    return data


def current_source(cfg: Config) -> str:
    s = _read_settings(cfg)
    return "readest" if s is not None and s.get("source") == "readest" else "custom"


def auto_on(cfg: Config) -> bool:
    """Pull on open and push on close. A missing setting means on; Push and Pull in the book actions ignore it."""
    p = _pref_auto(cfg)
    if p is not None:
        return p
    s = _read_settings(cfg)
    return s is None or s.get("auto") is not False


def _pref_auto(cfg: Config) -> bool | None:
    """Sync automatically from kosync-prefs.json, its home whatever the login; None when never set there."""
    try:
        data = json.loads(cfg.kosync_prefs_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data["auto"] if isinstance(data, dict) and isinstance(data.get("auto"), bool) else None


def _adopt_auto(cfg: Config, cur: dict | None) -> None:
    """A kosync.json from before kosync-prefs.json carries auto itself: move it over before that login is replaced."""
    if _pref_auto(cfg) is None and cur is not None and isinstance(cur.get("auto"), bool):
        _write_private(cfg.kosync_prefs_path, {"auto": cur["auto"]})


def _active(cfg: Config) -> dict | None:
    s = _read_settings(cfg)
    return s if s is not None and s.get("enabled") is True else None


def _write_settings(cfg: Config, data: dict) -> None:
    # kosync.json carries a copy of auto, so the UI learns it with the one cat it already does on each open.
    p = _pref_auto(cfg)
    _write_private(cfg.kosync_path, data if p is None else {**data, "auto": p})


def _write_private(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f)
        try:
            os.chmod(tmp, 0o600)  # an existing tmp keeps its old mode through O_CREAT
        except OSError:
            pass
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


# ---- http -----------------------------------------------------------------------------------------------------

def _request(s: dict, method: str, path: str, body: dict | None = None, lists: bool = False) -> tuple[int, dict | list]:
    """(status, json object; a JSON array too when `lists`, else it reads as {}). Redirects are not followed."""
    try:
        u = urlsplit(s["url"])
        tls = u.scheme == "https"
        if tls:
            import ssl
            ctx = ssl.create_default_context()
            conn = http.client.HTTPSConnection(u.hostname, u.port, timeout=CONNECT_TIMEOUT, context=ctx)
        else:
            conn = http.client.HTTPConnection(u.hostname, u.port, timeout=CONNECT_TIMEOUT)
        headers = {"Accept": ACCEPT, "x-auth-user": s["username"], "x-auth-key": s["key"]}
        data = None
        if body is not None:
            data = json.dumps(body, separators=(",", ":")).encode("utf-8")
            headers["Content-Type"] = "application/json"
        try:
            if tls:
                # The 2 s connect timeout covers the TCP connect only; a slow handshake gets the read timeout.
                http.client.HTTPConnection.connect(conn)
                conn.sock.settimeout(READ_TIMEOUT)
                conn.sock = ctx.wrap_socket(conn.sock, server_hostname=u.hostname)
            else:
                conn.connect()
            conn.sock.settimeout(READ_TIMEOUT)
            conn.request(method, u.path.rstrip("/") + path, data, headers)
            r = conn.getresponse()
            raw = r.read(1 << 20)
        finally:
            conn.close()
    except (OSError, http.client.HTTPException, ValueError):
        raise _Unreachable from None
    try:
        parsed = json.loads(raw) if raw.strip() else {}
    except ValueError:
        parsed = {}
    if r.status == 401:
        raise _Unauthorized
    return r.status, parsed if isinstance(parsed, dict) or (lists and isinstance(parsed, list)) else {}


def _timestamp(value) -> int | None:
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


# ---- login, enable, status ------------------------------------------------------------------------------------

def login(cfg: Config, url: str, username: str, key: str) -> dict:
    """`key` is md5(password) as 32 lowercase hex, computed by the caller."""
    url = url.strip().rstrip("/")
    try:
        u = urlsplit(url)
        u.port  # noqa: B018  (raises ValueError for a bad port)
        valid = u.scheme in ("http", "https") and bool(u.hostname)
    except ValueError:
        valid = False
    if not valid:
        raise IndexerError("Server address must start with http:// or https://")
    if not username or not key:
        raise IndexerError("Enter a username and a password")
    if not _KEY.fullmatch(key):
        raise IndexerError("The key must be 32 lowercase hex characters (the md5 of the password)")
    if not username.isascii():
        raise IndexerError("Username has unsupported characters")
    s = {"url": url, "username": username, "key": key}
    try:
        status, _ = _request(s, "GET", "/users/auth")
    except _Unauthorized:
        raise IndexerError(AUTH_ERROR) from None
    except _Unreachable:
        raise IndexerError("Could not reach the server") from None
    if status != 200:
        raise IndexerError(f"The server answered HTTP {status}")
    old = _read_settings(cfg)
    _adopt_auto(cfg, old)
    kept = {"auto": old["auto"]} if old is not None and "auto" in old else {}
    _write_settings(cfg, {**s, "device_id": old["device_id"] if old else secrets.token_hex(16), "enabled": True,
                          **kept})
    cfg.kosync_custom_path.unlink(missing_ok=True)  # a login made now replaces the one parked for a switch back
    if old is not None and ((old["url"], old["username"]) != (url, username) or old.get("source") == "readest"):
        # Another server or account: our last pushes, the queue and the timestamps belong to the old one.
        _reset_server_state(cfg)
    return {"enabled": True, "url": url, "username": username}


def set_enabled(cfg: Config, on: bool) -> dict:
    s = _read_settings(cfg)
    if s is None:
        return {"enabled": False}
    _write_settings(cfg, {**s, "enabled": on})
    return {"enabled": on}


def set_auto(cfg: Config, on: bool) -> dict:
    """Kept in kosync-prefs.json, so it can be set with no login and under any server."""
    _write_private(cfg.kosync_prefs_path, {"auto": on})
    s = _read_settings(cfg)
    if s is not None:
        _write_settings(cfg, s)
    return {"auto": on}


RESET_STATE = ("last_xpointer = null, last_pushed_at = null, pending = 0, queued_at = null, "
               "synced_at = null, synced_device = null, synced_kind = null")


def _readest_login(cfg: Config) -> dict | str:
    """The kosync.json fields for Readest, or the error to show."""
    r = readest._settings(cfg)
    if r is None:
        return "Sign in to Readest first"
    base = r["base_url"].rstrip("/")
    try:
        if not readest._secure(urlsplit(base)):
            return "Readest must be reached over https"
    except ValueError:
        return "Readest address is not valid"
    user = r.get("username")
    # Any username works with the device key; a header cannot carry a non-ASCII one.
    user = user if isinstance(user, str) and user and user.isascii() and user.isprintable() else "readest"
    return {"url": base + "/api/crosspoint", "username": user, "key": hashlib.md5(r["key"].encode()).hexdigest()}


def set_source(cfg: Config, source: str, conn=None) -> dict:
    """Readest or the user's own server as the sync server. Moves the other login aside or back, and forgets what the
    old server knew (timestamps and positions mean nothing on the other one); document links and "Never" stay.
    conn: the caller already holds the index lock and has the database open."""
    if source not in ("readest", "custom"):
        raise IndexerError(f"unknown source: {source}")
    cur = _read_settings(cfg)
    was = "readest" if cur is not None and cur.get("source") == "readest" else "custom"
    if source == "readest":
        login_fields = _readest_login(cfg)
        if isinstance(login_fields, str):
            return {"ok": False, "error": login_fields}
        if was == "custom" and cur is not None:
            _write_private(cfg.kosync_custom_path, cur)
        device_id = cur["device_id"] if cur is not None else secrets.token_hex(16)
        new: dict | None = {**login_fields, "device_id": device_id, "enabled": True, "source": "readest"}
    elif was == "readest":
        saved = _read_custom(cfg)
        new = None if saved is None else {**saved, "source": "custom"}
    else:
        return {"ok": True, "source": "custom", "enabled": bool(cur and cur.get("enabled") is True)}
    _adopt_auto(cfg, cur)  # a switch of the user's, not of the server: _write_settings copies it in
    if was != source:
        _reset_server_state(cfg, conn)  # busy raises before anything is written
    if new is None:
        cfg.kosync_path.unlink(missing_ok=True)
    else:
        _write_settings(cfg, new)
    if source == "custom":
        cfg.kosync_custom_path.unlink(missing_ok=True)
    return {"ok": True, "source": source, "enabled": new is not None and new.get("enabled") is True}


def _read_custom(cfg: Config) -> dict | None:
    try:
        data = json.loads(cfg.kosync_custom_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    ok = isinstance(data, dict) and all(isinstance(data.get(k), str) and data[k]
                                        for k in ("url", "username", "key", "device_id"))
    return data if ok else None


def leave_readest(cfg: Config, conn=None) -> None:
    if current_source(cfg) == "readest":
        set_source(cfg, "custom", conn)


def _reset_server_state(cfg: Config, conn=None) -> None:
    def reset(c):
        c.execute(f"update kosync_state set {RESET_STATE}")
        c.execute("delete from kosync_state where alias is null")  # nothing left worth a row
        c.commit()
    if conn is not None:
        return reset(conn)
    with db.lock(cfg):
        c = db.open_db(cfg)
        try:
            reset(c)
        finally:
            c.close()


def status(cfg: Config, test: bool = False) -> dict:
    s = _read_settings(cfg)
    if s is None:
        return {"enabled": False, "configured": False, "source": "custom"}
    info = {"configured": True, "url": s["url"], "username": s["username"], "source": current_source(cfg),
            "auto": auto_on(cfg)}
    if s.get("enabled") is not True:
        return {"enabled": False, **info}
    # On/off comes from the settings file alone, so it is always available. Counts need the index: a short wait, then null.
    pending, last = None, None
    try:
        with db.lock(cfg, timeout=STATUS_LOCK_S):
            conn = db.open_db(cfg)
            try:
                pending = conn.execute("select count(*) from kosync_state where pending = 1").fetchone()[0]
                row = conn.execute("select synced_at, synced_device, synced_kind from kosync_state "
                                   "where synced_at is not null order by synced_at desc limit 1").fetchone()
                last = None if row is None else {"at": row[0], "device": row[1], "kind": row[2]}
            finally:
                conn.close()
    except IndexerError:
        pass
    out = {"enabled": True, **info, "pending": pending, "last_sync": last}
    if test:
        try:
            _request(s, "GET", "/users/auth")
            out["reachable"] = True
        except _Unauthorized:
            out["reachable"], out["error"] = True, str(_rejected(cfg, s))
        except _Unreachable:
            out["reachable"], out["error"] = False, "Could not reach the server"
    return out


# ---- what the reader serves -----------------------------------------------------------------------------------

def _pair_ok(azw3: Path) -> bool:
    """True when the .posmap was written by the same conversion as the served .azw3."""
    try:
        if azw3.with_suffix(".kf8.version").read_text().strip() != KF8_STAMP:
            return False
        return abs(azw3.stat().st_mtime - azw3.with_suffix(".posmap").stat().st_mtime) <= PAIR_SLACK_S
    except OSError:
        return False


def _served(cfg: Config, cid: str) -> tuple[Path | None, PosMap | None]:
    """The converted file the stock reader opens for this book, and its position map when that map is usable.
    (None, None) when nothing is converted; (file, None) for MOBI6, a stale KF8 or a missing, unreadable or
    mismatched map."""
    out = converted_dir(cfg)
    azw3, mobi = out / f"{cid}.azw3", out / f"{cid}.mobi"
    if (os.environ.get("KOKINDLE_KF8", "1") == "1" and azw3.is_file()
            and sdr_state(out / f"{cid}.sdr") != ".mbs"):
        if _pair_ok(azw3):
            try:
                return azw3, load_posmap(azw3.with_suffix(".posmap"))
            except (OSError, ValueError):
                pass
        return azw3, None
    return (mobi, None) if mobi.is_file() else (None, None)


def _native(cfg: Config, row) -> tuple[PosMap | None, tuple | None]:
    """A sideloaded MOBI is read in place: its map is built from the file (cached by content id) and its position is
    the stock reader's own state beside it. (map or None, (lpr, text length, mtime) or None)."""
    book = cfg.documents / row["path"]
    return mobi_posmap.ensure(cfg, row["content_id"], book), native_position(book)


def _total(file: Path | None) -> int | None:
    try:
        return _text_length(file) if file else None
    except (OSError, ValueError):
        return None


def _book(conn, path: str):
    row = conn.execute("select path, content_id, ext, kosync_id from books where path = ?", (path,)).fetchone()
    if row is None:
        raise IndexerError(f"not found: {path}")
    return row


def _kosync_id(cfg: Config, conn, row) -> str | None:
    """The book's document id; an EPUB or MOBI indexed before sync existed gets it computed and stored now, not at the next scan."""
    if row["kosync_id"] or row["ext"] not in _SYNC_EXTS:
        return row["kosync_id"]
    from .kosync_id import partial_md5
    try:
        did = partial_md5(cfg.documents / row["path"])
    except OSError:
        return None
    conn.execute("update books set kosync_id = ? where path = ?", (did, row["path"]))
    conn.commit()
    return did


def percentage(cfg: Config, conn, path: str) -> float | None:
    """Fraction read (0..1) of an EPUB (converted copy) or a MOBI (read in place), or None without a usable position.
    The same position and total that _plan_push sends."""
    row = conn.execute("select path, content_id, ext, kosync_id from books where path = ?", (path,)).fetchone()
    if row is None:  # gone from the index (moved, deleted) since the book was opened
        return None
    if row["ext"] == "mobi":
        pos = native_position(cfg.documents / row["path"])
    elif row["ext"] == "epub":
        pos = kf8_position(converted_dir(cfg), row["content_id"])
    else:
        return None
    return None if pos is None else min(1.0, pos[0] / pos[1])


def _note_sync(conn, path: str, kind: str, device: str | None) -> None:
    """Records the last successful push or pull (our clock, for the Settings line)."""
    conn.execute("insert or ignore into kosync_state(path, pending) values (?, 0)", (path,))
    conn.execute("update kosync_state set synced_at = ?, synced_device = ?, synced_kind = ? where path = ?",
                 (_now(), device, kind, path))
    conn.commit()


def _state_row(conn, path: str):
    return conn.execute("select last_xpointer, last_pushed_at, pending, alias, alias_of from kosync_state where path = ?",
                        (path,)).fetchone()


def _document(did: str, last, own: bool = False) -> tuple[str, bool]:
    """(the document id to sync under, linked). A link is only good for the file it was made for: if the id of the file
    at this path changed since, the book is another one and its own id is used. own: Readest, which links a copy to its
    library book itself (see _put), so pushes always use the book's own id."""
    if not own and last is not None and last["alias"] and last["alias_of"] == did:
        return last["alias"], True
    return did, False


# ---- push -----------------------------------------------------------------------------------------------------

def _plan_push(cfg: Config, conn, path: str, force: bool = False, jumped_to: int | None = None) -> dict:
    """Under the index lock. A dict with "skipped" (nothing to send) or the PUT body fields."""
    row = _book(conn, path)
    if row["ext"] not in _SYNC_EXTS:
        return {"skipped": "not-epub"}
    did = _kosync_id(cfg, conn, row)
    if not did:
        return {"skipped": "no-id"}
    if row["ext"] == "mobi":
        pm, pos = _native(cfg, row)
        if pm is None or not len(pm):
            return {"skipped": "no-map"}
    else:
        file, pm = _served(cfg, row["content_id"])
        if pm is None or not len(pm) or file is None or file.suffix != ".azw3":
            return {"skipped": "no-map"}
        pos = kf8_position(converted_dir(cfg), row["content_id"])
    if pos is None:
        return {"skipped": "no-position"}
    lpr, total, _ = pos
    xp = pm.offset_to_xpointer(lpr) or pm.xpointers[0]
    if jumped_to is not None:
        # Closed after a jump with nothing read: the page starts in the target paragraph or the one before it, and pushing
        # that would send the position one paragraph backward.
        at, here = bisect.bisect_right(pm.offsets, jumped_to) - 1, bisect.bisect_right(pm.offsets, lpr) - 1
        if at >= 0 and at - 1 <= here <= at:
            return {"skipped": "unchanged"}
    last = _state_row(conn, path)
    if last is not None and last["last_xpointer"] == xp and not force:
        if last["pending"]:
            conn.execute("update kosync_state set pending = 0 where path = ?", (path,))
            conn.commit()
        return {"skipped": "unchanged"}
    document, linked = _document(did, last, current_source(cfg) == "readest")
    # The first push under a link goes to a document another device may already have read further in.
    verify = linked and not force and (last is None or last["last_pushed_at"] is None)
    meta = conn.execute("select title, authors from v_books where path = ?", (path,)).fetchone()
    return {"path": path, "document": document, "progress": xp, "percentage": min(1.0, lpr / total), "verify": verify,
            "title": meta["title"] if meta else None, "authors": meta["authors"] if meta else None}


AHEAD_MARGIN = 0.02  # the other copy must be this much (fraction of the book) further on to count as ahead


def _ahead(data: dict, s: dict, percentage: float) -> bool:
    """Another device's row for this document is further on than `percentage`."""
    pct = data.get("percentage")
    return (isinstance(pct, (int, float)) and not isinstance(pct, bool) and data.get("device_id") != s["device_id"]
            and pct > percentage + AHEAD_MARGIN)


def _put(s: dict, plan: dict) -> int | None:
    body = {"document": plan["document"], "progress": plan["progress"], "percentage": plan["percentage"],
            "device": DEVICE, "device_id": s["device_id"]}
    if s.get("source") == "readest" and plan.get("title"):
        # Readest links a copy under another id (a MOBI) to its library book by this title and first author.
        body["metadata"] = {"title": plan["title"], "authors": ", ".join((plan.get("authors") or "").split(" & "))}
    status, data = _request(s, "PUT", "/syncs/progress", body)
    if status != 200:
        raise _Unreachable
    return _timestamp(data.get("timestamp"))


def _record_push(conn, plan: dict, ts: int | None) -> None:
    conn.execute("insert or ignore into kosync_state(path, pending) values (?, 0)", (plan["path"],))
    conn.execute("update kosync_state set last_xpointer = ?, last_pushed_at = coalesce(?, last_pushed_at), "
                 "pending = 0, queued_at = null where path = ?", (plan["progress"], ts, plan["path"]))
    conn.commit()
    _note_sync(conn, plan["path"], "push", DEVICE)


def _mark_pending(conn, path: str) -> None:
    conn.execute("insert or ignore into kosync_state(path, pending) values (?, 1)", (path,))
    conn.execute("update kosync_state set pending = 1, queued_at = ? where path = ?", (_now(), path))
    conn.commit()


def _same_server(cfg: Config, s: dict) -> bool:
    cur = _read_settings(cfg)
    return cur is not None and cur["url"] == s["url"] and cur.get("source") == s.get("source")


def push(cfg: Config, path: str, force: bool = False, jumped_to: int | None = None) -> dict:
    """force sends even when the position equals the last push (the UI uses it after "Stay"). jumped_to: the offset the
    UI jumped to when it opened the book; a position still at that paragraph is not sent."""
    s = _active(cfg)
    if s is None:
        return {"enabled": False}
    if not power.awake(power.state()):
        return {"mode": "asleep"}
    with db.lock(cfg):
        conn = db.open_db(cfg)
        try:
            plan = _plan_push(cfg, conn, path, force, jumped_to)
        finally:
            conn.close()
    if "skipped" in plan:
        return {**_SKIPPED_OK, "skipped": plan["skipped"]}
    try:
        if plan["verify"]:
            status, data = _request(s, "GET", f"/syncs/progress/{quote(plan['document'], safe='')}")
            if status == 200 and _ahead(data, s, plan["percentage"]):
                return {**_SKIPPED_OK, "skipped": "remote-ahead"}
        ts = _put(s, plan)
        failed = False
    except _Unauthorized:
        raise _rejected(cfg, s) from None
    except _Unreachable:
        ts, failed = None, True
    with db.lock(cfg):
        if not _same_server(cfg, s):  # the user switched servers while this push was in the air
            return {**_SKIPPED_OK, "skipped": "switched"}
        conn = db.open_db(cfg)
        try:
            if failed:
                _mark_pending(conn, path)
            else:
                _record_push(conn, plan, ts)
        finally:
            conn.close()
    if failed:
        return {**_SKIPPED_OK, "queued": True}
    return {**_SKIPPED_OK, "pushed": True, "xpointer": plan["progress"], "percentage": plan["percentage"],
            "timestamp": ts}


def retry_pending(cfg: Config, conn) -> dict | None:
    """Called by refresh with the index lock held, while awake. Each queued push is checked against the server
    first: a position from another device at or after the time it was queued is newer reading, so the queued
    push is dropped, not sent. The first network failure ends the pass (the server is down: the rest would
    wait out their timeouts too)."""
    s = _active(cfg)
    if s is None:
        return None
    rows = conn.execute("select path, queued_at from kosync_state where pending = 1 order by path").fetchall()
    if not rows:
        return None
    sent = dropped = 0
    for path, queued_at in rows:
        try:
            plan = _plan_push(cfg, conn, path)
        except IndexerError:  # the book is gone
            conn.execute("delete from kosync_state where path = ?", (path,))
            conn.commit()
            continue
        if "skipped" in plan:
            conn.execute("update kosync_state set pending = 0, queued_at = null where path = ?", (path,))
            conn.commit()
            continue
        try:
            status, data = _request(s, "GET", f"/syncs/progress/{quote(plan['document'], safe='')}")
            if status == 200 and (_newer_elsewhere(data, s, queued_at)
                                  or (plan["verify"] and _ahead(data, s, plan["percentage"]))):
                conn.execute("update kosync_state set pending = 0, queued_at = null where path = ?", (path,))
                conn.commit()
                dropped += 1
                continue
            ts = _put(s, plan)
        except _Unauthorized:
            _rejected(cfg, s, conn)
            break
        except _Unreachable:
            break
        _record_push(conn, plan, ts)
        sent += 1
    return {"pending": len(rows), "sent": sent, "dropped": dropped}


def _newer_elsewhere(data: dict, s: dict, queued_at: int | None) -> bool:
    ts = _timestamp(data.get("timestamp"))
    return (isinstance(data.get("percentage"), (int, float)) and data.get("device_id") != s["device_id"]
            and ts is not None and ts >= (queued_at or 0))


# ---- pull -----------------------------------------------------------------------------------------------------

LINK_TRUST = 0.05  # a linked copy's XPointer is believed only within this fraction of the percentage it came with


def _pct(data: dict):
    pct = data.get("percentage")
    return None if isinstance(pct, bool) or not isinstance(pct, (int, float)) else pct


def _remote(data: dict, s: dict, last_at: int | None, pm: PosMap | None, total: int | None,
            same_paras: tuple = (), text=None, linked: bool = False) -> dict | None:
    """same_paras: block start offsets that count as our own position (the paragraph of the local page, and of our last push).
    text: a MOBI's decoded text (or a function returning it), to place a character offset inside the paragraph.
    linked: another copy of the book (other bytes, maybe another layout): its XPointer must also agree with the percentage."""
    pct = _pct(data)
    if pct is None:
        return None  # no percentage: the book is unread on the server
    xp = data.get("progress") if isinstance(data.get("progress"), str) else None
    ts = _timestamp(data.get("timestamp"))
    device_id = data.get("device_id") if isinstance(data.get("device_id"), str) else None
    block = pm.xpointer_to_offset(xp) if pm is not None and xp else None
    offset, approx = block, False
    if block is not None and text is not None:
        try:
            offset = pm.xpointer_to_offset(xp, text)
        except (OSError, ValueError, struct.error, IndexError, OverflowError):
            pass  # the book changed or is unreadable: the paragraph is still right
    if linked and offset is not None and not (total and abs(offset / total - min(1.0, max(0.0, pct))) <= LINK_TRUST):
        offset = None
    if offset is None and total:
        offset, approx = round(min(1.0, max(0.0, pct)) * total), True
    return {"device": data.get("device") if isinstance(data.get("device"), str) else None,
            "device_id": device_id, "percentage": pct, "xpointer": xp, "timestamp": ts,
            "same": device_id == s["device_id"] or (ts is not None and last_at is not None and ts <= last_at)
            or (not approx and block is not None and block in same_paras),
            "offset": offset, "approx": approx}


def _pull_target(cfg: Config, path: str, meta: bool = False) -> dict:
    """What a pull needs before it talks to the server, read under the index lock. {"early": result} when there is nothing
    to ask (sync off, asleep, not a syncable book). meta: also the title and authors, for the link lookup."""
    s = _active(cfg)
    if s is None:
        return {"early": {"enabled": False}}
    if not power.awake(power.state()):
        return {"early": {"mode": "asleep"}}
    with db.lock(cfg):
        conn = db.open_db(cfg)
        try:
            row = _book(conn, path)
            last = _state_row(conn, path)
            did = _kosync_id(cfg, conn, row)
            if row["ext"] not in _SYNC_EXTS or not did:
                return {"early": {**_SKIPPED_OK, "skipped": "not-epub" if row["ext"] not in _SYNC_EXTS else "no-id"}}
            found = conn.execute("select title, authors from v_books where path = ?", (path,)).fetchone() if meta else None
        finally:
            conn.close()
    readest_src = s.get("source") == "readest"
    document, linked = _document(did, last, readest_src)
    # Readest knows a linked copy by its own id once it has pushed; before that, the library book's id (the alias) holds
    # the position.
    alias = last["alias"] if readest_src and last and last["alias"] and last["alias_of"] == did else None
    return {"s": s, "path": path, "row": row, "last": last, "did": did, "document": document, "linked": linked,
            "alias": alias,
            "title": found["title"] if found else None, "authors": found["authors"] if found else None}


def _fetch_progress(s: dict, document: str) -> dict:
    try:
        status, data = _request(s, "GET", f"/syncs/progress/{quote(document, safe='')}")
    except _Unauthorized:
        raise _auth_error(s) from None
    except _Unreachable:
        raise IndexerError("Could not reach the sync server") from None
    if status == 404:  # some servers answer an unknown document that way
        return {}
    if status != 200:
        raise IndexerError(f"The sync server answered HTTP {status}")
    return data


def _fetch_target(t: dict) -> tuple[dict, dict]:
    """(the server's answer, the target it came for). Under Readest, nothing under the book's own id and a link on file:
    the library book's id is tried once."""
    data = _fetch_progress(t["s"], t["document"])
    if data or not t.get("alias"):
        return data, t
    alias_target = {**t, "document": t["alias"], "linked": True}
    return _fetch_progress(t["s"], t["alias"]), alias_target


def _resolve_pull(cfg: Config, t: dict, data: dict) -> dict:
    """The pull answer from the server's `data`, mapped on the book as it is now (so after a conversion)."""
    s, path, row, last, did, document, linked = (t[k] for k in ("s", "path", "row", "last", "did", "document", "linked"))
    with db.lock(cfg):
        text = None
        if row["ext"] == "mobi":
            book = cfg.documents / row["path"]
            pm, pos = _native(cfg, row)
            total = pos[1] if pos else _total(book)
            text = lambda: mobi_posmap.decode_text(book)  # noqa: E731
        else:
            file, pm = _served(cfg, row["content_id"])
            kf8 = file is not None and file.suffix == ".azw3"
            pos = kf8_position(converted_dir(cfg), row["content_id"]) if kf8 else None
            total = pos[1] if pos else _total(file)
        # Pushes send a paragraph's start, so another device echoing our position names that paragraph, not our page.
        paras: tuple = ()
        if pm is not None and len(pm):
            marks = []
            if pos:
                marks.append(pm.offset_to_xpointer(pos[0]) or pm.xpointers[0])
            if last and last["last_xpointer"]:
                marks.append(last["last_xpointer"])
            paras = tuple(o for o in (pm.xpointer_to_offset(m) for m in marks) if o is not None)
    remote = _remote(data, s, last["last_pushed_at"] if last else None, pm, total, paras, text, linked)
    with db.lock(cfg):
        conn = db.open_db(cfg)
        try:
            _note_sync(conn, path, "pull", remote["device"] if remote else None)
        finally:
            conn.close()
    return {**_SKIPPED_OK,
            "remote": remote,
            "local": {"offset": pos[0] if pos else None,
                      "percentage": min(1.0, pos[0] / pos[1]) if pos else None},
            "pending": bool(last and last["pending"]),
            "linked": document if linked else None,
            "declined": _declined(last, did)}


def pull(cfg: Config, path: str) -> dict:
    t = _pull_target(cfg, path)
    if "early" in t:
        return t["early"]
    try:
        data, t = _fetch_target(t)
    except _ReadestSignedOut:
        _key_revoked(cfg)
        raise
    return _resolve_pull(cfg, t, data)


# ---- one open, one process -------------------------------------------------------------------------------------

class OpenPull:
    """The server side of an open's pull, begun before the conversion so the two overlap. The fetch (and, when the book
    has no position and no link decision, the lookup for another copy) runs in a daemon thread that touches no database;
    the position is mapped by `finish`, in the caller's thread, after the conversion, so a first conversion's new
    .posmap is used. The thread is never waited for past the budget, and a late one cannot delay the exit."""

    def __init__(self, cfg: Config, path: str, lookup: bool = False, budget: float | None = None):
        self._cfg, self._data, self._cands, self._error, self._target = cfg, None, None, None, None
        self._signed_out = False
        self.early: dict | None = None
        self._thread = None
        try:
            t = _pull_target(cfg, path, meta=lookup)
        except IndexerError as e:
            self._error = str(e)
            return
        except Exception:  # noqa: BLE001  (a sync-state fault must not fail the open or its conversion)
            self._error = STATE_ERROR
            return
        if "early" in t:
            self.early = t["early"]
            return
        self._target = t
        self._lookup = lookup and not t["linked"] and not _declined(t["last"], t["did"])
        self._deadline = time.monotonic() + (NET_BUDGET_S if budget is None else budget)
        self._thread = threading.Thread(target=self._fetch, daemon=True)
        self._thread.start()

    def _fetch(self) -> None:
        t = self._target
        try:
            data, t = _fetch_target(t)
        except IndexerError as e:
            self._signed_out = isinstance(e, _ReadestSignedOut)
            self._error = str(e)
            return
        except Exception:  # noqa: BLE001  (a thread must not die loudly: the open goes on without the pull)
            self._error = "Could not reach the sync server"
            return
        self._target = t
        self._data = data
        if self._lookup and _pct(data) is None:
            try:
                self._cands = _candidates_net(t["s"], t["did"], None, t["title"], t["authors"])
            except Exception:  # noqa: BLE001
                pass

    def finish(self) -> dict:
        """{"pull": ..., "candidates": ...} (+ "pull_error" when the pull failed with a reason): waits for the server
        only for what is left of the budget."""
        if self.early is not None:
            return {"pull": self.early, "candidates": None}
        if self._thread is not None:
            self._thread.join(max(0.0, self._deadline - time.monotonic()))
        if self._signed_out:
            self._signed_out = False
            try:
                _key_revoked(self._cfg)
            except IndexerError:
                pass
        data, cands, error = self._data, self._cands, self._error
        if data is not None:
            try:
                return {"pull": _resolve_pull(self._cfg, self._target, data), "candidates": cands}
            except IndexerError as e:
                error = str(e)
            except Exception:  # noqa: BLE001
                error = STATE_ERROR
        return {"pull": None, "candidates": None, **({"pull_error": error} if error else {})}


def _declined(last, did: str) -> bool:
    return bool(last and last["alias"] == "" and last["alias_of"] == did)


# ---- linking a book to another copy ---------------------------------------------------------------------------

MAX_CANDIDATES = 5
_DOC_LIST_KEYS = ("documents", "items", "data", "results")
_DOC_ID_KEYS = ("document", "document_id", "document_hash", "hash", "id", "md5")
_DOC_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{7,127}")
_ARTICLE = re.compile(r"^(?:the|a|an) ")
_UNKNOWN_AUTHORS = {"", "unknown", "unknown author", "various", "anonymous"}


def _norm(text) -> str:
    """Lower case, no accents or punctuation, "&" as "and", no leading article: "The Chike & the River." == "chike and the river"."""
    if not isinstance(text, str):
        return ""
    t = "".join(c for c in unicodedata.normalize("NFKD", text.replace("&", " and ")) if not unicodedata.combining(c))
    return _ARTICLE.sub("", " ".join(re.sub(r"[\W_]+", " ", t.lower()).split()), count=1)


def _title_forms(title) -> set[str]:
    """The title as written and without a " - author" tail (a book named after its file: "Title - Author")."""
    if not isinstance(title, str):
        return set()
    forms = {_norm(title), _norm(re.split(r"\s[-–—]\s", title, maxsplit=1)[0])}
    return forms - {""}


_CONNECTORS = {"and", "with", "et", "und", "y"}


def _name_parts(norm: str) -> set[str]:
    """Words of a normalised author string that say who it is: no connectors between authors, no single initials."""
    return {w for w in norm.split() if len(w) > 1 and w not in _CONNECTORS}


def _authors_agree(a, b) -> bool:
    """True when either side names no author, else when they share a name part ("Achebe, Chinua" ~ "Chinua Achebe")."""
    na, nb = _norm(a), _norm(b)
    if na in _UNKNOWN_AUTHORS or nb in _UNKNOWN_AUTHORS:
        return True
    return bool(_name_parts(na) & _name_parts(nb))


def _documents(body) -> list:
    if isinstance(body, list):
        return body
    for k in _DOC_LIST_KEYS:
        if isinstance(body.get(k), list):
            return body[k]
    return []


def _newest_device(body: dict) -> str | None:
    devices = [d for d in body.get("devices", []) if isinstance(d, dict) and isinstance(d.get("device"), str)] \
        if isinstance(body.get("devices"), list) else []
    if devices:
        return max(devices, key=lambda d: _timestamp(d.get("timestamp")) or 0)["device"]
    return body["device"] if isinstance(body.get("device"), str) else None


def candidates(cfg: Config, path: str, force: bool = False) -> dict:
    """Copies of this book on the server (crosspoint's document list), matched by title and author, never our own id.
    A book the user declined to link is not offered again unless `force` (Book actions > Sync copy > Change)."""
    s = _active(cfg)
    if s is None:
        return {"enabled": False}
    with db.lock(cfg):
        conn = db.open_db(cfg)
        try:
            row = _book(conn, path)
            if row["ext"] not in _SYNC_EXTS:
                return {**_SKIPPED_OK, "skipped": "not-epub"}
            did = _kosync_id(cfg, conn, row)
            meta = conn.execute("select title, authors from v_books where path = ?", (path,)).fetchone()
            last = _state_row(conn, path)
        finally:
            conn.close()
    if not did:
        return {**_SKIPPED_OK, "skipped": "no-id"}
    document, is_linked = _document(did, last)
    linked = document if is_linked else None
    if not force and linked is None and last is not None and last["alias"] == "" and last["alias_of"] == did:
        return {**_SKIPPED_OK, "linked": linked, "candidates": [], "declined": True}
    return _candidates_net(s, did, linked, meta["title"], meta["authors"])


def _candidates_net(s: dict, did: str, linked: str | None, title, author) -> dict:
    """The server half of candidates: no database."""
    base = {**_SKIPPED_OK, "linked": linked}
    if s.get("source") == "readest":  # it links by title on the server
        return {**base, "candidates": [], "unsupported": True}
    try:
        status, body = _request(s, "GET", "/api/v1/documents", lists=True)
        if status in (404, 405, 501):
            return {**base, "candidates": [], "unsupported": True}
        if status != 200:
            raise IndexerError(f"The sync server answered HTTP {status}")
        forms = _title_forms(title)
        found = []
        for d in _documents(body):
            if not isinstance(d, dict):
                continue
            doc = next((d[k] for k in _DOC_ID_KEYS if isinstance(d.get(k), str) and d[k]), None)
            theirs = d.get("authors", d.get("author"))
            if isinstance(theirs, list):
                theirs = " & ".join(a for a in theirs if isinstance(a, str))
            if doc is None or doc == did or not _DOC_ID.fullmatch(doc) or any(c["document"] == doc for c in found):
                continue
            if forms & _title_forms(d.get("title")) and _authors_agree(author, theirs):
                found.append({"document": doc, "title": d["title"], "author": theirs if isinstance(theirs, str) else None,
                              "filename": d.get("filename") if isinstance(d.get("filename"), str) else None,
                              "device": None})
        found = found[:MAX_CANDIDATES]
        for c in found:
            try:
                st, prog = _request(s, "GET", f"/api/v1/progress/{quote(c['document'], safe='')}")
            except _Unreachable:
                break  # the names are a nicety: do not wait out a timeout per copy
            c["device"] = _newest_device(prog) if st == 200 else None
    except _Unauthorized:
        raise IndexerError(AUTH_ERROR) from None
    except _Unreachable:
        raise IndexerError("Could not reach the sync server") from None
    return {**base, "candidates": found}


def link(cfg: Config, path: str, document: str) -> dict:
    """Syncs this book under another copy's document id; "-" records that the user does not want a link (and unlinks).
    Local only: it works with sync off. The position we last pushed belonged to the old document, so it is forgotten and
    the next push is sent."""
    if document != "-" and not _DOC_ID.fullmatch(document):
        raise IndexerError("That is not a document id")
    with db.lock(cfg):
        conn = db.open_db(cfg)
        try:
            row = _book(conn, path)
            if row["ext"] not in _SYNC_EXTS:
                raise IndexerError("Only EPUB and MOBI books sync")
            did = _kosync_id(cfg, conn, row)
            if not did:
                raise IndexerError("Not synced yet, refresh the library first")
            if document == did:
                raise IndexerError("That is this copy's own id")
            alias = "" if document == "-" else document
            conn.execute("insert or ignore into kosync_state(path, pending) values (?, 0)", (path,))
            conn.execute("update kosync_state set alias = ?, alias_of = ?, last_xpointer = null, last_pushed_at = null, "
                         "pending = 0, queued_at = null where path = ?", (alias, did, path))
            conn.commit()
        finally:
            conn.close()
    return {"linked": alias or None, "declined": alias == ""}
