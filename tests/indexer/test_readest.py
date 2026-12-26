import hashlib
import json
import os
import secrets
import stat
import threading
import time
import unicodedata
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import pytest

from kokindle_index import kosync, power, readest
from kokindle_index.config import IndexerError
from kokindle_index.__main__ import main

KEY = "canary-" + secrets.token_hex(24)
SESS_ACCESS = "sess-access-" + secrets.token_hex(16)
SESS_REFRESH = "sess-refresh-" + secrets.token_hex(16)
NEW_ACCESS = "new-access-" + secrets.token_hex(16)
NEW_REFRESH = "new-refresh-" + secrets.token_hex(16)
LINK = "0123456789abcdef0123456789abcdef"


class FakeReadest:
    """A Readest device API on localhost that records every request."""

    def __init__(self):
        self.requests = []
        self.code = (200, {"device_code": "dc", "user_code": "BCDF-GHJK", "expires_in": 600, "interval": 5})
        self.token = (400, {"error": "authorization_pending"})
        self.books = (200, {"items": []})
        self.links = {}  # id -> (status, body)
        self.objects = {}  # path -> (bytes, declared Content-Length or None)
        self.delete_status = 200
        self.key = KEY
        self.redirects = {}  # object path -> Location
        self.on_link = None
        self.session_token = (200, {"access_token": SESS_ACCESS, "refresh_token": SESS_REFRESH,
                                    "expires_at": int(time.time()) + 3600, "expires_in": 3600,
                                    "token_type": "bearer", "user": {"id": "u1"}})
        self.refresh = (200, {"access_token": NEW_ACCESS, "refresh_token": NEW_REFRESH,
                              "expires_at": int(time.time()) + 3600, "expires_in": 3600, "token_type": "bearer"})
        self.session_ok = {SESS_ACCESS}  # access tokens the storage and sync calls accept
        self.listing = (200, {"files": []})
        self.upload = None  # None: a signed URL on this server
        self.put_status = 200
        self.sync = (200, {"books": []})
        self.sync_queue = []  # answers used first, one per /api/sync call
        self.on_refresh = None
        self.clippings = (200, {"until": 1})
        self.clippings_queue = []  # answers used first, one per clippings PUT
        self.sessions = (200, {"pages": 1})
        self.sessions_queue = []  # answers used first, one per sessions POST
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _answer(self, status, body, extra=None):
                raw = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str((extra or {}).get("length", len(raw))))
                self.end_headers()
                try:
                    self.wfile.write(raw)
                except OSError:
                    pass

            def _handle(self):
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n) if n else b""
                path = urlsplit(self.path).path
                is_put = self.command == "PUT"
                fake.requests.append({"method": self.command, "path": self.path,
                                      "headers": {k.lower(): v for k, v in self.headers.items()},
                                      "body": json.loads(raw) if raw and not is_put else None,
                                      **({"raw": raw} if is_put else {})})
                if is_put and path.startswith("/obj-upload/"):
                    return self._answer(fake.put_status, {})
                if path == "/auth/v1/token":
                    if fake.on_refresh:
                        fake.on_refresh()
                    return self._answer(*fake.refresh)
                if path.startswith(("/api/storage/", "/api/sync")):
                    token = (self.headers.get("Authorization") or "")[7:]
                    if token not in fake.session_ok:
                        return self._answer(401, {"error": "Not authenticated"})
                    if path == "/api/storage/list":
                        return self._answer(*fake.listing)
                    if path == "/api/storage/upload":
                        key = fake.requests[-1]["body"]["fileName"]
                        return self._answer(*(fake.upload or (200, {
                            "uploadUrl": f"{fake.url}/obj-upload/{key}?sig=abc", "fileKey": key,
                            "usage": 1, "quota": 100})))
                    if path == "/api/sync":
                        return self._answer(*(fake.sync_queue.pop(0) if fake.sync_queue else fake.sync))
                if path in fake.redirects:
                    self.send_response(302)
                    self.send_header("Location", fake.redirects[path])
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if path.startswith("/obj/"):
                    data, length = fake.objects.get(path, (None, None))
                    if data is None:
                        return self._answer(404, {})
                    return self._answer(200, data, {"length": len(data) if length is None else length})
                if path == "/api/auth/device/code":
                    return self._answer(*fake.code)
                if path == "/api/auth/device/token":
                    grant = (fake.requests[-1]["body"] or {}).get("grant")
                    return self._answer(*(fake.session_token if grant == "session" else fake.token))
                if path.startswith("/api/crosspoint/") and \
                        self.headers.get("Authorization") != f"Bearer {fake.key}":
                    return self._answer(401, {"error": "Unauthorized"})
                if self.command == "POST" and path == "/api/crosspoint/sessions":
                    return self._answer(*(fake.sessions_queue.pop(0) if fake.sessions_queue else fake.sessions))
                if self.command == "PUT" and path.startswith("/api/crosspoint/api/v1/clippings/"):
                    return self._answer(*(fake.clippings_queue.pop(0) if fake.clippings_queue else fake.clippings))
                if self.command == "DELETE" and path.startswith("/api/crosspoint/keys/"):
                    return self._answer(fake.delete_status, {})
                if self.command == "GET" and path == "/api/crosspoint/books":
                    return self._answer(*fake.books)
                if self.command == "GET" and path.startswith("/api/crosspoint/books/"):
                    if fake.on_link:
                        fake.on_link(path.rsplit("/", 1)[1])
                    return self._answer(*fake.links.get(path.rsplit("/", 1)[1], (404, {})))
                return self._answer(404, {})

            do_GET = do_POST = do_PUT = do_DELETE = _handle

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=lambda: self.server.serve_forever(poll_interval=0.01), daemon=True).start()

    def calls(self, method=None, prefix=""):
        return [r for r in self.requests
                if (method is None or r["method"] == method) and r["path"].startswith(prefix)]


@pytest.fixture
def fake(monkeypatch):
    f = FakeReadest()
    monkeypatch.setenv("KOKINDLE_READEST_URL", f.url)
    monkeypatch.setenv("KOKINDLE_SUPABASE_URL", f.url)
    yield f
    f.server.shutdown()
    f.server.server_close()


@pytest.fixture(autouse=True)
def awake(monkeypatch):
    monkeypatch.setattr(power, "state", lambda: "active")


def run(capsys, *argv):
    code = main(list(argv))
    out = capsys.readouterr().out
    return code, json.loads(out.strip()), out


def mode(path):
    return stat.S_IMODE(path.stat().st_mode)


def sign_in(cfg, fake, key=KEY, key_id="kid1", username="u@example"):
    cfg.readest_path.write_text(json.dumps({"version": 1, "base_url": fake.url, "key": key,
                                            "key_id": key_id, "username": username}))
    os.chmod(cfg.readest_path, 0o600)


def start_signin(cfg, fake):
    fake.code = (200, {"device_code": "dc", "user_code": "BCDF-GHJK", "verification_uri": fake.url + "/link",
                       "verification_uri_complete": fake.url + "/link?code=BCDF-GHJK", "expires_in": 600,
                       "interval": 5})
    return readest.signin_start(cfg)


# ---- sign-in --------------------------------------------------------------------------------------------------

def test_signin_start_saves_device_code_privately(cfg, fake):
    res = start_signin(cfg, fake)
    assert res == {"ok": True, "user_code": "BCDF-GHJK", "verification_uri": fake.url + "/link",
                   "verification_uri_complete": fake.url + "/link?code=BCDF-GHJK", "expires_in": 600, "interval": 5}
    assert "dc" not in json.dumps(res)
    assert mode(cfg.readest_signin_path) == 0o600
    saved = json.loads(cfg.readest_signin_path.read_text())
    assert saved["device_code"] == "dc" and saved["interval"] == 5 and saved["expires_at"] > time.time()
    (req,) = fake.requests
    assert req["method"] == "POST" and req["path"] == "/api/auth/device/code"


def test_signin_start_unreachable(cfg, monkeypatch):
    monkeypatch.setenv("KOKINDLE_READEST_URL", "http://127.0.0.1:1")
    assert readest.signin_start(cfg) == {"ok": False, "error": "Readest unreachable"}
    assert not cfg.readest_signin_path.exists()


def test_signin_start_bad_answer(cfg, fake):
    fake.code = (200, {"nope": 1})
    res = readest.signin_start(cfg)
    assert res["ok"] is False and not cfg.readest_signin_path.exists()


def test_signin_poll_pending(cfg, fake):
    start_signin(cfg, fake)
    assert readest.signin_poll(cfg) == {"state": "pending"}
    assert cfg.readest_signin_path.exists()
    req = fake.calls("POST", "/api/auth/device/token")[0]
    assert req["body"] == {"device_code": "dc"}


def test_signin_poll_done_writes_key_file(cfg, fake, capsys):
    start_signin(cfg, fake)
    fake.token = (200, {"access_token": KEY, "token_type": "bearer", "id": "kid1", "username": "u@example"})
    code, res, out = run(capsys, "readest-signin-poll")
    assert code == 0 and res == {"ok": True, "state": "done", "username": "u@example"}
    assert KEY not in out
    assert mode(cfg.readest_path) == 0o600
    assert json.loads(cfg.readest_path.read_text()) == {
        "version": 2, "base_url": fake.url, "key": KEY, "key_id": "kid1", "username": "u@example"}
    assert not cfg.readest_signin_path.exists()


def test_signin_poll_expired(cfg, fake):
    start_signin(cfg, fake)
    fake.token = (400, {"error": "expired_token"})
    assert readest.signin_poll(cfg) == {"state": "expired"}
    assert not cfg.readest_signin_path.exists()


def test_signin_poll_expired_locally_makes_no_http(cfg, fake):
    start_signin(cfg, fake)
    saved = json.loads(cfg.readest_signin_path.read_text())
    cfg.readest_signin_path.write_text(json.dumps({**saved, "expires_at": time.time() - 1}))
    n = len(fake.requests)
    assert readest.signin_poll(cfg) == {"state": "expired"}
    assert len(fake.requests) == n and not cfg.readest_signin_path.exists()


