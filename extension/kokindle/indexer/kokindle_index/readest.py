"""Readest client: sign in with a code (an RFC 8628 device grant that yields a device key), browse the cloud
library and download an EPUB into documents/Readest.

Settings live in <state>/readest.json (mode 0600): version, base_url, key, key_id, username, the switches
send_highlights and send_sessions, and, once uploads are allowed, session {access_token, refresh_token, expires_at}.
The pending sign-ins are <state>/readest-signin.json and readest-uploads-signin.json (0600). The key goes only to
base_url as a Bearer token; it is never printed, logged or returned, and never sent to the download host. The
session goes only to base_url (and its refresh to Supabase), with the same rules; an upload's PUT carries no auth.
The one DELETE this module sends is the revoke of our own key at sign-out. Network calls never hold the index lock,
except retry_sessions, which refresh runs under it (as kosync.retry_pending does): bounded to RETRY_ROWS rows and
RETRY_BUDGET_S seconds a pass.
Writes to readest.json take <state>/readest.lock (flock), so a refresh in one process and a switch in another cannot
undo each other.

A download is written to documents/.kokindle-downloads/<id>.part and renamed to <id>.ready when complete, then
linked into documents/Readest. The work area is inside documents/ because /mnt/us is FUSE: it refuses (EPERM) a
rename or link between <state> and documents/, while moves within the documents tree work. The scan skips
dot-names. No OS error text reaches the UI: it is logged to stderr and the answer is "Download failed"."""
import contextlib
import errno
import fcntl
import functools
import hashlib
import http.client
import json
import os
import re
import sqlite3
import sys
import time
import unicodedata
from pathlib import Path
from urllib.parse import quote, urlsplit

from . import db, power
from .config import Config, IndexerError

DEFAULT_BASE = "https://web.readest.com"
CONNECT_TIMEOUT = 2.0
READ_TIMEOUT = 10.0
CHUNK_TIMEOUT = 30.0
CHUNK = 64 * 1024
PER_PAGE = 20
MIN_FREE = 50 << 20
NAME_MAX = 100
NEW_PART_S = 5  # a part this young may be a moment from its lock: its creator must not lose the file
READY_TTL_S = 24 * 3600
PLACE_LOCK_S = 30.0
LOCK_WAIT_S = 15.0
FOLDER = "Readest"
UNREACHABLE = "Readest unreachable"
SIGNED_OUT = "Sign in again"
UNAVAILABLE = "Readest library unavailable"
UPLOAD_FAILED = "Upload failed"
NEED_SESSION = "Allow uploads first"
SIGN_IN_FIRST = "Sign in to Readest first"
LOST_SESSION = "Allow uploads again"
QUOTA_FULL = "Readest storage is full"
SESSION_SLACK_S = 60
HIGHLIGHTS_FAILED = "Could not send highlights"
SESSION_FAILED = "Could not send reading time"
SESSION_TTL_S = 7 * 86400
RETRY_ROWS = 10
RETRY_BUDGET_S = 15.0
_TRANSIENT = (408, 425, 429)
CLIP_BATCH = 50  # Readest's per-request and per-book limits
CLIP_CAP = 256
# Public Supabase project values, the same ones Readest's own clients ship; not secrets.
SUPABASE_URL = "https://vbsyxfusjjqdxkjqlysc.supabase.co"
SUPABASE_ANON_KEY = (
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
    "eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6InZic3l4ZnVzampxZHhranFseXNjIiwicm9sZSI6ImFub24iLCJpYXQiOjE3"
    "MzQxMjM2NzEsImV4cCI6MjA0OTY5OTY3MX0."
    "3U5Uqaou_1SgrVe1eo9rApc0uKjqhpQdUXhvwUHmUfg"
)
_ASLEEP = {"ok": False, "error": "Kindle is asleep"}
_NOT_SIGNED_IN = {"ok": False, "error": "Not signed in", "signed_out": True}
_LOOPBACK = ("127.0.0.1", "localhost", "::1")
_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


class _Unreachable(Exception):
    """Timeout, refusal, TLS failure or a malformed answer. Carries no detail: it could echo a header."""


class SignedOut(IndexerError):
    pass


class NoSession(IndexerError):
    """Uploads were never allowed on this device (or the session was dropped)."""


class SessionLost(IndexerError):
    """The server refused the session or its refresh. The session is already gone from readest.json."""


# ---- settings -------------------------------------------------------------------------------------------------

def _write_json(path: Path, data: dict) -> None:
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


def _read_json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _settings(cfg: Config) -> dict | None:
    data = _read_json(cfg.readest_path)
    if data is None or not all(isinstance(data.get(k), str) and data[k] for k in ("base_url", "key")):
        return None
    return data


def _default_base() -> str:
    return (os.environ.get("KOKINDLE_READEST_URL") or DEFAULT_BASE).rstrip("/")


# ---- http -----------------------------------------------------------------------------------------------------

def _secure(u) -> bool:
    """The key and the sign-in code travel only over https. Loopback is exempt (tests, an SSH tunnel);
    KOKINDLE_READEST_INSECURE=1 lifts the rule for development against a fake server on the LAN."""
    return u.scheme == "https" or u.hostname in _LOOPBACK or os.environ.get("KOKINDLE_READEST_INSECURE") == "1"