def test_signin_poll_denied(cfg, fake):
    start_signin(cfg, fake)
    fake.token = (400, {"error": "access_denied"})
    res = readest.signin_poll(cfg)
    assert res["state"] == "error" and res["error"] and not cfg.readest_signin_path.exists()


def test_signin_poll_unreachable_keeps_the_code(cfg, fake, monkeypatch):
    start_signin(cfg, fake)
    saved = json.loads(cfg.readest_signin_path.read_text())
    cfg.readest_signin_path.write_text(json.dumps({**saved, "base_url": "http://127.0.0.1:1"}))
    assert readest.signin_poll(cfg) == {"ok": False, "error": "Readest unreachable"}
    assert cfg.readest_signin_path.exists()


def test_signin_poll_without_start(cfg, fake):
    assert readest.signin_poll(cfg) == {"state": "none"}
    assert fake.requests == []


def test_signin_poll_incomplete_token_is_an_error(cfg, fake):
    start_signin(cfg, fake)
    fake.token = (200, {"token_type": "bearer"})
    assert readest.signin_poll(cfg)["state"] == "error"
    assert not cfg.readest_path.exists()


# ---- sign-out, status -----------------------------------------------------------------------------------------

def test_signout_revokes_then_deletes(cfg, fake):
    sign_in(cfg, fake)
    start_signin(cfg, fake)
    assert readest.signout(cfg) == {"ok": True}
    (req,) = fake.calls("DELETE")
    assert req["path"] == "/api/crosspoint/keys/kid1"
    assert not cfg.readest_path.exists() and not cfg.readest_signin_path.exists()


def test_signout_server_error_still_signs_out(cfg, fake):
    sign_in(cfg, fake)
    fake.delete_status = 500
    assert readest.signout(cfg) == {"ok": True}
    assert not cfg.readest_path.exists()


def test_signout_unreachable_still_signs_out(cfg, fake):
    sign_in(cfg, fake)
    s = json.loads(cfg.readest_path.read_text())
    cfg.readest_path.write_text(json.dumps({**s, "base_url": "http://127.0.0.1:1"}))
    assert readest.signout(cfg) == {"ok": True}
    assert not cfg.readest_path.exists()


def kosync_files(cfg, fake, custom):
    live = {"url": fake.url + "/api/crosspoint", "username": "u@example", "key": "a" * 32, "device_id": "d" * 32,
            "enabled": True, "source": "readest"}
    cfg.kosync_path.write_text(json.dumps(live))
    if custom is not None:
        cfg.kosync_custom_path.write_text(json.dumps(custom))
    return live


def test_signout_while_readest_restores_custom(cfg, fake):
    sign_in(cfg, fake)
    old = {"url": "http://kos.example", "username": "ayo", "key": "b" * 32, "device_id": "d" * 32, "enabled": True}
    kosync_files(cfg, fake, old)
    assert readest.signout(cfg) == {"ok": True}
    assert json.loads(cfg.kosync_path.read_text()) == {**old, "source": "custom"}
    assert not cfg.kosync_custom_path.exists() and not cfg.readest_path.exists()


def test_signout_while_readest_without_a_custom_login_turns_sync_off(cfg, fake):
    sign_in(cfg, fake)
    kosync_files(cfg, fake, None)
    assert readest.signout(cfg) == {"ok": True}
    assert not cfg.kosync_path.exists()


def test_signout_leaves_a_custom_login_alone(cfg, fake):
    sign_in(cfg, fake)
    old = {"url": "http://kos.example", "username": "ayo", "key": "b" * 32, "device_id": "d" * 32, "enabled": True}
    cfg.kosync_path.write_text(json.dumps(old))
    assert readest.signout(cfg) == {"ok": True}
    assert json.loads(cfg.kosync_path.read_text()) == old


def test_signout_removes_the_key_even_when_switching_back_fails(cfg, fake, monkeypatch):
    sign_in(cfg, fake)
    kosync_files(cfg, fake, None)

    def boom(*a, **k):
        raise IndexerError("busy, try again")
    monkeypatch.setattr(kosync, "set_source", boom)
    with pytest.raises(IndexerError):
        readest.signout(cfg)
    assert not cfg.readest_path.exists() and not cfg.readest_signin_path.exists()


def test_a_revoked_key_while_readest_switches_back(cfg, fake):
    sign_in(cfg, fake, key="stale")
    old = {"url": "http://kos.example", "username": "ayo", "key": "b" * 32, "device_id": "d" * 32, "enabled": True}
    kosync_files(cfg, fake, old)
    res = readest.books(cfg)
    assert res["signed_out"] is True and not cfg.readest_path.exists()
    assert json.loads(cfg.kosync_path.read_text()) == {**old, "source": "custom"}


def test_signin_again_while_readest_refreshes_the_key(cfg, fake):
    sign_in(cfg, fake)
    old = {"url": "http://kos.example", "username": "ayo", "key": "b" * 32, "device_id": "d" * 32, "enabled": True}
    kosync_files(cfg, fake, old)
    start_signin(cfg, fake)
    fake.token = (200, {"access_token": "newkey", "id": "kid2", "username": "u@example"})
    assert readest.signin_poll(cfg)["state"] == "done"
    s = json.loads(cfg.kosync_path.read_text())
    assert s["key"] == hashlib.md5(b"newkey").hexdigest() and s["source"] == "readest" and s["enabled"] is True
    assert json.loads(cfg.kosync_custom_path.read_text()) == old


def test_signin_while_custom_leaves_kosync_alone(cfg, fake):
    old = {"url": "http://kos.example", "username": "ayo", "key": "b" * 32, "device_id": "d" * 32, "enabled": True}
    cfg.kosync_path.write_text(json.dumps(old))
    start_signin(cfg, fake)
    fake.token = (200, {"access_token": "newkey", "id": "kid2", "username": "u@example"})
    readest.signin_poll(cfg)
    assert json.loads(cfg.kosync_path.read_text()) == old


def test_signout_when_signed_out(cfg, fake):
    assert readest.signout(cfg) == {"ok": True}
    assert fake.requests == []


def test_status_reads_file_only(cfg, fake):
    assert readest.status(cfg) == {"configured": False}
    sign_in(cfg, fake)
    fake.server.shutdown()
    assert readest.status(cfg) == {"configured": True, "username": "u@example", "send_highlights": True,
                                   "send_sessions": True, "uploads": False}
    assert fake.requests == []


def test_status_does_not_return_the_key(cfg, fake, capsys):
    sign_in(cfg, fake)
    _, res, out = run(capsys, "readest-status")
    assert res == {"ok": True, "configured": True, "username": "u@example", "send_highlights": True,
                          "send_sessions": True, "uploads": False} and KEY not in out


def test_unauthorized_call_deletes_the_settings_and_raises(cfg, fake):
    sign_in(cfg, fake, key="stale")
    s = readest._settings(cfg)
    with pytest.raises(readest.SignedOut):
        readest._authed(cfg, s, "GET", "/api/crosspoint/books")
    assert not cfg.readest_path.exists()


def test_request_sends_bearer_only_with_a_key(cfg, fake):
    readest._request({"base_url": fake.url}, "POST", "/api/auth/device/code", {})
    readest._request({"base_url": fake.url, "key": KEY}, "GET", "/api/crosspoint/books")
    assert "authorization" not in fake.requests[0]["headers"]
    assert fake.requests[1]["headers"]["authorization"] == f"Bearer {KEY}"


def test_readest_option_defaults_and_set(cfg, fake, capsys):
    sign_in(cfg, fake)
    assert readest.option_on(cfg, "highlights") is True and readest.option_on(cfg, "sessions") is True
    assert readest.status(cfg)["send_highlights"] is True
    code, res, out = run(capsys, "readest-option", "highlights", "off")
    assert code == 0 and res == {"ok": True, "send_highlights": False, "send_sessions": True} and KEY not in out
    assert readest.option_on(cfg, "highlights") is False and readest.option_on(cfg, "sessions") is True
    _, res, _ = run(capsys, "readest-option", "sessions", "off")
    assert res == {"ok": True, "send_highlights": False, "send_sessions": False}
    assert readest.status(cfg) == {"configured": True, "username": "u@example", "send_highlights": False,
                                   "send_sessions": False, "uploads": False}
    _, res, _ = run(capsys, "readest-option", "highlights", "on")
    assert res["send_highlights"] is True and fake.requests == []


def test_readest_option_when_signed_out(cfg, fake, capsys):
    code, res, _ = run(capsys, "readest-option", "highlights", "off")
    assert code == 1 and res["ok"] is False and not cfg.readest_path.exists()
    assert readest.option_on(cfg, "highlights") is True


def test_readest_json_version_2_keeps_key(cfg, fake):
    sign_in(cfg, fake)
    readest.set_option(cfg, "sessions", False)
    saved = json.loads(cfg.readest_path.read_text())
    assert saved == {"version": 2, "base_url": fake.url, "key": KEY, "key_id": "kid1", "username": "u@example",
                     "send_sessions": False}
    assert mode(cfg.readest_path) == 0o600


# ---- asleep ---------------------------------------------------------------------------------------------------

def test_asleep_no_http(cfg, fake, monkeypatch):
    sign_in(cfg, fake)
    start_signin(cfg, fake)
    n = len(fake.requests)
    monkeypatch.setattr(power, "state", lambda: "screenSaver")
    asleep = {"ok": False, "error": "Kindle is asleep"}
    assert readest.signin_start(cfg) == asleep
    assert readest.signin_poll(cfg) == asleep
    assert readest.signout(cfg) == asleep
    assert len(fake.requests) == n and cfg.readest_path.exists()


# ---- library list ---------------------------------------------------------------------------------------------

def item(i, **kw):
    return {"id": f"{i:032x}", "title": f"Book {i}", "author": f"Author {i}", "url": "x", **kw}


def indexed_book(cfg, rel, title):
    from conftest import make_epub
    from kokindle_index import db
    from kokindle_index.scan import scan
    make_epub(cfg.documents / rel, title=title, creators=["Ann"])
    conn = db.open_db(cfg)
    try:
        scan(cfg, conn)
        return conn.execute("select kosync_id from books where path = ?", (rel,)).fetchone()[0]
    finally:
        conn.close()