def _connect(u, read_timeout: float) -> http.client.HTTPConnection:
    """Connected, with the 2 s connect timeout already replaced by `read_timeout`. Redirects are never followed."""
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ValueError("bad url")
    if u.scheme == "https":
        import ssl
        ctx = ssl.create_default_context()
        conn = http.client.HTTPSConnection(u.hostname, u.port, timeout=CONNECT_TIMEOUT, context=ctx)
        try:
            # The connect timeout covers the TCP connect only; a slow handshake gets the read timeout.
            http.client.HTTPConnection.connect(conn)
            conn.sock.settimeout(read_timeout)
            conn.sock = ctx.wrap_socket(conn.sock, server_hostname=u.hostname)
        except BaseException:
            conn.close()
            raise
    else:
        conn = http.client.HTTPConnection(u.hostname, u.port, timeout=CONNECT_TIMEOUT)
        conn.connect()
    conn.sock.settimeout(read_timeout)
    return conn


def _request(s: dict, method: str, path: str, body: dict | None = None,
             headers: dict | None = None) -> tuple[int, dict]:
    """(status, json object). Bearer auth when `s` has a key; a 401 then raises SignedOut. `headers` (a session's
    Authorization, Supabase's apikey) are sent as they are and never raise on a 401: the caller decides."""
    try:
        u = urlsplit(s["base_url"])
        if not _secure(u):
            raise ValueError("insecure url")
        conn = _connect(u, READ_TIMEOUT)
        try:
            sent = {"Accept": "application/json", **(headers or {})}
            if s.get("key"):
                sent["Authorization"] = f"Bearer {s['key']}"
            data = None
            if body is not None:
                data = json.dumps(body, separators=(",", ":")).encode("utf-8")
                sent["Content-Type"] = "application/json"
            conn.request(method, u.path.rstrip("/") + path, data, sent)
            r = conn.getresponse()
            raw = r.read(1 << 20)
        finally:
            conn.close()
    except (OSError, http.client.HTTPException, ValueError):
        raise _Unreachable from None
    if r.status == 401 and s.get("key"):
        raise SignedOut(SIGNED_OUT)
    try:
        parsed = json.loads(raw) if raw.strip() else {}
    except ValueError:
        parsed = {}
    return r.status, parsed if isinstance(parsed, dict) else {}


def _authed(cfg: Config, s: dict, method: str, path: str, body: dict | None = None,
            conn=None) -> tuple[int, dict]:
    """_request for the signed-in calls: a 401 means the key was revoked, so the settings go before the raise.
    conn: the caller holds the index lock and has the database open (the switch must not take the lock again)."""
    try:
        return _request(s, method, path, body)
    except SignedOut:
        try:
            _leave_readest(cfg, conn)
        finally:
            _forget_key(cfg)
        raise


def _forget_key(cfg: Config) -> None:
    """Removes readest.json under the settings lock, so a writer that read it earlier cannot write it back. Takes
    the settings lock alone: callers may hold the index lock (never the reverse), and never hold this one. A lock
    that stays busy does not stop it: the key is revoked or to be forgotten, and an unlink is atomic."""
    try:
        with _settings_lock(cfg):
            cfg.readest_path.unlink(missing_ok=True)
    except IndexerError:
        cfg.readest_path.unlink(missing_ok=True)


def _leave_readest(cfg: Config, conn=None) -> None:
    """Sync must not stay on a key this device no longer has."""
    from . import kosync  # kosync imports this module
    kosync.leave_readest(cfg, conn)