def test_books_page_and_more(cfg, fake):
    sign_in(cfg, fake)
    fake.books = (200, {"items": [item(i) for i in range(21)]})
    res = readest.books(cfg, 1, "")
    assert res["ok"] is True and res["more"] is True and res["page"] == 1 and len(res["items"]) == 20
    assert res["items"][0] == {"id": f"{0:032x}", "title": "Book 0", "author": "Author 0",
                               "on_kindle": False, "path": None}
    assert fake.requests[-1]["path"] == "/api/crosspoint/books?per_page=20&page=1"
    fake.books = (200, {"items": [item(i) for i in range(3)]})
    res = readest.books(cfg, 2, "a b&c")
    assert res["more"] is False and len(res["items"]) == 3 and res["page"] == 2
    assert fake.requests[-1]["path"] == "/api/crosspoint/books?per_page=20&page=2&q=a%20b%26c"


def test_books_null_author_and_junk_items(cfg, fake):
    sign_in(cfg, fake)
    fake.books = (200, {"items": [item(1, author=None), "junk", {"title": "no id"}]})
    (it,) = readest.books(cfg, 1, "")["items"]
    assert it["author"] == ""


def test_books_on_kindle(cfg, fake):
    sign_in(cfg, fake)
    kid = indexed_book(cfg, "Readest/A.epub", "A")
    fake.books = (200, {"items": [item(1, id=kid), item(2)]})
    on, off = readest.books(cfg, 1, "")["items"]
    assert on["on_kindle"] is True and on["path"] == "Readest/A.epub"
    assert off["on_kindle"] is False and off["path"] is None


def test_books_busy_index_still_lists(cfg, fake, monkeypatch):
    sign_in(cfg, fake)
    fake.books = (200, {"items": [item(1)]})

    def busy(*a, **k):
        raise IndexerError("busy, try again")
    monkeypatch.setattr(readest.db, "lock", busy)
    (it,) = readest.books(cfg, 1, "")["items"]
    assert it["on_kindle"] is False and it["path"] is None


def test_books_401_signs_out(cfg, fake):
    sign_in(cfg, fake, key="revoked")
    assert readest.books(cfg, 1, "") == {"ok": False, "error": "Sign in again", "signed_out": True}
    assert not cfg.readest_path.exists()


def test_books_not_signed_in(cfg, fake):
    res = readest.books(cfg, 1, "")
    assert res["ok"] is False and res["signed_out"] is True and fake.requests == []


def test_books_server_error(cfg, fake):
    sign_in(cfg, fake)
    fake.books = (500, {})
    assert readest.books(cfg, 1, "") == {"ok": False, "error": "Readest library unavailable"}


def test_books_asleep(cfg, fake, monkeypatch):
    sign_in(cfg, fake)
    monkeypatch.setattr(power, "state", lambda: "screenSaver")
    assert readest.books(cfg, 1, "") == {"ok": False, "error": "Kindle is asleep"}
    assert fake.requests == []


def test_books_cli(cfg, fake, capsys):
    sign_in(cfg, fake)
    fake.books = (200, {"items": [item(1)]})
    code, res, out = run(capsys, "readest-books", "--page", "3", "--q", "dune")
    assert code == 0 and res["ok"] is True and res["page"] == 3 and KEY not in out
    assert fake.requests[-1]["path"] == "/api/crosspoint/books?per_page=20&page=3&q=dune"


# ---- download -------------------------------------------------------------------------------------------------

def epub_bytes(tmp_path, title="T"):
    from conftest import make_epub
    from kokindle_index.kosync_id import partial_md5
    p = make_epub(tmp_path / "src" / f"{title}.epub", title=title, creators=["Ann"])
    return partial_md5(p), p.read_bytes()


def serve(fake, bid, data, length=None):
    fake.links[bid] = (200, {"downloadUrl": f"{fake.url}/obj/{bid}?sig=abc"})
    fake.objects[f"/obj/{bid}"] = (data, length)


def part_files(cfg):
    return [*cfg.downloads.glob("*.part"), *cfg.downloads.glob("*.ready")] if cfg.downloads.exists() else []


def test_download_moves_into_documents_and_indexes(cfg, fake, tmp_path):
    from kokindle_index import db
    sign_in(cfg, fake)
    bid, data = epub_bytes(tmp_path)
    serve(fake, bid, data)
    assert readest.download(cfg, bid, "T", "Ann") == {"ok": True, "path": "Readest/T.epub"}
    assert (cfg.documents / "Readest" / "T.epub").read_bytes() == data
    conn = db.open_db(cfg)
    try:
        assert [tuple(r) for r in conn.execute("select path, kosync_id from books")] == [("Readest/T.epub", bid)]
    finally:
        conn.close()
    assert part_files(cfg) == []
    obj = fake.calls("GET", "/obj/")[0]
    assert "authorization" not in obj["headers"]
    link = fake.calls("GET", "/api/crosspoint/books/")[0]
    assert link["headers"]["authorization"] == f"Bearer {KEY}"


def test_download_cli_hides_the_key(cfg, fake, tmp_path, capsys):
    sign_in(cfg, fake)
    bid, data = epub_bytes(tmp_path)
    serve(fake, bid, data)
    code, res, out = run(capsys, "readest-download", bid, "--title", "T", "--author", "Ann")
    assert code == 0 and res == {"ok": True, "path": "Readest/T.epub"} and KEY not in out


def test_download_truncated(cfg, fake, tmp_path):
    sign_in(cfg, fake)
    bid, data = epub_bytes(tmp_path)
    serve(fake, bid, data, length=len(data) + 500)
    assert readest.download(cfg, bid, "T", "") == {"ok": False, "error": "Download failed"}
    assert not (cfg.documents / "Readest").exists() or list((cfg.documents / "Readest").iterdir()) == []
    assert part_files(cfg) == []


def test_download_object_error(cfg, fake, tmp_path):
    sign_in(cfg, fake)
    bid, _ = epub_bytes(tmp_path)
    fake.links[bid] = (200, {"downloadUrl": f"{fake.url}/obj/missing"})
    assert readest.download(cfg, bid, "T", "") == {"ok": False, "error": "Download failed"}
    assert part_files(cfg) == []


def test_download_hash_mismatch_keeps_book(cfg, fake, tmp_path, capsys):
    sign_in(cfg, fake)
    _, data = epub_bytes(tmp_path)
    bid = "f" * 32
    serve(fake, bid, data)
    res = readest.download(cfg, bid, "T", "")
    assert res == {"ok": True, "path": "Readest/T.epub"}
    assert (cfg.documents / "Readest" / "T.epub").read_bytes() == data
    err = capsys.readouterr().err
    assert "hash" in err and KEY not in err


def test_download_name_collision(cfg, fake, tmp_path):
    from conftest import make_epub
    sign_in(cfg, fake)
    old = make_epub(cfg.documents / "Readest" / "T.epub", title="Other", creators=["Bo"])
    before = old.read_bytes()
    bid, data = epub_bytes(tmp_path)
    serve(fake, bid, data)
    assert readest.download(cfg, bid, "T", "")["path"] == "Readest/T (2).epub"
    assert old.read_bytes() == before
    assert (cfg.documents / "Readest" / "T (2).epub").read_bytes() == data
    bid2, data2 = epub_bytes(tmp_path, "U")
    serve(fake, bid2, data2)
    (cfg.documents / "Readest" / "U.epub").write_bytes(b"x")
    (cfg.documents / "Readest" / "U (2).epub").write_bytes(b"y")
    assert readest.download(cfg, bid2, "U", "")["path"] == "Readest/U (3).epub"


def test_download_already_on_kindle(cfg, fake):
    sign_in(cfg, fake)
    kid = indexed_book(cfg, "Shelf/A.epub", "A")
    assert readest.download(cfg, kid, "A", "") == {"ok": True, "path": "Shelf/A.epub", "already": True}
    assert fake.requests == []


def test_download_no_space(cfg, fake, tmp_path, monkeypatch):
    class Vfs:
        f_bavail, f_frsize = 100, 4096

    sign_in(cfg, fake)
    bid, data = epub_bytes(tmp_path)
    serve(fake, bid, data)
    monkeypatch.setattr(os, "statvfs", lambda p: Vfs)
    assert readest.download(cfg, bid, "T", "") == {"ok": False, "error": "Not enough space"}
    assert fake.calls("GET", "/obj/") == [] and part_files(cfg) == []


def test_download_no_space_for_this_size(cfg, fake, tmp_path, monkeypatch):
    class Vfs:
        f_bavail, f_frsize = (60 << 20) // 4096, 4096

    sign_in(cfg, fake)
    bid, data = epub_bytes(tmp_path)
    serve(fake, bid, data, length=20 << 20)
    monkeypatch.setattr(os, "statvfs", lambda p: Vfs)
    assert readest.download(cfg, bid, "T", "") == {"ok": False, "error": "Not enough space"}
    assert part_files(cfg) == [] and not (cfg.documents / "Readest").exists()


def test_download_not_in_library(cfg, fake):
    sign_in(cfg, fake)
    assert readest.download(cfg, "a" * 32, "T", "") == {"ok": False, "error": "Not in your Readest library"}


def test_download_401_signs_out(cfg, fake):
    sign_in(cfg, fake, key="revoked")
    assert readest.download(cfg, "a" * 32, "T", "") == {"ok": False, "error": "Sign in again", "signed_out": True}
    assert not cfg.readest_path.exists()


def test_download_not_signed_in(cfg, fake):
    res = readest.download(cfg, "a" * 32, "T", "")
    assert res["ok"] is False and res["signed_out"] is True and fake.requests == []


@pytest.mark.parametrize("bad", ["../x", "a/b", "", "a b", "x" * 65])
def test_download_rejects_a_bad_id(cfg, fake, bad):
    sign_in(cfg, fake)
    assert readest.download(cfg, bad, "T", "") == {"ok": False, "error": "Not in your Readest library"}
    assert fake.requests == []


def test_download_asleep(cfg, fake, monkeypatch):
    sign_in(cfg, fake)
    monkeypatch.setattr(power, "state", lambda: "screenSaver")
    assert readest.download(cfg, "a" * 32, "T", "") == {"ok": False, "error": "Kindle is asleep"}
    assert fake.requests == []


def age(path, seconds=3600):
    t = time.time() - seconds
    os.utime(path, (t, t))


def test_stale_part_cleaned(cfg, fake):
    sign_in(cfg, fake)
    cfg.downloads.mkdir()
    (cfg.downloads / "x.part").write_bytes(b"junk")
    age(cfg.downloads / "x.part")
    (cfg.downloads / "keep.txt").write_bytes(b"k")
    readest.download(cfg, "a" * 32, "T", "")
    assert part_files(cfg) == [] and (cfg.downloads / "keep.txt").exists()


def test_fresh_part_of_another_book_survives(cfg, fake, tmp_path):
    sign_in(cfg, fake)
    cfg.downloads.mkdir()
    (cfg.downloads / "other.part").write_bytes(b"in progress")
    bid, data = epub_bytes(tmp_path)
    serve(fake, bid, data)
    assert readest.download(cfg, bid, "T", "")["ok"] is True
    assert (cfg.downloads / "other.part").read_bytes() == b"in progress"


def test_fresh_part_of_the_same_book_is_already_downloading(cfg, fake, tmp_path):
    sign_in(cfg, fake)
    bid, data = epub_bytes(tmp_path)
    serve(fake, bid, data)
    cfg.downloads.mkdir()
    (cfg.downloads / f"{bid}.part").write_bytes(b"in progress")
    assert readest.download(cfg, bid, "T", "") == {"ok": False, "error": "Already downloading"}
    assert (cfg.downloads / f"{bid}.part").read_bytes() == b"in progress" and fake.calls("GET", "/obj/") == []


def test_concurrent_start_loses_at_exclusive_create(cfg, fake, tmp_path):
    sign_in(cfg, fake)
    bid, data = epub_bytes(tmp_path)
    serve(fake, bid, data)
    # The other call creates its part between our link request and our create.
    fake.on_link = lambda i: (cfg.downloads / f"{i}.part").write_bytes(b"theirs")
    cfg.downloads.mkdir()
    assert readest.download(cfg, bid, "T", "") == {"ok": False, "error": "Already downloading"}
    assert (cfg.downloads / f"{bid}.part").read_bytes() == b"theirs"


def test_stale_part_of_the_same_book_is_downloaded_again(cfg, fake, tmp_path):
    sign_in(cfg, fake)
    bid, data = epub_bytes(tmp_path)
    serve(fake, bid, data)
    cfg.downloads.mkdir()
    (cfg.downloads / f"{bid}.part").write_bytes(b"junk")
    age(cfg.downloads / f"{bid}.part")
    assert readest.download(cfg, bid, "T", "")["ok"] is True
    assert (cfg.documents / "Readest" / "T.epub").read_bytes() == data


def held_after_stream(cfg, monkeypatch):
    """Make the index busy from the moment the stream ends, as another KoKindle process would."""
    import contextlib
    from kokindle_index import db
    held = contextlib.ExitStack()
    real = readest._stream

    def stream(*a):
        f = real(*a)
        held.enter_context(db.lock(cfg))
        return f

    monkeypatch.setattr(readest, "_stream", stream)
    monkeypatch.setattr(readest, "PLACE_LOCK_S", 0.2)
    return held


def test_busy_index_keeps_the_part_and_the_next_call_reuses_it(cfg, fake, tmp_path, monkeypatch):
    sign_in(cfg, fake)
    bid, data = epub_bytes(tmp_path)
    serve(fake, bid, data)
    held = held_after_stream(cfg, monkeypatch)
    try:
        assert readest.download(cfg, bid, "T", "") == {"ok": False, "error": "Busy, try again"}
    finally:
        held.close()
    assert (cfg.downloads / f"{bid}.ready").read_bytes() == data and not (cfg.downloads / f"{bid}.part").exists()
    assert not (cfg.documents / "Readest").exists() or list((cfg.documents / "Readest").iterdir()) == []
    age(cfg.downloads / f"{bid}.ready", 3600)  # a few hours old: still kept
    n = len(fake.calls("GET", "/obj/"))
    monkeypatch.undo()
    monkeypatch.setattr(power, "state", lambda: "active")
    assert readest.download(cfg, bid, "T", "") == {"ok": True, "path": "Readest/T.epub"}
    assert len(fake.calls("GET", "/obj/")) == n and part_files(cfg) == []


def test_unlocked_part_is_abandoned_once_past_the_creation_guard(cfg, fake, tmp_path):
    sign_in(cfg, fake)
    bid, data = epub_bytes(tmp_path)
    serve(fake, bid, data)
    cfg.downloads.mkdir()
    (cfg.downloads / f"{bid}.part").write_bytes(b"not the book")
    age(cfg.downloads / f"{bid}.part", 1)  # a call may be a moment from locking the file it just created
    assert readest.download(cfg, bid, "T", "") == {"ok": False, "error": "Already downloading"}
    age(cfg.downloads / f"{bid}.part")
    assert readest.download(cfg, bid, "T", "")["ok"] is True


def test_refresh_failure_still_reports_the_book(cfg, fake, tmp_path, monkeypatch):
    from kokindle_index import refresh
    sign_in(cfg, fake)
    bid, data = epub_bytes(tmp_path)
    serve(fake, bid, data)

    def boom(*a):
        raise OSError("disk")

    monkeypatch.setattr(refresh, "refresh", boom)
    assert readest.download(cfg, bid, "T", "") == {"ok": True, "path": "Readest/T.epub"}


@pytest.mark.parametrize("title", ["a/b", "../x", "\x00t", "🙂 Book", "é" * 200, "x" * 300, "a\\b", "...", "  ", "a  \t b",
                                   "a..b", "\ud800x", ".hidden", "  lead"])
def test_safe_name_hostile_titles(title):
    n = readest.safe_name(title, None, "0afcefd6aaaaaaaaaaaaaaaaaaaaaaaa")
    assert len(n.encode("utf-8")) <= 100 and n.endswith(".epub")
    assert "/" not in n and "\\" not in n and not n.startswith(".") and not n.startswith(" ")
    assert ".." not in n and not any(unicodedata.category(c) == "Cc" for c in n)
    n.encode("utf-8")


def test_safe_name_values():
    assert readest.safe_name("a/b", None) == "a b.epub"
    assert readest.safe_name("../x", "Ann") == "x.epub"
    assert readest.safe_name("a  \t b", None) == "a b.epub"
    assert readest.safe_name("Dune", "Frank Herbert") == "Dune.epub"
    assert readest.safe_name("é" * 200, None) == "é" * 47 + ".epub"


def test_safe_name_empty_title_uses_the_id():
    assert readest.safe_name("", None, "0afcefd6aaaaaaaaaaaaaaaaaaaaaaaa") == "0afcefd6.epub"
    assert readest.safe_name("../", None, "0afcefd6aaaaaaaaaaaaaaaaaaaaaaaa") == "0afcefd6.epub"
    assert readest.safe_name("", None) == "book.epub"


# ---- placement, empty bodies, redirects, https, names, slow_down -----------------------------------------------

def test_placement_never_replaces_a_file_created_in_the_race(cfg, fake, tmp_path, monkeypatch):
    sign_in(cfg, fake)
    bid, data = epub_bytes(tmp_path)
    serve(fake, bid, data)
    real = os.link

    def racing(src, dst, **kw):
        if str(dst).endswith("T.epub") and not (cfg.documents / "Readest" / "T.epub").exists():
            (cfg.documents / "Readest" / "T.epub").write_bytes(b"theirs")  # appears after any exists() check
        return real(src, dst, **kw)

    monkeypatch.setattr(os, "link", racing)
    assert readest.download(cfg, bid, "T", "")["path"] == "Readest/T (2).epub"
    assert (cfg.documents / "Readest" / "T.epub").read_bytes() == b"theirs"
    assert part_files(cfg) == []


def test_placement_without_hard_links(cfg, fake, tmp_path, monkeypatch):
    import errno
    sign_in(cfg, fake)
    (cfg.documents / "Readest").mkdir()
    (cfg.documents / "Readest" / "T.epub").write_bytes(b"theirs")
    bid, data = epub_bytes(tmp_path)
    serve(fake, bid, data)

    def nolink(*a, **kw):
        raise OSError(errno.EPERM, "no links here")

    monkeypatch.setattr(os, "link", nolink)
    assert readest.download(cfg, bid, "T", "")["path"] == "Readest/T (2).epub"
    assert (cfg.documents / "Readest" / "T.epub").read_bytes() == b"theirs"
    assert (cfg.documents / "Readest" / "T (2).epub").read_bytes() == data
    assert part_files(cfg) == []


def test_placed_book_is_world_readable(cfg, fake, tmp_path):
    sign_in(cfg, fake)
    bid, data = epub_bytes(tmp_path)
    serve(fake, bid, data)
    readest.download(cfg, bid, "T", "")
    assert mode(cfg.documents / "Readest" / "T.epub") == 0o644


def test_download_empty_body_fails(cfg, fake):
    sign_in(cfg, fake)
    bid = "e" * 32
    serve(fake, bid, b"")
    assert readest.download(cfg, bid, "T", "") == {"ok": False, "error": "Download failed"}
    assert part_files(cfg) == []


def test_download_redirect_fails_and_the_key_is_not_forwarded(cfg, fake, tmp_path):
    sign_in(cfg, fake)
    bid, data = epub_bytes(tmp_path)
    serve(fake, bid, data)
    fake.redirects[f"/obj/{bid}"] = f"{fake.url}/obj/elsewhere"
    assert readest.download(cfg, bid, "T", "") == {"ok": False, "error": "Download failed"}
    assert [r["path"] for r in fake.calls("GET", "/obj/")] == [f"/obj/{bid}?sig=abc"]
    assert all(KEY not in json.dumps(r) for r in fake.calls("GET", "/obj/"))
    assert part_files(cfg) == []


def test_download_body_longer_than_declared_never_reaches_the_file(cfg, fake, tmp_path):
    sign_in(cfg, fake)
    bid, data = epub_bytes(tmp_path)
    serve(fake, bid, data + b"EXTRA" * 100, length=len(data))
    res = readest.download(cfg, bid, "T", "")
    assert res["ok"] is True
    assert (cfg.documents / "Readest" / "T.epub").read_bytes() == data