def _network(fn):
    """Asleep: no HTTP. Unreachable and signed-out become the UI's answers."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        if not power.awake(power.state()):
            return dict(_ASLEEP)
        try:
            return fn(*args, **kwargs)
        except _Unreachable:
            return {"ok": False, "error": UNREACHABLE}
        except SignedOut:
            return {"ok": False, "error": SIGNED_OUT, "signed_out": True}
        except NoSession:
            return {"ok": False, "error": NEED_SESSION}
        except SessionLost:
            return {"ok": False, "error": LOST_SESSION}
    return wrapper


# ---- sign-in, sign-out, status --------------------------------------------------------------------------------

def _num(v, default: int) -> int:
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else default


def _start(cfg: Config, base: str, pending: Path) -> dict:
    status, d = _request({"base_url": base}, "POST", "/api/auth/device/code", {})
    if status != 200 or not all(isinstance(d.get(k), str) and d[k] for k in ("device_code", "user_code")):
        return {"ok": False, "error": UNAVAILABLE}
    expires_in, interval = _num(d.get("expires_in"), 600), _num(d.get("interval"), 5)
    uri = d.get("verification_uri") if isinstance(d.get("verification_uri"), str) else f"{base}/link"
    complete = d.get("verification_uri_complete")
    _write_json(pending, {"device_code": d["device_code"], "interval": interval,
                          "expires_at": time.time() + expires_in, "base_url": base})
    return {"ok": True, "user_code": d["user_code"], "verification_uri": uri,
            "verification_uri_complete": complete if isinstance(complete, str) else uri,
            "expires_in": expires_in, "interval": interval}


def _poll(cfg: Config, pending: Path, grant: str | None, done) -> dict:
    """One poll of a pending code. `done(d, base)` turns the 200 answer into the result and clears `pending`."""
    p = _read_json(pending)
    if p is None or not isinstance(p.get("device_code"), str):
        return {"state": "none"}
    if not isinstance(p.get("expires_at"), (int, float)) or p["expires_at"] <= time.time():
        pending.unlink(missing_ok=True)
        return {"state": "expired"}
    base = p["base_url"] if isinstance(p.get("base_url"), str) else _default_base()
    body = {"device_code": p["device_code"], **({"grant": grant} if grant else {})}
    # Unreachable propagates to _network: the UI poller retries a failed call but reports a state "error" at once.
    status, d = _request({"base_url": base}, "POST", "/api/auth/device/token", body)
    if status == 200:
        return done(d, base)
    err = d.get("error")
    if err == "slow_down":
        interval = _num(p.get("interval"), 5) + 5
        _write_json(pending, {**p, "interval": interval})
        return {"state": "pending", "interval": interval}
    if err == "authorization_pending":
        return {"state": "pending"}
    if err == "expired_token":
        pending.unlink(missing_ok=True)
        return {"state": "expired"}
    if err == "access_denied":
        pending.unlink(missing_ok=True)
        return {"state": "error", "error": "Sign-in was declined"}
    return {"state": "error", "error": UNAVAILABLE}


@_network
def signin_start(cfg: Config) -> dict:
    return _start(cfg, _default_base(), cfg.readest_signin_path)


@_network
def signin_poll(cfg: Config) -> dict:
    def done(d: dict, base: str) -> dict:
        key, key_id, user = d.get("access_token"), d.get("id"), d.get("username")
        if not isinstance(key, str) or not key or not isinstance(key_id, str):
            return {"state": "error", "error": UNAVAILABLE}
        user = user if isinstance(user, str) else ""
        with _settings_lock(cfg):
            old = _read_json(cfg.readest_path) or {}
            kept = {k: old[k] for k in ("send_highlights", "send_sessions", "session") if k in old}
            _write_json(cfg.readest_path, {"version": 2, "base_url": base, "key": key, "key_id": key_id,
                                           "username": user, **kept})
        cfg.readest_signin_path.unlink(missing_ok=True)
        from . import kosync
        if kosync.current_source(cfg) == "readest":
            kosync.set_source(cfg, "readest")  # the new key; nothing is reset, as the source does not change
        return {"state": "done", "username": user}
    return _poll(cfg, cfg.readest_signin_path, None, done)


@_network
def signout(cfg: Config) -> dict:
    """The server revoke is best effort: whatever it answers, this device forgets the key."""
    s = _settings(cfg)
    if s is not None and isinstance(s.get("key_id"), str) and s["key_id"]:
        try:
            _request(s, "DELETE", f"/api/crosspoint/keys/{quote(s['key_id'], safe='')}")
        except (_Unreachable, SignedOut):
            pass
    try:
        _leave_readest(cfg)
    finally:
        cfg.readest_signin_path.unlink(missing_ok=True)
        cfg.readest_uploads_signin_path.unlink(missing_ok=True)
        _forget_key(cfg)  # the session goes with it
    return {"ok": True}


_OPTIONS = {"highlights": "send_highlights", "sessions": "send_sessions"}


def option_on(cfg: Config, name: str) -> bool:
    """A missing field means on."""
    s = _read_json(cfg.readest_path)
    return s is None or s.get(_OPTIONS[name]) is not False


def set_option(cfg: Config, name: str, on: bool) -> dict:
    if name not in _OPTIONS:
        raise IndexerError(f"unknown option: {name}")
    s = _change_settings(cfg, **{_OPTIONS[name]: on})
    if s is None:
        return dict(_NOT_SIGNED_IN)
    return {"send_highlights": s.get("send_highlights") is not False, "send_sessions": s.get("send_sessions") is not False}


def status(cfg: Config) -> dict:
    s = _settings(cfg)
    if s is None:
        return {"configured": False}
    return {"configured": True, "username": s.get("username") if isinstance(s.get("username"), str) else "",
            "send_highlights": s.get("send_highlights") is not False,
            "send_sessions": s.get("send_sessions") is not False, "uploads": _session(s) is not None}


# ---- uploads --------------------------------------------------------------------------------------------------
# Upload needs a Supabase session, not the device key: a second sign-in by code, with {"grant": "session"}.

def _session(s: dict) -> dict | None:
    v = s.get("session")
    ok = (isinstance(v, dict) and all(isinstance(v.get(k), str) and v[k] for k in ("access_token", "refresh_token"))
          and isinstance(v.get("expires_at"), (int, float)) and not isinstance(v.get("expires_at"), bool))
    return v if ok else None


@contextlib.contextmanager
def _settings_lock(cfg: Config):
    cfg.state.mkdir(parents=True, exist_ok=True)
    fd = os.open(cfg.readest_lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        deadline = time.monotonic() + LOCK_WAIT_S
        while not _lock_part(fd):
            if time.monotonic() >= deadline:
                raise IndexerError("Busy, try again")
            time.sleep(0.05)
        yield
    finally:
        os.close(fd)  # closing drops the flock


def _apply(cfg: Config, fields: dict) -> dict | None:
    """The caller holds the lock. Re-reads the file at the moment of writing; None drops a field."""
    s = _settings(cfg)
    if s is None:
        return None
    s = {**s, "version": 2}
    for k, v in fields.items():
        if v is None:
            s.pop(k, None)
        else:
            s[k] = v
    _write_json(cfg.readest_path, s)
    return s


def _change_settings(cfg: Config, **fields) -> dict | None:
    """The new settings, or None when signed out. A switch set during a long upload must not be undone."""
    with _settings_lock(cfg):
        return _apply(cfg, fields)


def _token_expiry(d: dict) -> int | None:
    at, left = d.get("expires_at"), d.get("expires_in")
    if isinstance(at, (int, float)) and not isinstance(at, bool) and at > 0:
        return int(at)
    if isinstance(left, (int, float)) and not isinstance(left, bool) and left > 0:
        return int(time.time() + left)
    return None


def _new_session(d: dict) -> dict | None:
    exp = _token_expiry(d)
    if exp is None or not all(isinstance(d.get(k), str) and d[k] for k in ("access_token", "refresh_token")):
        return None
    return {"access_token": d["access_token"], "refresh_token": d["refresh_token"], "expires_at": exp}


@_network
def uploads_start(cfg: Config) -> dict:
    s = _settings(cfg)
    if s is None:
        return dict(_NOT_SIGNED_IN)
    return _start(cfg, s["base_url"], cfg.readest_uploads_signin_path)


@_network
def uploads_poll(cfg: Config) -> dict:
    def done(d: dict, base: str) -> dict:
        session = _new_session(d)
        if session is None:
            return {"state": "error", "error": UNAVAILABLE}
        # Signed out while the code was pending, or before the write below.
        if _settings(cfg) is None or _change_settings(cfg, session=session) is None:
            cfg.readest_uploads_signin_path.unlink(missing_ok=True)
            return {"state": "error", "error": SIGN_IN_FIRST}
        cfg.readest_uploads_signin_path.unlink(missing_ok=True)
        return {"state": "done"}
    return _poll(cfg, cfg.readest_uploads_signin_path, "session", done)


def uploads_off(cfg: Config) -> dict:
    """Drops the session only: the key, username and switches stay. A pending upload journal stays too."""
    if _change_settings(cfg, session=None) is None:
        return dict(_NOT_SIGNED_IN)
    return {"uploads": False}


def _refresh(cfg: Config, used: dict) -> dict:
    """A new session for the one `used` that is stale or was refused. Under the settings lock: if another process
    already rotated it, that one is returned. A rejected refresh drops the session (only), and only if it is still
    the rejected one; a server fault or a bad answer leaves it for the next try."""
    with _settings_lock(cfg):
        s = _settings(cfg)
        stored = _session(s) if s is not None else None
        if stored is None:
            raise NoSession(NEED_SESSION)
        if stored["refresh_token"] != used["refresh_token"]:
            return stored
        base = os.environ.get("KOKINDLE_SUPABASE_URL") or SUPABASE_URL
        status, d = _request({"base_url": base.rstrip("/")}, "POST", "/auth/v1/token?grant_type=refresh_token",
                             {"refresh_token": used["refresh_token"]}, {"apikey": SUPABASE_ANON_KEY})
        s = _settings(cfg)
        now = _session(s) if s is not None else None
        if status in (400, 401, 403):
            if now is not None and now["refresh_token"] == used["refresh_token"]:
                _apply(cfg, {"session": None})
                raise SessionLost(LOST_SESSION)
            if now is None:
                raise NoSession(NEED_SESSION)
            return now
        new = _new_session(d) if status == 200 else None
        if new is None:
            raise _Unreachable
        _apply(cfg, {"session": new})
        return new


def _session_headers(cfg: Config, force: bool = False) -> dict:
    """force: refresh now, whatever expires_at says (the server just refused the access token)."""
    s = _settings(cfg)
    session = _session(s) if s is not None else None
    if session is None:
        raise NoSession(NEED_SESSION)
    if force or session["expires_at"] - time.time() < SESSION_SLACK_S:
        session = _refresh(cfg, session)
    return {"Authorization": f"Bearer {session['access_token']}"}


def _session_call(cfg: Config, s: dict, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    """A call to Readest with the session. A 401 gets one forced refresh and one retry; the session goes (the device
    key stays) only when that refresh is rejected. A second 401 comes back to the caller as a status."""
    target = {"base_url": s["base_url"]}
    status, d = _request(target, method, path, body, _session_headers(cfg))
    if status == 401:
        status, d = _request(target, method, path, body, _session_headers(cfg, force=True))
    return status, d


def _message(d: dict) -> str:
    for k in ("error_description", "msg", "message", "error"):
        if isinstance(d.get(k), str):
            return d[k]
    return ""


def _is_book_file(entry, h: str) -> bool:
    key = entry.get("file_key") if isinstance(entry, dict) else None
    # Real keys start with the account id: "<uuid>/Readest/Books/<h>/<h>.epub".
    if not isinstance(key, str) or not key.lower().endswith(".epub"):
        return False
    return key.startswith(f"Readest/Books/{h}/") or f"/Readest/Books/{h}/" in key


def _record(h: str, title: str, authors: list[str], now_ms: int) -> dict:
    meta = unicodedata.normalize("NFC", f"{title}|{','.join(authors)}|")
    return {"hash": h, "bookHash": h, "metaHash": hashlib.md5(meta.encode("utf-8")).hexdigest(), "format": "EPUB",
            "title": title, "sourceTitle": title, "author": ", ".join(authors), "tags": [],
            "createdAt": now_ms, "updatedAt": now_ms, "uploadedAt": now_ms}


def _put_file(url: str, f) -> bool:
    """PUT the open file to the signed URL: no credentials, https only (see _secure)."""
    u = urlsplit(url)
    if not _secure(u):
        return False
    size = os.fstat(f.fileno()).st_size
    try:
        conn = _connect(u, CHUNK_TIMEOUT)
        try:
            conn.request("PUT", (u.path or "/") + (f"?{u.query}" if u.query else ""), f,
                         {"Content-Length": str(size)})
            r = conn.getresponse()
            r.read(1 << 16)
        finally:
            conn.close()
    except (OSError, http.client.HTTPException, ValueError):
        return False
    return r.status in (200, 201, 204)


def _upload_row(cfg: Config, path: str):
    with db.lock(cfg, timeout=PLACE_LOCK_S):
        conn = db.open_db(cfg)
        try:
            return conn.execute("select b.kosync_id, v.title, v.authors from books b join v_books v on v.path = b.path "
                                "where b.path = ? and b.ext = 'epub'", (path,)).fetchone()
        finally:
            conn.close()


@_network
def upload(cfg: Config, path: str) -> dict:
    try:
        return _upload(cfg, path)
    except OSError as e:
        print(f"kokindle: readest: upload failed: {type(e).__name__} errno={e.errno} {e.strerror}", file=sys.stderr)
        return {"ok": False, "error": UPLOAD_FAILED}


def _journal(cfg: Config) -> dict:
    d = _read_json(cfg.readest_uploads_pending_path)
    return {h: r for h, r in (d or {}).items() if isinstance(r, dict)}


def _journal_set(cfg: Config, h: str, record: dict | None) -> None:
    """Records of books whose file is up but whose /api/sync is not confirmed: the list answers "already" for those,
    and only this entry says the row is still owed."""
    with _settings_lock(cfg):
        j = _journal(cfg)
        if record is None:
            j.pop(h, None)
        else:
            j[h] = record
        if j:
            _write_json(cfg.readest_uploads_pending_path, j)
        else:
            cfg.readest_uploads_pending_path.unlink(missing_ok=True)


def _post_record(cfg: Config, s: dict, h: str, record: dict) -> bool:
    """/api/sync with one retry; the journal entry goes only after a 200. SessionLost keeps it."""
    for attempt in (1, 2):
        try:
            status, _ = _session_call(cfg, s, "POST", "/api/sync", {"books": [record], "notes": [], "configs": []})
        except _Unreachable:
            if attempt == 2:
                raise
            continue
        if status == 200:
            _journal_set(cfg, h, None)
            return True
    return False


def _upload(cfg: Config, path: str) -> dict:
    if not path.lower().endswith(".epub"):
        return {"ok": False, "error": "Only EPUB books can be uploaded"}
    s = _settings(cfg)
    if s is None:
        return dict(_NOT_SIGNED_IN)
    if _session(s) is None:
        raise NoSession(NEED_SESSION)
    try:
        row = _upload_row(cfg, path)
    except IndexerError:
        return {"ok": False, "error": "Busy, try again"}
    if row is None or not row[0]:
        return {"ok": False, "error": "Book not found"}
    h, title = row[0], row[1] or ""
    authors = [a for a in (row[2] or "").split(" & ") if a]
    failed = {"ok": False, "error": UPLOAD_FAILED}
    done = {"ok": True, "uploaded": True}
    with open(cfg.documents / path, "rb") as f:
        size = os.fstat(f.fileno()).st_size
        status, d = _session_call(cfg, s, "GET", f"/api/storage/list?bookHash={quote(h, safe='')}")
        files = d.get("files")
        if status != 200 or not isinstance(files, list):
            return failed
        if any(_is_book_file(e, h) for e in files):
            owed = _journal(cfg).get(h)
            if owed is None:
                return {"ok": True, "already": True}
            return done if _post_record(cfg, s, h, owed) else failed
        name = f"Readest/Books/{h}/{h}.epub"
        status, d = _session_call(cfg, s, "POST", "/api/storage/upload",
                                  {"fileName": name, "fileSize": size, "bookHash": h})
        if status == 403 and "quota" in _message(d).lower():
            return {"ok": False, "error": QUOTA_FULL}
        url = d.get("uploadUrl")
        if status != 200 or not isinstance(url, str):
            return failed
        record = _record(h, title, authors, int(time.time() * 1000))
        _journal_set(cfg, h, record)  # before the PUT: a PUT that lands but whose answer is lost still owes its row
        if not _put_file(url, f):
            return failed
    return done if _post_record(cfg, s, h, record) else failed


# ---- highlights -----------------------------------------------------------------------------------------------

def _busy(e: IndexerError) -> dict:
    return {"ok": False, "error": str(e)[:1].upper() + str(e)[1:]}


def _record_sent(cfg: Config, path: str, batch: list[dict], rejected: bool = False) -> None:
    """sent_at 0 marks an item Readest refused: it is not tried again and does not count to the book's cap."""
    with db.lock(cfg, timeout=PLACE_LOCK_S):
        conn = db.open_db(cfg)
        try:
            now = 0 if rejected else int(time.time())
            conn.executemany("insert or ignore into readest_highlights(path, item_id, sent_at) values (?, ?, ?)",
                             [(path, i["id"], now) for i in batch])
            conn.commit()
        finally:
            conn.close()