def test_download_url_needs_https_off_loopback(cfg, fake, tmp_path, monkeypatch):
    sign_in(cfg, fake)
    bid, data = epub_bytes(tmp_path)
    fake.links[bid] = (200, {"downloadUrl": f"http://readest-objects.example/obj/{bid}?sig=abc"})
    sent, real = [], readest._connect

    def connect(u, *a, **k):
        if u.hostname != "127.0.0.1":
            sent.append(u.hostname)
        return real(u, *a, **k)
    monkeypatch.setattr(readest, "_connect", connect)
    assert readest.download(cfg, bid, "T", "") == {"ok": False, "error": "Download failed"}
    assert sent == [] and part_files(cfg) == []


def test_download_syncs_the_file_before_the_ready_rename(cfg, fake, tmp_path, monkeypatch):
    sign_in(cfg, fake)
    bid, data = epub_bytes(tmp_path)
    serve(fake, bid, data)
    seen = []
    real = os.fsync

    def fsync(fd):
        seen.append(sorted(p.name for p in cfg.documents.rglob("*") if p.is_file()))
        return real(fd)
    monkeypatch.setattr(os, "fsync", fsync)
    assert readest.download(cfg, bid, "T", "")["ok"] is True
    assert seen and all(any(n.endswith(".part") for n in names) and not any(n.endswith(".ready") for n in names)
                        for names in seen)


def refuse(log):
    def connect(u, *a, **k):
        log.append(u.hostname)
        raise OSError("no network in tests")
    return connect


def test_key_requests_need_https_off_loopback(cfg, fake, monkeypatch):
    sent = []
    monkeypatch.setattr(readest, "_connect", refuse(sent))
    for url in ("http://readest.example", "http://192.168.15.201:8080", "ftp://readest.example"):
        s = {"base_url": url, "key": KEY}
        with pytest.raises(readest._Unreachable):
            readest._request(s, "GET", "/api/crosspoint/books")
        with pytest.raises(readest._Unreachable):
            readest._request({"base_url": url}, "POST", "/api/auth/device/code", {})
    assert sent == []
    cfg.readest_path.write_text(json.dumps({"base_url": "http://readest.example", "key": KEY, "key_id": "k"}))
    assert readest.books(cfg, 1, "") == {"ok": False, "error": "Readest unreachable"}
    monkeypatch.setenv("KOKINDLE_READEST_URL", "http://readest.example")
    assert readest.signin_start(cfg) == {"ok": False, "error": "Readest unreachable"}
    assert sent == []


def test_insecure_env_allows_http_off_loopback(monkeypatch):
    monkeypatch.setenv("KOKINDLE_READEST_INSECURE", "1")
    seen = []
    monkeypatch.setattr(readest, "_connect", refuse(seen))
    with pytest.raises(readest._Unreachable):
        readest._request({"base_url": "http://192.168.15.201:8080", "key": KEY}, "GET", "/x")
    assert seen == ["192.168.15.201"]


def test_https_and_loopback_are_secure():
    ok = ("https://web.readest.com", "http://127.0.0.1:1", "http://localhost:2", "http://[::1]:3")
    assert all(readest._secure(urlsplit(u)) for u in ok)
    assert not readest._secure(urlsplit("http://web.readest.com"))


@pytest.mark.parametrize("title", ['a:b', 'a*?"<>|b', "\u202eevil\u200d", "trail. .", "x.. ", "a\u2060b"])
def test_safe_name_fat_and_format_characters(title):
    n = readest.safe_name(title, None, "0afcefd6aaaa")
    stem = n[:-len(".epub")]
    assert not set(':*?"<>|/\\') & set(stem)
    assert not any(unicodedata.category(c) == "Cf" for c in n)
    assert stem == stem.rstrip(". ") and stem


def test_safe_name_cleaned_values():
    assert readest.safe_name("Dune: Messiah", None) == "Dune Messiah.epub"
    assert readest.safe_name("Mr. ", None) == "Mr.epub"
    assert readest.safe_name("a\u200bb", None) == "ab.epub"


def test_signin_poll_slow_down_widens_the_interval(cfg, fake):
    start_signin(cfg, fake)
    fake.token = (400, {"error": "slow_down"})
    assert readest.signin_poll(cfg) == {"state": "pending", "interval": 10}
    assert json.loads(cfg.readest_signin_path.read_text())["interval"] == 10
    assert readest.signin_poll(cfg) == {"state": "pending", "interval": 15}
    assert mode(cfg.readest_signin_path) == 0o600


# ---- a part file is locked while it is written ----------------------------------------------------------------

def big_epub(tmp_path, title="Big"):
    import random
    from conftest import make_epub
    from kokindle_index.kosync_id import partial_md5
    cover = random.Random(1).randbytes(12000)
    p = make_epub(tmp_path / "src" / f"{title}.epub", title=title, creators=["Ann"], cover_bytes=cover)
    return partial_md5(p), p.read_bytes()


def live_stream(cfg, bid, data, n=5300):
    """What a running download looks like to another process: the first n bytes written, the file locked."""
    import fcntl
    cfg.downloads.mkdir(exist_ok=True)
    f = open(cfg.downloads / f"{bid}.part", "wb")
    f.write(data[:n])
    f.flush()
    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return f


def test_half_written_part_of_a_live_stream_is_not_placed(cfg, fake, tmp_path):
    from kokindle_index.kosync_id import partial_md5
    sign_in(cfg, fake)
    bid, data = big_epub(tmp_path)
    serve(fake, bid, data)
    f = live_stream(cfg, bid, data)
    try:
        # The trap: the half file already has the book's partial MD5.
        assert partial_md5(cfg.downloads / f"{bid}.part") == bid
        age(cfg.downloads / f"{bid}.part")  # and the mtime heuristic would call it abandoned
        assert readest.download(cfg, bid, "Big", "") == {"ok": False, "error": "Already downloading"}
    finally:
        f.close()
    assert (cfg.downloads / f"{bid}.part").read_bytes() == data[:5300]
    assert not (cfg.documents / "Readest").exists() or list((cfg.documents / "Readest").iterdir()) == []
    assert fake.calls("GET", "/obj/") == []


def test_cleanup_skips_a_locked_part_however_old(cfg, fake):
    sign_in(cfg, fake)
    cfg.downloads.mkdir()
    import fcntl
    f = open(cfg.downloads / "busy.part", "wb")
    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    age(cfg.downloads / "busy.part")
    try:
        readest.download(cfg, "a" * 32, "T", "")
        assert (cfg.downloads / "busy.part").exists()
    finally:
        f.close()


def test_a_second_call_during_placement_is_already_downloading(cfg, fake, tmp_path, monkeypatch):
    sign_in(cfg, fake)
    bid, data = epub_bytes(tmp_path)
    serve(fake, bid, data)
    real, seen = readest._place, []

    def place(*a):
        seen.append(readest.download(cfg, bid, "T", ""))
        return real(*a)

    monkeypatch.setattr(readest, "_place", place)
    assert readest.download(cfg, bid, "T", "") == {"ok": True, "path": "Readest/T.epub"}
    assert seen == [{"ok": False, "error": "Already downloading"}]


def test_part_that_vanishes_before_placement_does_not_crash(cfg, fake, tmp_path, monkeypatch):
    sign_in(cfg, fake)
    bid, data = epub_bytes(tmp_path)
    serve(fake, bid, data)
    real = readest._stream

    def stream(cfg_, url, part):
        f = real(cfg_, url, part)
        part.with_suffix(".ready").unlink()
        return f

    monkeypatch.setattr(readest, "_stream", stream)
    assert readest.download(cfg, bid, "T", "") == {"ok": False, "error": "Download failed"}
    assert not (cfg.documents / "Readest").exists() or list((cfg.documents / "Readest").iterdir()) == []


# ---- completeness is a rename, not a hash ---------------------------------------------------------------------

def test_dead_writers_truncated_part_is_never_placed(cfg, fake, tmp_path):
    from kokindle_index.kosync_id import partial_md5
    sign_in(cfg, fake)
    bid, data = big_epub(tmp_path)
    serve(fake, bid, data)
    cfg.downloads.mkdir()
    dead = cfg.downloads / f"{bid}.part"
    dead.write_bytes(data[:5300])  # unlocked: its writer was killed
    assert partial_md5(dead) == bid
    age(dead, 60)
    assert readest.download(cfg, bid, "Big", "") == {"ok": True, "path": "Readest/Big.epub"}
    assert (cfg.documents / "Readest" / "Big.epub").read_bytes() == data
    assert len(fake.calls("GET", "/obj/")) == 1 and part_files(cfg) == []


def test_ready_file_is_reused_without_http_and_without_a_hash(cfg, fake, tmp_path):
    sign_in(cfg, fake)
    _, data = epub_bytes(tmp_path)
    bid = "c" * 32  # the hash check is soft: a complete file is placed even when it is not the id's hash
    cfg.downloads.mkdir()
    (cfg.downloads / f"{bid}.ready").write_bytes(data)
    assert readest.download(cfg, bid, "T", "") == {"ok": True, "path": "Readest/T.epub"}
    assert fake.requests == [] and part_files(cfg) == []


def test_locked_ready_file_is_already_downloading(cfg, fake, tmp_path):
    import fcntl
    sign_in(cfg, fake)
    bid, data = epub_bytes(tmp_path)
    cfg.downloads.mkdir()
    f = open(cfg.downloads / f"{bid}.ready", "wb")
    f.write(data)
    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        assert readest.download(cfg, bid, "T", "") == {"ok": False, "error": "Already downloading"}
    finally:
        f.close()
    assert fake.requests == [] and not (cfg.documents / "Readest").exists()


def test_cleanup_removes_old_ready_files_only(cfg, fake):
    sign_in(cfg, fake)
    cfg.downloads.mkdir()
    (cfg.downloads / "old.ready").write_bytes(b"x")
    age(cfg.downloads / "old.ready", 25 * 3600)
    (cfg.downloads / "new.ready").write_bytes(b"y")
    age(cfg.downloads / "new.ready", 23 * 3600)
    readest.download(cfg, "a" * 32, "T", "")
    assert not (cfg.downloads / "old.ready").exists() and (cfg.downloads / "new.ready").exists()


def test_unexpected_lock_error_fails_the_download_and_leaves_nothing(cfg, fake, tmp_path, monkeypatch):
    import errno
    import fcntl
    sign_in(cfg, fake)
    bid, data = epub_bytes(tmp_path)
    serve(fake, bid, data)

    real = fcntl.flock

    def flock(fd, op):
        if stat.S_IMODE(os.fstat(fd).st_mode) == 0o600:  # the part file, not the index lock
            raise OSError(errno.EIO, "io")
        return real(fd, op)

    monkeypatch.setattr(fcntl, "flock", flock)
    assert readest.download(cfg, bid, "T", "") == {"ok": False, "error": "Download failed"}
    assert part_files(cfg) == [] and not (cfg.documents / "Readest").exists()


# ---- the Kindle's FUSE storage: no rename or link across top folders --------------------------------------------

def fuse_rules(monkeypatch, cfg):
    """/mnt/us is FUSE: link, rename and replace between /mnt/us/kokindle and /mnt/us/documents fail with EPERM,
    while anything within one top folder works."""
    import errno
    from pathlib import Path
    root = cfg.documents.parent.resolve()

    def top(p):
        return Path(os.path.abspath(p)).resolve().relative_to(root).parts[0]

    def guard(real):
        def wrapped(src, dst, *a, **kw):
            if top(src) != top(dst):
                raise OSError(errno.EPERM, "Operation not permitted")
            return real(src, dst, *a, **kw)
        return wrapped

    for name in ("link", "rename", "replace"):
        monkeypatch.setattr(os, name, guard(getattr(os, name)))


def test_download_lands_where_the_fuse_rules_allow(cfg, fake, tmp_path, monkeypatch):
    sign_in(cfg, fake)
    bid, data = epub_bytes(tmp_path)
    serve(fake, bid, data)
    fuse_rules(monkeypatch, cfg)
    assert readest.download(cfg, bid, "T", "") == {"ok": True, "path": "Readest/T.epub"}
    assert (cfg.documents / "Readest" / "T.epub").read_bytes() == data
    assert list(cfg.downloads.iterdir()) == []
    assert not (cfg.state / "tmp").exists()


def test_fuse_rules_would_refuse_the_old_work_area(cfg, monkeypatch):
    import errno
    fuse_rules(monkeypatch, cfg)
    (cfg.state / "tmp").mkdir()
    (cfg.state / "tmp" / "x").write_bytes(b"x")
    with pytest.raises(OSError) as e:
        os.rename(cfg.state / "tmp" / "x", cfg.documents / "x")
    assert e.value.errno == errno.EPERM


def test_download_hides_raw_os_errors(cfg, fake, tmp_path, monkeypatch, capsys):
    import errno
    sign_in(cfg, fake)
    bid, data = epub_bytes(tmp_path)
    serve(fake, bid, data)

    def eperm(*a, **kw):
        raise OSError(errno.EPERM, "Operation not permitted")

    for name in ("link", "replace"):
        monkeypatch.setattr(os, name, eperm)
    res = readest.download(cfg, bid, "T", "")
    assert res == {"ok": False, "error": "Download failed"}
    err = capsys.readouterr().err
    assert "Operation not permitted" in err and KEY not in err
    assert list((cfg.documents / "Readest").iterdir()) == []


def test_download_hides_any_unexpected_os_error(cfg, fake, tmp_path, monkeypatch, capsys):
    import errno
    sign_in(cfg, fake)
    bid, data = epub_bytes(tmp_path)
    serve(fake, bid, data)

    def boom(*a, **kw):
        raise OSError(errno.EIO, "Input/output error", "/mnt/us/secret/path")

    monkeypatch.setattr(readest, "_put", boom)
    assert readest.download(cfg, bid, "T", "") == {"ok": False, "error": "Download failed"}
    assert "Input/output error" in capsys.readouterr().err


def test_old_state_tmp_files_are_removed_unless_locked(cfg, fake):
    import fcntl
    sign_in(cfg, fake)
    old = cfg.state / "tmp"
    old.mkdir()
    (old / "a.part").write_bytes(b"1")
    (old / "b.ready").write_bytes(b"2")
    f = open(old / "c.part", "wb")
    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        readest.download(cfg, "a" * 32, "T", "")
        assert sorted(p.name for p in old.iterdir()) == ["c.part"]
    finally:
        f.close()
    readest.download(cfg, "a" * 32, "T", "")
    assert not old.exists()


def test_work_area_is_hidden_from_the_scan(cfg, fake, tmp_path):
    from kokindle_index import db
    from kokindle_index.scan import scan
    sign_in(cfg, fake)
    bid, data = epub_bytes(tmp_path)
    serve(fake, bid, data)
    readest.download(cfg, bid, "T", "")
    (cfg.downloads / "x.ready").write_bytes(data)  # as if a download were in progress
    conn = db.open_db(cfg)
    try:
        scan(cfg, conn)
        assert [r[0] for r in conn.execute("select path from books")] == ["Readest/T.epub"]
    finally:
        conn.close()


# ---- uploads --------------------------------------------------------------------------------------------------

def allow_uploads(cfg, fake, expires_in=3600):
    sign_in(cfg, fake)
    saved = json.loads(cfg.readest_path.read_text())
    saved["session"] = {"access_token": SESS_ACCESS, "refresh_token": SESS_REFRESH,
                        "expires_at": int(time.time()) + expires_in}
    cfg.readest_path.write_text(json.dumps({**saved, "version": 2}))
    os.chmod(cfg.readest_path, 0o600)


def upload_book(cfg, rel="Ann/T.epub", title="T", creators=("A",)):
    """(kosync id, bytes) of a scanned EPUB."""
    from conftest import make_epub
    from kokindle_index import db
    from kokindle_index.scan import scan
    make_epub(cfg.documents / rel, title=title, creators=list(creators))
    conn = db.open_db(cfg)
    try:
        scan(cfg, conn)
        h = conn.execute("select kosync_id from books where path = ?", (rel,)).fetchone()[0]
    finally:
        conn.close()
    return h, (cfg.documents / rel).read_bytes()


def session_of(cfg):
    return json.loads(cfg.readest_path.read_text()).get("session")


def test_uploads_signin_stores_session_not_printed(cfg, fake, capsys):
    sign_in(cfg, fake)
    fake.code = (200, {"device_code": "dc2", "user_code": "WXYZ-BCDF", "verification_uri": fake.url + "/link",
                       "verification_uri_complete": fake.url + "/link?code=WXYZ-BCDF", "expires_in": 600,
                       "interval": 5})
    code, res, out = run(capsys, "readest-uploads-start")
    assert code == 0 and res == {"ok": True, "user_code": "WXYZ-BCDF", "verification_uri": fake.url + "/link",
                                 "verification_uri_complete": fake.url + "/link?code=WXYZ-BCDF",
                                 "expires_in": 600, "interval": 5}
    assert mode(cfg.readest_uploads_signin_path) == 0o600 and not cfg.readest_signin_path.exists()
    approved, fake.session_token = fake.session_token, (400, {"error": "authorization_pending"})
    assert run(capsys, "readest-uploads-poll")[1] == {"ok": True, "state": "pending"}
    fake.session_token = approved
    code, res, out = run(capsys, "readest-uploads-poll")
    assert code == 0 and res == {"ok": True, "state": "done"}
    for secret in (SESS_ACCESS, SESS_REFRESH, KEY, "dc2"):
        assert secret not in out
    assert fake.calls("POST", "/api/auth/device/token")[-1]["body"] == {"device_code": "dc2", "grant": "session"}
    saved = json.loads(cfg.readest_path.read_text())
    assert saved["version"] == 2 and saved["key"] == KEY and saved["key_id"] == "kid1"
    assert saved["session"] == {"access_token": SESS_ACCESS, "refresh_token": SESS_REFRESH,
                                "expires_at": fake.session_token[1]["expires_at"]}
    assert mode(cfg.readest_path) == 0o600 and not cfg.readest_uploads_signin_path.exists()
    _, res, out = run(capsys, "readest-status")
    assert res["uploads"] is True and SESS_ACCESS not in out and SESS_REFRESH not in out


def test_uploads_signin_needs_the_device_key(cfg, fake):
    assert readest.uploads_start(cfg)["ok"] is False and fake.requests == []
    assert readest.uploads_poll(cfg) == {"state": "none"}


def test_uploads_poll_incomplete_session_is_an_error(cfg, fake):
    sign_in(cfg, fake)
    start_signin(cfg, fake)
    readest.uploads_start(cfg)
    fake.session_token = (200, {"access_token": SESS_ACCESS})
    assert readest.uploads_poll(cfg)["state"] == "error" and session_of(cfg) is None


def test_upload_new_book_puts_bytes_and_syncs_record(cfg, fake, capsys):
    allow_uploads(cfg, fake)
    h, data = upload_book(cfg)
    before = int(time.time() * 1000)
    code, res, out = run(capsys, "readest-upload", "Ann/T.epub")
    assert code == 0 and res == {"ok": True, "uploaded": True} and SESS_ACCESS not in out
    assert [(r["method"], urlsplit(r["path"]).path) for r in fake.requests] == [
        ("GET", "/api/storage/list"), ("POST", "/api/storage/upload"), ("PUT", f"/obj-upload/Readest/Books/{h}/{h}.epub"),
        ("POST", "/api/sync")]
    lst, up, put, sync = fake.requests
    assert lst["path"] == f"/api/storage/list?bookHash={h}"
    assert up["body"] == {"fileName": f"Readest/Books/{h}/{h}.epub", "fileSize": len(data), "bookHash": h}
    assert put["raw"] == data and int(put["headers"]["content-length"]) == len(data)
    assert "authorization" not in put["headers"] and "apikey" not in put["headers"]
    for r in (lst, up, sync):
        assert r["headers"]["authorization"] == f"Bearer {SESS_ACCESS}"
    assert not any(KEY in r["headers"].get("authorization", "") for r in fake.requests)
    (rec,) = sync["body"]["books"]
    meta = hashlib.md5(unicodedata.normalize("NFC", "T|A|").encode()).hexdigest()
    assert sync["body"]["notes"] == [] and sync["body"]["configs"] == []
    assert {k: rec[k] for k in ("hash", "bookHash", "metaHash", "format", "title", "sourceTitle", "author", "tags")} == {
        "hash": h, "bookHash": h, "metaHash": meta, "format": "EPUB", "title": "T", "sourceTitle": "T",
        "author": "A", "tags": []}
    for k in ("createdAt", "updatedAt", "uploadedAt"):
        assert isinstance(rec[k], int) and before <= rec[k] <= int(time.time() * 1000)