@_network
def send_highlights(cfg: Config, path: str) -> dict:
    """Sends this book's highlights that are not yet in readest_highlights, 50 to a request and 256 to a book (what
    Readest keeps). A batch counts as sent only after its 200. The network, the decode and the anchoring never run
    under the index lock."""
    from . import highlights
    s = _settings(cfg)
    if s is None:
        return dict(_NOT_SIGNED_IN)
    try:
        with db.lock(cfg, timeout=PLACE_LOCK_S):
            conn = db.open_db(cfg)
            try:
                snap = highlights.snapshot(cfg, conn, path)
            finally:
                conn.close()
        found = highlights.resolve(cfg, path, snap)  # the decode and the anchoring, outside the lock
    except IndexerError as e:
        return _busy(e)
    if not found["document"]:  # not an EPUB, or its id cannot be read: nothing to address
        return {"ok": True, "sent": 0, "skipped": found["skipped"], "total": found["total"]}
    room = max(0, CLIP_CAP - found["sent"])
    todo = found["items"][:room]
    url = f"/api/crosspoint/api/v1/clippings/{quote(found['document'], safe='')}"
    sent = rejected = 0
    failed = {"ok": False, "error": HIGHLIGHTS_FAILED, "total": found["total"]}

    def put(items: list[dict]) -> int:
        return _authed(cfg, s, "PUT", url, {"items": items})[0]

    for at in range(0, len(todo), CLIP_BATCH):
        batch = todo[at:at + CLIP_BATCH]
        status = put(batch)
        # A 400 names no item: try them one by one, so a single bad one cannot hold back the rest for good.
        singles = (([i], put([i]) if len(batch) > 1 else 400) for i in batch) if status == 400 else [(batch, status)]
        for items, code in singles:
            if code not in (200, 400):
                return {**failed, "sent": sent}
            try:
                _record_sent(cfg, path, items, rejected=code == 400)  # unrecorded, it is sent again: Readest ignores a repeated id
            except IndexerError as e:
                return {**_busy(e), "sent": sent, "total": found["total"]}
            if code == 200:
                sent += len(items)
            else:
                rejected += len(items)
    res = {"ok": True, "sent": sent, "skipped": found["skipped"] + rejected, "total": found["total"]}
    if len(found["items"]) > room:
        res["capped"] = True
    return res