def test_upload_record_metahash_is_nfc_and_joins_authors(cfg, fake):
    allow_uploads(cfg, fake)
    title = "Cafe\u0301"
    upload_book(cfg, "x.epub", title, ("Ann", "Bo"))
    assert readest.upload(cfg, "x.epub") == {"ok": True, "uploaded": True}
    rec = fake.calls("POST", "/api/sync")[0]["body"]["books"][0]
    assert rec["metaHash"] == hashlib.md5("Caf\u00e9|Ann,Bo|".encode()).hexdigest()
    assert rec["author"] == "Ann, Bo"


def test_upload_already_listed_skips(cfg, fake):
    allow_uploads(cfg, fake)
    h, _ = upload_book(cfg)
    fake.listing = (200, {"files": [{"file_key": f"Readest/Books/{h}/cover.png"},
                                    {"file_key": f"Readest/Books/{h}/{h}.epub", "book_hash": h}]})
    assert readest.upload(cfg, "Ann/T.epub") == {"ok": True, "already": True}
    assert [r["method"] for r in fake.requests] == ["GET"]


def test_upload_cover_only_listing_is_not_the_book(cfg, fake):
    allow_uploads(cfg, fake)
    h, _ = upload_book(cfg)
    fake.listing = (200, {"files": [{"file_key": f"Readest/Books/{h}/cover.png"}]})
    assert readest.upload(cfg, "Ann/T.epub") == {"ok": True, "uploaded": True}


def test_upload_quota_full(cfg, fake):
    allow_uploads(cfg, fake)
    upload_book(cfg)
    fake.upload = (403, {"error": "Insufficient storage quota"})
    assert readest.upload(cfg, "Ann/T.epub") == {"ok": False, "error": "Readest storage is full"}
    assert fake.calls("PUT") == [] and fake.calls("POST", "/api/sync") == [] and session_of(cfg) is not None


def test_upload_other_403_is_a_plain_failure(cfg, fake):
    allow_uploads(cfg, fake)
    upload_book(cfg)
    fake.upload = (403, {"error": "Forbidden"})
    assert readest.upload(cfg, "Ann/T.epub") == {"ok": False, "error": "Upload failed"}
    assert session_of(cfg) is not None


def test_upload_put_failure_syncs_nothing(cfg, fake):
    allow_uploads(cfg, fake)
    upload_book(cfg)
    fake.put_status = 403
    assert readest.upload(cfg, "Ann/T.epub") == {"ok": False, "error": "Upload failed"}
    assert fake.calls("POST", "/api/sync") == []


def test_upload_refuses_an_insecure_signed_url(cfg, fake):
    allow_uploads(cfg, fake)
    upload_book(cfg)
    fake.upload = (200, {"uploadUrl": "http://example.invalid/obj", "fileKey": "k", "usage": 1, "quota": 2})
    assert readest.upload(cfg, "Ann/T.epub") == {"ok": False, "error": "Upload failed"}
    assert fake.calls("POST", "/api/sync") == []


def test_upload_sync_rejected(cfg, fake):
    allow_uploads(cfg, fake)
    upload_book(cfg)
    fake.sync = (500, {})
    assert readest.upload(cfg, "Ann/T.epub") == {"ok": False, "error": "Upload failed"}


def test_upload_unknown_book(cfg, fake):
    allow_uploads(cfg, fake)
    assert readest.upload(cfg, "nope.epub") == {"ok": False, "error": "Book not found"} and fake.requests == []


def test_refresh_when_near_expiry(cfg, fake):
    allow_uploads(cfg, fake, expires_in=30)
    fake.session_ok.add(NEW_ACCESS)
    assert readest._session_headers(cfg) == {"Authorization": f"Bearer {NEW_ACCESS}"}
    (req,) = fake.requests
    assert req["method"] == "POST" and req["path"] == "/auth/v1/token?grant_type=refresh_token"
    assert req["body"] == {"refresh_token": SESS_REFRESH}
    assert req["headers"]["apikey"] == readest.SUPABASE_ANON_KEY and req["headers"]["content-type"] == "application/json"
    assert "authorization" not in req["headers"]
    assert session_of(cfg) == {"access_token": NEW_ACCESS, "refresh_token": NEW_REFRESH,
                               "expires_at": fake.refresh[1]["expires_at"]}
    assert json.loads(cfg.readest_path.read_text())["key"] == KEY and mode(cfg.readest_path) == 0o600
    readest._session_headers(cfg)
    assert len(fake.requests) == 1  # fresh now: no second refresh


def test_upload_uses_the_refreshed_token(cfg, fake):
    allow_uploads(cfg, fake, expires_in=10)
    fake.session_ok = {NEW_ACCESS}
    upload_book(cfg)
    assert readest.upload(cfg, "Ann/T.epub") == {"ok": True, "uploaded": True}
    assert fake.calls("POST", "/api/storage/upload")[0]["headers"]["authorization"] == f"Bearer {NEW_ACCESS}"


def test_anon_key_is_the_public_jwt():
    parts = readest.SUPABASE_ANON_KEY.split(".")
    assert len(parts) == 3 and all(parts) and readest.SUPABASE_URL.startswith("https://")


def test_refresh_rejected_drops_session_only(cfg, fake):
    allow_uploads(cfg, fake, expires_in=10)
    upload_book(cfg)
    fake.refresh = (400, {"error": "invalid_grant"})
    assert readest.upload(cfg, "Ann/T.epub") == {"ok": False, "error": "Allow uploads again"}
    saved = json.loads(cfg.readest_path.read_text())
    assert "session" not in saved and saved["key"] == KEY and saved["key_id"] == "kid1"
    assert readest.status(cfg)["uploads"] is False
    with pytest.raises(readest.NoSession):
        readest._session_headers(cfg)


def test_refresh_server_error_keeps_the_session(cfg, fake):
    allow_uploads(cfg, fake, expires_in=10)
    upload_book(cfg)
    fake.refresh = (503, {})
    assert readest.upload(cfg, "Ann/T.epub") == {"ok": False, "error": "Readest unreachable"}
    assert session_of(cfg) is not None


def test_session_401_with_a_rejected_refresh_drops_session_only(cfg, fake):
    allow_uploads(cfg, fake)
    upload_book(cfg)
    fake.session_ok = set()
    fake.refresh = (400, {"error": "invalid_grant"})
    assert readest.upload(cfg, "Ann/T.epub") == {"ok": False, "error": "Allow uploads again"}
    assert session_of(cfg) is None and readest._settings(cfg)["key"] == KEY


def test_session_401_refreshes_once_and_retries(cfg, fake):
    allow_uploads(cfg, fake)
    upload_book(cfg)
    fake.session_ok = {NEW_ACCESS}
    assert readest.upload(cfg, "Ann/T.epub") == {"ok": True, "uploaded": True}
    assert len(fake.calls("POST", "/auth/v1/token")) == 1
    assert session_of(cfg)["access_token"] == NEW_ACCESS


def test_session_401_after_a_good_refresh_keeps_the_session(cfg, fake):
    allow_uploads(cfg, fake)
    upload_book(cfg)
    fake.session_ok = set()
    assert readest.upload(cfg, "Ann/T.epub") == {"ok": False, "error": "Upload failed"}
    assert len(fake.calls("POST", "/auth/v1/token")) == 1 and session_of(cfg)["access_token"] == NEW_ACCESS


def test_rejected_refresh_keeps_a_session_another_process_rotated(cfg, fake):
    allow_uploads(cfg, fake, expires_in=10)

    def rotate():
        saved = json.loads(cfg.readest_path.read_text())
        saved["session"] = {"access_token": "other-access", "refresh_token": "other-refresh",
                            "expires_at": int(time.time()) + 3600}
        cfg.readest_path.write_text(json.dumps(saved))

    fake.on_refresh = rotate
    fake.refresh = (400, {"error": "invalid_grant"})
    assert readest._session_headers(cfg) == {"Authorization": "Bearer other-access"}
    assert session_of(cfg)["refresh_token"] == "other-refresh"