# ---- reading time ---------------------------------------------------------------------------------------------

def _post_session(cfg: Config, s: dict, body: dict, conn=None) -> tuple[str, dict]:
    """("ok" | "queue" | "rejected" | "signed_out", answer). queue: worth trying again later.
    A lost answer can duplicate a session on the retry: the API has no idempotency key."""
    try:
        status, d = _authed(cfg, s, "POST", "/api/crosspoint/sessions", body, conn)
    except _Unreachable:
        return "queue", {}
    except SignedOut:
        return "signed_out", {}
    if 200 <= status < 300:
        return "ok", d
    return ("queue" if status >= 500 or status in _TRANSIENT else "rejected"), d


def _queue_session(cfg: Config, row: tuple) -> dict:
    try:
        with db.lock(cfg, timeout=PLACE_LOCK_S):
            conn = db.open_db(cfg)
            try:
                conn.execute("insert into readest_sessions_pending(path, start_time, duration, start_bp, end_bp, "
                             "queued_at) values (?,?,?,?,?,?)", (*row, int(time.time())))
                conn.commit()
            finally:
                conn.close()
    except IndexerError as e:
        return _busy(e)
    return {"ok": True, "queued": True}


def send_session(cfg: Config, path: str, start_time: int, duration: int, start_bp: int, end_bp: int) -> dict:
    """Posts one reading session, or queues it (readest_sessions_pending) when the device is asleep or Readest is
    unreachable or failing; refresh retries the queue. The network never runs under the index lock."""
    s = _settings(cfg)
    if s is None:
        return dict(_NOT_SIGNED_IN)
    try:
        with db.lock(cfg, timeout=PLACE_LOCK_S):
            conn = db.open_db(cfg)
            try:
                from . import kosync
                document = kosync._kosync_id(cfg, conn, kosync._book(conn, path))
            finally:
                conn.close()
    except IndexerError as e:
        return _busy(e)
    if not document:
        return {"ok": False, "error": SESSION_FAILED}
    row = (path, start_time, duration, start_bp, end_bp)
    if not power.awake(power.state()):
        return _queue_session(cfg, row)
    body = {"document": document, "start_time": start_time, "duration": duration, "start_bp": start_bp,
            "end_bp": end_bp}
    kind, d = _post_session(cfg, s, body)
    if kind == "ok":
        pages = d.get("pages")
        return {"ok": True, **({"pages": pages} if isinstance(pages, int) and not isinstance(pages, bool) else {})}
    if kind == "queue":
        return _queue_session(cfg, row)
    if kind == "signed_out":
        return {"ok": False, "error": SIGNED_OUT, "signed_out": True}
    return {"ok": False, "error": SESSION_FAILED}


def retry_sessions(cfg: Config, conn) -> dict | None:
    """Called by refresh with the index lock held, while awake. Drops sessions queued more than 7 days ago, then posts
    up to RETRY_ROWS of the rest in order, for at most RETRY_BUDGET_S; the others wait for the next refresh. The first
    failure on Readest's side ends the pass; a session Readest refuses is dropped. The network runs under the lock
    here, like kosync.retry_pending."""
    old = conn.execute("delete from readest_sessions_pending where queued_at < ?", (int(time.time()) - SESSION_TTL_S,))
    dropped = old.rowcount
    conn.commit()
    rows = conn.execute("select p.id, b.kosync_id, p.start_time, p.duration, p.start_bp, p.end_bp from "
                        "readest_sessions_pending p left join books b on b.path = p.path order by p.id").fetchall()
    s = _settings(cfg)
    if not rows or s is None or not option_on(cfg, "sessions"):
        return {"pending": len(rows), "sent": 0, "dropped": dropped} if rows or dropped else None
    sent = 0
    t0 = time.monotonic()
    for at, (rid, document, start, duration, start_bp, end_bp) in enumerate(rows):
        if at >= RETRY_ROWS or time.monotonic() - t0 > RETRY_BUDGET_S:
            break
        if document:
            body = {"document": document, "start_time": start, "duration": duration, "start_bp": start_bp,
                    "end_bp": end_bp}
            kind, _ = _post_session(cfg, s, body, conn)
            if kind in ("queue", "signed_out"):
                break
        else:
            kind = "rejected"  # the book is gone
        conn.execute("delete from readest_sessions_pending where id = ?", (rid,))
        conn.commit()
        if kind == "ok":
            sent += 1
        else:
            dropped += 1
    return {"pending": len(rows), "sent": sent, "dropped": dropped}


# ---- library --------------------------------------------------------------------------------------------------



def _on_kindle(cfg: Config, ids: list[str]) -> dict[str, str]:
    """id -> path of the book already indexed with that kosync_id. Read-only, under the lock."""
    if not ids:
        return {}
    with db.lock(cfg):
        conn = db.open_db(cfg)
        try:
            marks = ",".join("?" * len(ids))
            rows = conn.execute(f"select kosync_id, min(path) from books where kosync_id in ({marks}) "
                                "group by kosync_id", ids).fetchall()
        finally:
            conn.close()
    return {r[0]: r[1] for r in rows}