def test_settings_writes_wait_for_the_lock(cfg, fake, monkeypatch):
    import fcntl
    sign_in(cfg, fake)
    monkeypatch.setattr(readest, "LOCK_WAIT_S", 0.3)
    fd = os.open(cfg.state / "readest.lock", os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        with pytest.raises(IndexerError):
            readest.set_option(cfg, "highlights", False)
    finally:
        os.close(fd)
    assert "send_highlights" not in json.loads(cfg.readest_path.read_text())
    readest.set_option(cfg, "highlights", False)
    assert readest.option_on(cfg, "highlights") is False


def test_resignin_keeps_switches_and_session(cfg, fake):
    allow_uploads(cfg, fake)
    readest.set_option(cfg, "sessions", False)
    start_signin(cfg, fake)
    fake.token = (200, {"access_token": "newkey", "token_type": "bearer", "id": "kid2", "username": "u@example"})
    assert readest.signin_poll(cfg)["state"] == "done"
    saved = json.loads(cfg.readest_path.read_text())
    assert saved["version"] == 2 and saved["key"] == "newkey" and saved["key_id"] == "kid2"
    assert saved["send_sessions"] is False and saved["session"]["access_token"] == SESS_ACCESS


def pending(cfg):
    p = cfg.state / "readest-uploads-pending.json"
    return json.loads(p.read_text()) if p.exists() else None


def test_interrupted_sync_is_posted_on_the_next_upload(cfg, fake):
    allow_uploads(cfg, fake)
    h, _ = upload_book(cfg)
    fake.sync = (500, {})
    assert readest.upload(cfg, "Ann/T.epub") == {"ok": False, "error": "Upload failed"}
    assert len(fake.calls("POST", "/api/sync")) == 2  # one inline retry
    j = pending(cfg)
    assert list(j) == [h] and j[h]["hash"] == h and mode(cfg.state / "readest-uploads-pending.json") == 0o600
    assert SESS_ACCESS not in json.dumps(j) and KEY not in json.dumps(j)
    stored = j[h]
    fake.sync = (200, {"books": []})
    fake.listing = (200, {"files": [{"file_key": f"Readest/Books/{h}/{h}.epub"}]})
    n = len(fake.calls("POST", "/api/storage/upload"))
    assert readest.upload(cfg, "Ann/T.epub") == {"ok": True, "uploaded": True}
    assert len(fake.calls("POST", "/api/storage/upload")) == n and len(fake.calls("PUT")) == 1  # no second upload
    assert fake.calls("POST", "/api/sync")[-1]["body"]["books"] == [stored]
    assert pending(cfg) in (None, {})


def test_sync_retries_once_inline(cfg, fake):
    allow_uploads(cfg, fake)
    upload_book(cfg)
    fake.sync_queue = [(500, {})]
    assert readest.upload(cfg, "Ann/T.epub") == {"ok": True, "uploaded": True}
    assert len(fake.calls("POST", "/api/sync")) == 2 and pending(cfg) in (None, {})


def test_remote_file_without_a_journal_entry_is_not_reposted(cfg, fake):
    allow_uploads(cfg, fake)
    h, _ = upload_book(cfg)
    (cfg.state / "readest-uploads-pending.json").write_text(json.dumps({"f" * 32: {"hash": "f" * 32}}))
    fake.listing = (200, {"files": [{"file_key": f"Readest/Books/{h}/{h}.epub"}]})
    assert readest.upload(cfg, "Ann/T.epub") == {"ok": True, "already": True}
    assert fake.calls("POST", "/api/sync") == [] and list(pending(cfg)) == ["f" * 32]


def test_session_lost_during_the_final_sync_keeps_the_journal(cfg, fake):
    allow_uploads(cfg, fake)
    h, _ = upload_book(cfg)
    fake.sync = (401, {})
    fake.refresh = (400, {"error": "invalid_grant"})
    assert readest.upload(cfg, "Ann/T.epub") == {"ok": False, "error": "Allow uploads again"}
    assert list(pending(cfg)) == [h] and session_of(cfg) is None


def test_journal_is_cleared_after_a_good_upload(cfg, fake):
    allow_uploads(cfg, fake)
    upload_book(cfg)
    assert readest.upload(cfg, "Ann/T.epub") == {"ok": True, "uploaded": True}
    assert pending(cfg) in (None, {})


def test_upload_without_session(cfg, fake):
    sign_in(cfg, fake)
    upload_book(cfg)
    assert readest.upload(cfg, "Ann/T.epub") == {"ok": False, "error": "Allow uploads first"}
    assert fake.requests == [] and readest.status(cfg)["uploads"] is False


def test_upload_when_signed_out(cfg, fake):
    upload_book(cfg)
    assert readest.upload(cfg, "Ann/T.epub")["ok"] is False and fake.requests == []


def test_upload_non_epub_refused(cfg, fake):
    allow_uploads(cfg, fake)
    assert readest.upload(cfg, "Ann/T.mobi") == {"ok": False, "error": "Only EPUB books can be uploaded"}
    assert fake.requests == []


def test_upload_asleep_no_http(cfg, fake, monkeypatch):
    allow_uploads(cfg, fake)
    upload_book(cfg)
    monkeypatch.setattr(power, "state", lambda: "screenSaver")
    assert readest.upload(cfg, "Ann/T.epub") == {"ok": False, "error": "Kindle is asleep"} and fake.requests == []
    assert readest.uploads_start(cfg)["error"] == "Kindle is asleep"


def test_upload_unreachable(cfg, fake):
    allow_uploads(cfg, fake)
    upload_book(cfg)
    fake.server.shutdown()
    fake.server.server_close()
    assert readest.upload(cfg, "Ann/T.epub") == {"ok": False, "error": "Readest unreachable"}
    assert session_of(cfg) is not None


def test_signout_drops_session(cfg, fake):
    allow_uploads(cfg, fake)
    start_signin(cfg, fake)
    readest.uploads_start(cfg)
    assert cfg.readest_uploads_signin_path.exists()
    assert readest.signout(cfg) == {"ok": True}
    assert not cfg.readest_path.exists() and not cfg.readest_uploads_signin_path.exists()
    assert readest.status(cfg) == {"configured": False}


def _unlink_waits_for_the_settings_lock(cfg, call):
    """`call` runs while another process holds readest.lock: it may not remove readest.json until the lock is free."""
    done = threading.Event()
    with readest._settings_lock(cfg):
        t = threading.Thread(target=lambda: (call(), done.set()))
        t.start()
        assert not done.wait(0.5)
        assert cfg.readest_path.exists()
    t.join(10)
    assert done.is_set() and not cfg.readest_path.exists()


def test_signout_removes_the_settings_under_their_lock(cfg, fake):
    sign_in(cfg, fake)
    _unlink_waits_for_the_settings_lock(cfg, lambda: readest.signout(cfg))


def test_a_revoked_key_removes_the_settings_under_their_lock(cfg, fake):
    sign_in(cfg, fake, key="stale")
    s = readest._settings(cfg)

    def call():
        with pytest.raises(readest.SignedOut):
            readest._authed(cfg, s, "GET", "/api/crosspoint/books")

    _unlink_waits_for_the_settings_lock(cfg, call)


def test_signout_forgets_the_key_even_when_the_settings_lock_stays_busy(cfg, fake, monkeypatch):
    sign_in(cfg, fake)
    monkeypatch.setattr(readest, "LOCK_WAIT_S", 0.2)
    with readest._settings_lock(cfg):
        assert readest.signout(cfg) == {"ok": True}
    assert not cfg.readest_path.exists()


def test_a_revoked_key_raises_signed_out_not_busy_when_the_settings_lock_stays_busy(cfg, fake, monkeypatch):
    sign_in(cfg, fake, key="stale")
    s = readest._settings(cfg)
    monkeypatch.setattr(readest, "LOCK_WAIT_S", 0.2)
    with readest._settings_lock(cfg):
        with pytest.raises(readest.SignedOut):
            readest._authed(cfg, s, "GET", "/api/crosspoint/books")
    assert not cfg.readest_path.exists()


def test_uploads_poll_after_a_sign_out_during_the_poll_is_an_error(cfg, fake, monkeypatch):
    sign_in(cfg, fake)
    start_signin(cfg, fake)
    readest.uploads_start(cfg)
    change = readest._change_settings

    def signed_out_meanwhile(cfg, **fields):
        cfg.readest_path.unlink()
        return change(cfg, **fields)

    monkeypatch.setattr(readest, "_change_settings", signed_out_meanwhile)
    assert readest.uploads_poll(cfg) == {"state": "error", "error": "Sign in to Readest first"}
    assert not cfg.readest_uploads_signin_path.exists()


def test_options_survive_a_session(cfg, fake):
    allow_uploads(cfg, fake)
    readest.set_option(cfg, "highlights", False)
    saved = json.loads(cfg.readest_path.read_text())
    assert saved["send_highlights"] is False and saved["session"]["access_token"] == SESS_ACCESS


def test_uploads_off_drops_only_the_session(cfg, fake, capsys):
    allow_uploads(cfg, fake)
    readest.set_option(cfg, "sessions", False)
    code, res, out = run(capsys, "readest-uploads-off")
    assert code == 0 and res == {"ok": True, "uploads": False}
    saved = json.loads(cfg.readest_path.read_text())
    assert "session" not in saved
    assert saved["key"] == KEY and saved["key_id"] == "kid1" and saved["username"] == "u@example"
    assert saved["send_sessions"] is False and saved["version"] == 2
    assert mode(cfg.readest_path) == 0o600
    assert run(capsys, "readest-status")[1]["uploads"] is False
    assert fake.requests == []


def test_uploads_off_when_already_off_is_a_no_op(cfg, fake):
    sign_in(cfg, fake)
    assert readest.uploads_off(cfg) == {"uploads": False}
    assert "session" not in json.loads(cfg.readest_path.read_text())


def test_uploads_off_when_signed_out(cfg, fake):
    assert readest.uploads_off(cfg) == {"ok": False, "error": "Not signed in", "signed_out": True}
    assert not cfg.readest_path.exists()


def test_uploads_off_keeps_the_journal(cfg, fake):
    allow_uploads(cfg, fake)
    readest._journal_set(cfg, "h" * 32, {"title": "T"})
    before = readest._journal(cfg)
    assert before
    readest.uploads_off(cfg)
    assert readest._journal(cfg) == before


def test_uploads_off_waits_for_the_settings_lock(cfg, fake):
    allow_uploads(cfg, fake)
    done = threading.Event()
    with readest._settings_lock(cfg):
        t = threading.Thread(target=lambda: (readest.uploads_off(cfg), done.set()))
        t.start()
        assert not done.wait(0.5)
        assert session_of(cfg) is not None
    t.join(10)
    assert done.is_set() and session_of(cfg) is None


def test_upload_listing_with_account_prefix_is_the_book(cfg, fake):
    # Real /api/storage/list keys carry the account id first (K10): "<uuid>/Readest/Books/<h>/<h>.epub".
    allow_uploads(cfg, fake)
    h, _ = upload_book(cfg)
    fake.listing = (200, {"files": [{"file_key": f"00000000-0000-4000-8000-000000000000/Readest/Books/{h}/{h}.epub",
                                     "book_hash": h}], "total": 1, "page": 1, "pageSize": 50, "totalPages": 1})
    assert readest.upload(cfg, "Ann/T.epub") == {"ok": True, "already": True}
    assert [r["method"] for r in fake.requests] == ["GET"]


def test_upload_listing_of_another_hash_is_not_the_book(cfg, fake):
    allow_uploads(cfg, fake)
    h, _ = upload_book(cfg)
    other = "0" * 32
    fake.listing = (200, {"files": [{"file_key": f"acct/Readest/Books/{other}/{other}.epub", "book_hash": other}]})
    assert readest.upload(cfg, "Ann/T.epub") != {"ok": True, "already": True}