@_network
def books(cfg: Config, page: int = 1, q: str = "") -> dict:
    s = _settings(cfg)
    if s is None:
        return dict(_NOT_SIGNED_IN)
    page = max(1, int(page))
    target = f"/api/crosspoint/books?per_page={PER_PAGE}&page={page}" + (f"&q={quote(q, safe='')}" if q else "")
    status, d = _authed(cfg, s, "GET", target)
    raw = d.get("items")
    if status != 200 or not isinstance(raw, list):
        return {"ok": False, "error": UNAVAILABLE}
    more = len(raw) > PER_PAGE
    rows = [r for r in raw[:PER_PAGE] if isinstance(r, dict) and isinstance(r.get("id"), str) and r["id"]]
    try:
        have = _on_kindle(cfg, [r["id"] for r in rows])
    except IndexerError:  # a busy index must not fail the page
        have = {}
    return {"ok": True, "page": page, "more": more, "items": [
        {"id": r["id"], "title": r["title"] if isinstance(r.get("title"), str) else "",
         "author": r["author"] if isinstance(r.get("author"), str) else "",
         "on_kindle": r["id"] in have, "path": have.get(r["id"])} for r in rows]}


# ---- download -------------------------------------------------------------------------------------------------

def _utf8_prefix(text: str, limit: int) -> str:
    return text.encode("utf-8")[:limit].decode("utf-8", "ignore")


_BAD_CHARS = frozenset('/\\:*?"<>|')  # path separators, and what FAT-style storage rejects


def safe_name(title: str, author: str | None = None, book_id: str = "") -> str:
    """A file name of at most NAME_MAX bytes, ending .epub. The author is not part of it. An empty title falls back
    to the first 8 characters of the book id."""
    t = title.encode("utf-8", "ignore").decode("utf-8")  # a lone surrogate would not encode
    t = "".join(" " if c in _BAD_CHARS or unicodedata.category(c) == "Cc" else c
                for c in t if unicodedata.category(c) != "Cf")
    t = re.sub(r"\.{2,}", ".", t)
    t = re.sub(r"\s+", " ", t).lstrip(". ")
    t = _utf8_prefix(t, NAME_MAX - len(".epub")).rstrip(". ")
    return f"{t or book_id[:8] or 'book'}.epub"


def _candidates(name: str):
    """`name`, then `stem (2).epub`, `stem (3).epub` ... each within NAME_MAX bytes."""
    yield name
    stem = name[:-len(".epub")]
    n = 2
    while True:
        tail = f" ({n}).epub"
        yield _utf8_prefix(stem, NAME_MAX - len(tail)).rstrip(". ") + tail
        n += 1


def _put(part: Path, folder: Path, name: str) -> str:
    """Move `part` to the first free candidate name without ever replacing a file. A hard link fails with
    EEXIST when the name is taken; where links are unsupported, an O_EXCL placeholder claims the name."""
    use_link = True
    for cand in _candidates(name):
        dest = folder / cand
        if use_link:
            try:
                os.link(part, dest)
            except FileExistsError:
                continue
            except OSError:
                use_link = False
            else:
                part.unlink(missing_ok=True)
                return cand
        try:
            os.close(os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
        except FileExistsError:
            continue
        try:
            os.replace(part, dest)
        except BaseException:
            dest.unlink(missing_ok=True)
            raise
        return cand


def _free_bytes(path: Path) -> int:
    st = os.statvfs(path)
    return st.f_bavail * st.f_frsize


class _DownloadFailed(Exception):
    pass


class _NoSpace(Exception):
    pass


class _Busy(Exception):
    """Another call already owns this book's .part."""


def _lock_part(fd: int) -> bool:
    """True when locked, False when another process holds it; any other error propagates."""
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as e:
        if e.errno in (errno.EAGAIN, errno.EWOULDBLOCK, errno.EACCES):
            return False
        raise
    return True


def _stream(cfg: Config, url: str, part: Path):
    """Downloads into `part` and returns the finished file renamed to <id>.ready, still open and flock-ed. The
    rename is the completeness marker: a .part is never trusted, because a killed download leaves a prefix that
    can even have the book's partial MD5. The lock lives as long as the file object, and follows the inode through
    the rename. The caller closes it. Object storage gets no credentials and no redirect is followed. Raises
    _DownloadFailed, _NoSpace or _Busy; files this call created are removed on any failure, one it did not create
    is never touched."""
    u = urlsplit(url)
    if not _secure(u):
        raise _DownloadFailed
    ready = part.with_suffix(".ready")
    if _free_bytes(cfg.documents) < MIN_FREE:
        raise _NoSpace
    f = None
    try:
        conn = _connect(u, CHUNK_TIMEOUT)
        try:
            conn.request("GET", (u.path or "/") + (f"?{u.query}" if u.query else ""), headers={"Accept": "*/*"})
            r = conn.getresponse()
            size = r.getheader("Content-Length")
            if r.status != 200 or size is None or not size.isdigit() or int(size) == 0:
                raise _DownloadFailed
            size = int(size)
            if _free_bytes(cfg.documents) < size + MIN_FREE:
                raise _NoSpace
            try:
                fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                raise _Busy from None
            f = os.fdopen(fd, "wb")
            # A call that found the new, empty file may hold the lock for an instant.
            for _ in range(20):
                if _lock_part(fd):
                    break
                time.sleep(0.1)
            else:
                raise _DownloadFailed
            got = 0
            # http.client never returns more than Content-Length, so an overlong body cannot get in.
            while chunk := r.read(CHUNK):
                got += len(chunk)
                f.write(chunk)
            f.flush()
            os.fsync(f.fileno())
        finally:
            conn.close()
        if got != size:
            raise _DownloadFailed
        os.rename(part, ready)
        return f
    except (OSError, http.client.HTTPException, ValueError):
        failure = _DownloadFailed()
    except BaseException:
        _discard(f, part, ready)
        raise
    _discard(f, part, ready)
    raise failure from None


def _discard(f, *paths: Path) -> None:
    """Only after a failure of a stream that created `f`: close it and remove what it left."""
    if f is None:
        return
    with contextlib.suppress(OSError):
        f.close()
    for p in paths:
        p.unlink(missing_ok=True)


def _fresh(p: Path, window: float) -> bool:
    try:
        return time.time() - p.stat().st_mtime < window
    except OSError:
        return False


@contextlib.contextmanager
def _claim(path: Path):
    """Yield True with the file flock-ed, False if it is missing; _Busy if another call holds it (a download or
    a placement is running)."""
    try:
        fd = os.open(path, os.O_RDWR)
    except FileNotFoundError:
        yield False
        return
    try:
        if not _lock_part(fd):
            raise _Busy
        yield True
    finally:
        os.close(fd)


def _clean_parts(cfg: Config) -> None:
    """A .part nobody holds is abandoned (its writer died), whatever its length or hash; a .ready goes after a
    day. A file someone holds is never touched."""
    for p in cfg.downloads.glob("*.part"):
        if not _fresh(p, NEW_PART_S):
            _remove_unlocked(p)
    for p in cfg.downloads.glob("*.ready"):
        if not _fresh(p, READY_TTL_S):
            _remove_unlocked(p)
    # 7b.1 first kept them in <state>/tmp, where placement fails on the Kindle. Nobody writes there now.
    for p in (*cfg.tmp.glob("*.part"), *cfg.tmp.glob("*.ready")):
        _remove_unlocked(p)
    with contextlib.suppress(OSError):
        cfg.tmp.rmdir()


def _remove_unlocked(p: Path) -> None:
    try:
        with _claim(p) as found:
            if found:
                p.unlink(missing_ok=True)
    except _Busy:
        pass


@_network
def download(cfg: Config, book_id: str, title: str = "", author: str = "") -> dict:
    try:
        return _download(cfg, book_id, title)
    except OSError as e:
        # The UI shows the message as it is; an errno text with paths means nothing to the reader.
        print(f"kokindle: readest: download failed: {type(e).__name__} errno={e.errno} {e.strerror}",
              file=sys.stderr)
        return {"ok": False, "error": "Download failed"}


def _download(cfg: Config, book_id: str, title: str) -> dict:
    try:
        _clean_parts(cfg)
    except OSError:
        pass
    s = _settings(cfg)
    if s is None:
        return dict(_NOT_SIGNED_IN)
    not_found = {"ok": False, "error": "Not in your Readest library"}
    if not _ID.fullmatch(book_id):
        return not_found
    have = _on_kindle(cfg, [book_id])
    if book_id in have:
        return {"ok": True, "path": have[book_id], "already": True}
    busy = {"ok": False, "error": "Already downloading"}
    part = cfg.downloads / f"{book_id}.part"
    ready = part.with_suffix(".ready")
    try:
        with _claim(ready) as found:
            if found:
                # Complete, left by a download that found the index busy. The lock stays until it is placed.
                return _place(cfg, book_id, ready, title)
        with _claim(part) as found:
            if found:
                if _fresh(part, NEW_PART_S):
                    return busy
                part.unlink(missing_ok=True)  # its writer is gone
    except _Busy:
        return busy
    status, d = _authed(cfg, s, "GET", f"/api/crosspoint/books/{book_id}")
    if status == 404:
        return not_found
    url = d.get("downloadUrl")
    if status != 200 or not isinstance(url, str):
        return {"ok": False, "error": UNAVAILABLE}
    cfg.downloads.mkdir(parents=True, exist_ok=True)
    try:
        f = _stream(cfg, url, part)
    except _NoSpace:
        return {"ok": False, "error": "Not enough space"}
    except _Busy:
        return busy
    except (_DownloadFailed, OSError):
        return {"ok": False, "error": "Download failed"}
    try:
        return _place(cfg, book_id, ready, title)  # still locked: no other call takes the file meanwhile
    finally:
        f.close()


def _matches(part: Path, book_id: str) -> bool:
    from .kosync_id import partial_md5
    try:
        return partial_md5(part) == book_id
    except OSError:
        return False


def _place(cfg: Config, book_id: str, part: Path, title: str) -> dict:
    """Move the finished <id>.ready into documents/Readest and index it. If the index stays busy the file is kept, so
    the next call can place it without downloading again."""
    if not _matches(part, book_id):
        # Soft check: an import may have hashed a file Readest changed later, so the book stays.
        print(f"kokindle: readest: downloaded file hash differs from book id {book_id}", file=sys.stderr)
    folder = cfg.documents / FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    with contextlib.ExitStack() as stack:
        try:
            stack.enter_context(db.lock(cfg, timeout=PLACE_LOCK_S))
        except IndexerError:
            return {"ok": False, "error": "Busy, try again"}
        try:
            with contextlib.suppress(PermissionError):  # created 0600; a book in documents/ is not private
                os.chmod(part, 0o644)
            name = _put(part, folder, safe_name(title, None, book_id))
        except FileNotFoundError:
            return {"ok": False, "error": "Download failed"}
        conn = db.open_db(cfg)
        try:
            from . import refresh
            try:
                refresh.refresh(cfg, conn)
            except (IndexerError, OSError, sqlite3.Error) as e:
                print(f"kokindle: readest: refresh failed: {type(e).__name__}", file=sys.stderr)
        finally:
            conn.close()
    return {"ok": True, "path": f"{FOLDER}/{name}"}
