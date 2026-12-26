import hashlib
import json
import os
import stat
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from time import sleep

import pytest
from conftest import make_epub
from mobi_fixtures import build_native
from test_reader_state import LPR, azw3, krds

from kokindle_index import db, kosync, posmap, power
from kokindle_index.__main__ import main
from kokindle_index.refresh import refresh
from kokindle_index.scan import scan

KEY = hashlib.md5(b"hunter2-secret").hexdigest()
WRONG = hashlib.md5(b"wrong").hexdigest()
TEXT = 1000
MAP = [(0, 1, "p[1]"), (100, 1, "p[2]"), (500, 2, "section/p[3]"), (900, 3, "div")]
XP = {off: posmap.xpointer(n, p) for off, n, p in MAP}


class Fake:
    """A KOSync server on localhost that records every request."""

    def __init__(self):
        self.requests = []
        self.records = {}
        self.clock = 1_700_000_000
        self.put_status = 200
        self.delay = 0.0
        self.user = "ayo"
        self.key = KEY
        self.missing_404 = False  # GET of an unknown document answers 404, as Readest does
        self.prefix = ""  # a mount point, as Readest serves KOSync under /api/crosspoint
        self.docs = None  # body of GET /api/v1/documents; None answers 404 (a server without the list)
        self.devices = {}  # document -> body of GET /api/v1/progress/<document>
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _answer(self, status, body):
                raw = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                try:
                    self.wfile.write(raw)
                except OSError:  # the client timed out and left
                    pass

            def _handle(self):
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n) if n else b""
                fake.requests.append({"method": self.command, "path": self.path,
                                      "headers": {k.lower(): v for k, v in self.headers.items()},
                                      "body": json.loads(raw) if raw else None})
                if fake.delay:
                    sleep(fake.delay)
                if self.headers.get("x-auth-key") != fake.key or self.headers.get("x-auth-user") != fake.user:
                    return self._answer(401, {"code": 2001, "message": "Unauthorized"})
                if not self.path.startswith(fake.prefix):
                    return self._answer(404, {})
                self.path = self.path[len(fake.prefix):]
                if self.command == "GET" and self.path == "/users/auth":
                    return self._answer(200, {"authorized": "OK"})
                if self.command == "PUT" and self.path == "/syncs/progress":
                    if fake.put_status != 200:
                        return self._answer(fake.put_status, {})
                    fake.clock += 10
                    body = fake.requests[-1]["body"]
                    fake.records[body["document"]] = {**body, "timestamp": fake.clock}
                    return self._answer(200, {"document": body["document"], "timestamp": fake.clock})
                if self.command == "GET" and self.path == "/api/v1/documents":
                    return self._answer(404 if fake.docs is None else 200, fake.docs or {})
                if self.command == "GET" and self.path.startswith("/api/v1/progress/"):
                    return self._answer(200, fake.devices.get(self.path.rsplit("/", 1)[1], {}))
                if self.command == "GET" and self.path.startswith("/syncs/progress/"):
                    if fake.missing_404 and self.path.rsplit("/", 1)[1] not in fake.records:
                        return self._answer(404, {})
                    return self._answer(200, fake.records.get(self.path.rsplit("/", 1)[1], {}))
                return self._answer(404, {})

            do_GET = do_PUT = do_POST = do_DELETE = _handle

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=lambda: self.server.serve_forever(poll_interval=0.01), daemon=True).start()

    def calls(self, method=None):
        return [r for r in self.requests if method is None or r["method"] == method]


@pytest.fixture
def fake():
    f = Fake()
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


def login(cfg, capsys, fake):
    code, res, _ = run(capsys, "kosync-login", fake.url, "ayo", KEY)
    assert code == 0 and res["ok"] is True
    return json.loads(cfg.kosync_path.read_text())


class Book:
    def __init__(self, cfg, cid, did):
        self.cfg, self.cid, self.path, self.did = cfg, cid, "Wells/Red.epub", did
        self.out = cfg.state / "converted"

    def set_lpr(self, lpr):
        st = self.out / f"{self.cid}.sdr" / f"{self.cid}abc.azw3f"
        st.write_bytes(krds([("lpr", LPR(str(lpr)))]))
        t = (self.out / f"{self.cid}.azw3").stat().st_mtime + 100
        os.utime(st, (t, t))


@pytest.fixture
def book(cfg):
    p = cfg.documents / "Wells" / "Red.epub"
    make_epub(p, title="All Systems Red", creators=["Martha Wells"])
    conn = db.open_db(cfg)
    scan(cfg, conn)
    cid, did = conn.execute("select content_id, kosync_id from books").fetchone()
    conn.close()
    b = Book(cfg, cid, did)
    (b.out / f"{cid}.sdr").mkdir(parents=True)
    (b.out / f"{cid}.azw3").write_bytes(azw3(TEXT))
    (b.out / f"{cid}.kf8.version").write_text("8-kf8")
    posmap.write(b.out / f"{cid}.posmap", MAP)
    b.set_lpr(600)
    return b


def state_row(cfg):
    conn = db.open_db(cfg)
    try:
        r = conn.execute("select last_xpointer, last_pushed_at, pending from kosync_state").fetchone()
        return None if r is None else tuple(r)
    finally:
        conn.close()


# ---- login ----------------------------------------------------------------------------------------------------

def test_login_writes_private_settings(cfg, capsys, fake):
    code, res, out = run(capsys, "kosync-login", fake.url + "/", "ayo", KEY)
    assert code == 0 and res == {"ok": True, "enabled": True, "url": fake.url, "username": "ayo"}
    saved = json.loads(cfg.kosync_path.read_text())
    assert {k: saved[k] for k in ("url", "username", "key", "enabled")} == \
        {"url": fake.url, "username": "ayo", "key": KEY, "enabled": True}
    assert len(saved["device_id"]) >= 16
    assert stat.S_IMODE(cfg.kosync_path.stat().st_mode) == 0o600
    assert KEY not in out
    (req,) = fake.requests
    assert req["method"] == "GET" and req["path"] == "/users/auth"
    assert req["headers"]["accept"] == "application/vnd.koreader.v1+json"
    assert req["headers"]["x-auth-user"] == "ayo" and req["headers"]["x-auth-key"] == KEY


def test_login_keeps_the_device_id(cfg, capsys, fake):
    first = login(cfg, capsys, fake)
    again = login(cfg, capsys, fake)
    assert first["device_id"] == again["device_id"]


def test_login_wrong_key_writes_nothing(cfg, capsys, fake):
    code, res, out = run(capsys, "kosync-login", fake.url, "ayo", WRONG)
    assert code == 1 and res == {"ok": False, "error": "Wrong username or password"}
    assert not cfg.kosync_path.exists() and WRONG not in out


def test_login_wrong_key_keeps_the_previous_login(cfg, capsys, fake):
    before = login(cfg, capsys, fake)
    run(capsys, "kosync-login", fake.url, "ayo", WRONG)
    assert json.loads(cfg.kosync_path.read_text()) == before


def test_login_unreachable_server_is_readable_and_hides_the_key(cfg, capsys):
    code, res, out = run(capsys, "kosync-login", "http://127.0.0.1:1", "ayo", KEY)
    assert code == 1 and res["error"] == "Could not reach the server"
    assert KEY not in out and not cfg.kosync_path.exists()


@pytest.mark.parametrize("url", ["ftp://x", "sync.example.com", "http://", "http://h:notaport"])
def test_login_rejects_a_bad_url(cfg, capsys, url):
    code, res, _ = run(capsys, "kosync-login", url, "ayo", KEY)
    assert code == 1 and "http" in res["error"] and not cfg.kosync_path.exists()


@pytest.mark.parametrize("key", ["hunter2", KEY.upper(), KEY[:-1], KEY + "0", "g" * 32, "-" * 32])
def test_login_rejects_anything_but_a_lowercase_hex_key(cfg, capsys, fake, key):
    code, res, out = run(capsys, "kosync-login", "--", fake.url, "ayo", key)
    assert code == 1 and "32 lowercase hex" in res["error"] and not cfg.kosync_path.exists()
    assert not fake.requests


def test_login_accepts_a_username_starting_with_a_dash_after_double_dash(cfg, capsys, fake):
    fake_user = "-ayo"
    fake.user = fake_user
    code, res, _ = run(capsys, "kosync-login", "--", fake.url, fake_user, KEY)
    assert code == 0 and res["username"] == fake_user
    assert json.loads(cfg.kosync_path.read_text())["username"] == fake_user


# ---- push -----------------------------------------------------------------------------------------------------

def test_push_maps_lpr_through_the_posmap_and_sends_the_exact_request(cfg, capsys, fake, book):
    s = login(cfg, capsys, fake)
    code, res, _ = run(capsys, "kosync-push", book.path)
    assert code == 0 and res["pushed"] is True and res["xpointer"] == XP[500] and res["percentage"] == 0.6
    (_, put) = fake.requests
    assert put["method"] == "PUT" and put["path"] == "/syncs/progress"
    assert put["body"] == {"document": book.did, "progress": XP[500], "percentage": 0.6,
                           "device": "KoKindle", "device_id": s["device_id"]}
    h = put["headers"]
    assert h["accept"] == "application/vnd.koreader.v1+json" and h["content-type"] == "application/json"
    assert h["x-auth-user"] == "ayo" and h["x-auth-key"] == KEY
    assert state_row(cfg) == (XP[500], fake.clock, 0)


def test_push_is_never_a_delete(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    run(capsys, "kosync-push", book.path)
    run(capsys, "kosync-pull", book.path)
    assert {r["method"] for r in fake.requests} <= {"GET", "PUT"}


def test_identical_repeat_push_sends_nothing(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    run(capsys, "kosync-push", book.path)
    n = len(fake.requests)
    book.set_lpr(650)  # same paragraph
    _, res, _ = run(capsys, "kosync-push", book.path)
    assert res["skipped"] == "unchanged" and len(fake.requests) == n
    book.set_lpr(950)
    _, res, _ = run(capsys, "kosync-push", book.path)
    assert res["pushed"] is True and fake.requests[-1]["body"]["progress"] == XP[900]


def test_push_before_the_first_entry_uses_the_first_one(cfg, capsys, fake, book):
    posmap.write(book.out / f"{book.cid}.posmap", MAP[1:])
    login(cfg, capsys, fake)
    book.set_lpr(10)
    _, res, _ = run(capsys, "kosync-push", book.path)
    assert res["xpointer"] == XP[100]


def test_http_error_queues_the_push(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    fake.put_status = 500
    code, res, _ = run(capsys, "kosync-push", book.path)
    assert code == 0 and res == {"ok": True, "enabled": True, "queued": True}
    assert state_row(cfg) == (None, None, 1)


def test_timeout_queues_the_push(cfg, capsys, fake, book, monkeypatch):
    login(cfg, capsys, fake)
    monkeypatch.setattr(kosync, "READ_TIMEOUT", 0.2)
    fake.delay = 1.0
    _, res, _ = run(capsys, "kosync-push", book.path)
    assert res["queued"] is True and state_row(cfg)[2] == 1


def test_unreachable_server_queues_and_keeps_the_last_push(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    run(capsys, "kosync-push", book.path)
    sent_at = fake.clock
    book.set_lpr(950)
    fake.server.shutdown()
    fake.server.server_close()
    _, res, _ = run(capsys, "kosync-push", book.path)
    assert res["queued"] is True and state_row(cfg) == (XP[500], sent_at, 1)


def test_push_with_a_rejected_login_is_an_error_not_queued(cfg, capsys, fake, book):
    s = login(cfg, capsys, fake)
    cfg.kosync_path.write_text(json.dumps({**s, "key": "0" * 32}))
    code, res, out = run(capsys, "kosync-push", book.path)
    assert code == 1 and res["error"] == "Wrong username or password" and "0" * 32 not in out
    assert state_row(cfg) is None


@pytest.mark.parametrize("why, break_it, reason", [
    ("old stamp", lambda b: (b.out / f"{b.cid}.kf8.version").write_text("7-kf8"), "no-map"),
    ("failed build", lambda b: (b.out / f"{b.cid}.kf8.version").write_text("fail-8-kf8"), "no-map"),
    ("no posmap", lambda b: (b.out / f"{b.cid}.posmap").unlink(), "no-map"),
    ("corrupt posmap", lambda b: (b.out / f"{b.cid}.posmap").write_text("junk\n"), "no-map"),
    ("posmap of another conversion",
     lambda b: os.utime(b.out / f"{b.cid}.posmap", (1_000_000, 1_000_000)), "no-map"),
    ("no reader state",
     lambda b: [p.unlink() for p in (b.out / f"{b.cid}.sdr").iterdir()], "no-position"),
])
def test_push_skips_when_the_map_or_position_is_not_trustworthy(cfg, capsys, fake, book, why, break_it, reason):
    login(cfg, capsys, fake)
    break_it(book)
    _, res, _ = run(capsys, "kosync-push", book.path)
    assert res["skipped"] == reason and fake.calls("PUT") == []


def test_push_skips_when_served_as_mobi6(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    (book.out / f"{book.cid}.mobi").write_bytes(azw3(TEXT))
    st = book.out / f"{book.cid}.sdr" / f"{book.cid}.mbs"
    st.write_bytes(b"x")
    t = (book.out / f"{book.cid}.azw3").stat().st_mtime + 500
    os.utime(st, (t, t))
    _, res, _ = run(capsys, "kosync-push", book.path)
    assert res["skipped"] == "no-map" and fake.calls("PUT") == []


def test_push_skips_when_kf8_is_off(cfg, capsys, fake, book, monkeypatch):
    login(cfg, capsys, fake)
    monkeypatch.setenv("KOKINDLE_KF8", "0")
    _, res, _ = run(capsys, "kosync-push", book.path)
    assert res["skipped"] == "no-map" and fake.calls("PUT") == []


def test_push_ignores_books_that_are_not_epubs(cfg, capsys, fake):
    (cfg.documents / "a.pdf").write_bytes(b"%PDF")
    conn = db.open_db(cfg)
    scan(cfg, conn)
    conn.close()
    login(cfg, capsys, fake)
    _, res, _ = run(capsys, "kosync-push", "a.pdf")
    assert res["skipped"] == "not-epub" and not fake.requests[1:]
    _, res, _ = run(capsys, "kosync-pull", "a.pdf")
    assert res["skipped"] == "not-epub" and not fake.requests[1:]


def test_unknown_book_is_an_error(cfg, capsys, fake):
    login(cfg, capsys, fake)
    code, res, _ = run(capsys, "kosync-push", "nope.epub")
    assert code == 1 and res["error"] == "not found: nope.epub"


# ---- pull -----------------------------------------------------------------------------------------------------

def remote(fake, book, *, xp=None, pct=0.3, device="Readest", device_id="readest", ts=1_800_000_000):
    fake.records[book.did] = {"document": book.did, "progress": xp or XP[100], "percentage": pct,
                              "device": device, "device_id": device_id, "timestamp": ts}


def test_pull_of_an_unknown_book_has_no_remote(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    code, res, _ = run(capsys, "kosync-pull", book.path)
    assert code == 0 and res["remote"] is None
    assert res["local"] == {"offset": 600, "percentage": 0.6}
    (_, get) = fake.requests
    assert get["method"] == "GET" and get["path"] == f"/syncs/progress/{book.did}"
    assert get["headers"]["accept"] == "application/vnd.koreader.v1+json" and get["headers"]["x-auth-key"] == KEY


def test_pull_from_another_device_resolves_the_xpointer(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    book.set_lpr(150)
    remote(fake, book, xp=XP[500] + "/text().12")
    _, res, _ = run(capsys, "kosync-pull", book.path)
    assert res["remote"] == {"device": "Readest", "device_id": "readest", "percentage": 0.3,
                             "xpointer": XP[500] + "/text().12", "timestamp": 1_800_000_000, "same": False,
                             "offset": 500, "approx": False}


def test_pull_of_our_own_push_is_the_same(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    run(capsys, "kosync-push", book.path)
    _, res, _ = run(capsys, "kosync-pull", book.path)
    assert res["remote"]["same"] is True and res["remote"]["device"] == "KoKindle"


def test_pull_of_our_device_id_is_the_same_even_without_a_local_record(cfg, capsys, fake, book):
    s = login(cfg, capsys, fake)
    remote(fake, book, device="KoKindle", device_id=s["device_id"])
    _, res, _ = run(capsys, "kosync-pull", book.path)
    assert res["remote"]["same"] is True


def test_pull_of_a_position_not_newer_than_our_push_is_the_same(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    run(capsys, "kosync-push", book.path)
    remote(fake, book, ts=fake.clock)
    _, res, _ = run(capsys, "kosync-pull", book.path)
    assert res["remote"]["same"] is True
    remote(fake, book, ts=fake.clock + 1)
    _, res, _ = run(capsys, "kosync-pull", book.path)
    assert res["remote"]["same"] is False


def test_pull_with_an_unresolvable_xpointer_falls_back_to_the_percentage(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    remote(fake, book, xp="/body/DocFragment[25]", pct=0.25)
    _, res, _ = run(capsys, "kosync-pull", book.path)
    assert res["remote"]["offset"] == 250 and res["remote"]["approx"] is True


@pytest.mark.parametrize("break_it", [
    lambda b: (b.out / f"{b.cid}.kf8.version").write_text("7-kf8"),
    lambda b: (b.out / f"{b.cid}.posmap").unlink(),
])
def test_pull_without_a_matching_map_uses_the_percentage(cfg, capsys, fake, book, break_it):
    login(cfg, capsys, fake)
    break_it(book)
    remote(fake, book, xp=XP[500], pct=0.5)
    _, res, _ = run(capsys, "kosync-pull", book.path)
    assert res["remote"]["offset"] == 500 and res["remote"]["approx"] is True
    assert res["local"]["offset"] == 600  # the reader's state is still valid KF8


def test_pull_with_nothing_converted_has_no_offset(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    for p in book.out.iterdir():
        if p.is_file():
            p.unlink()
    remote(fake, book)
    _, res, _ = run(capsys, "kosync-pull", book.path)
    assert res["remote"]["offset"] is None and res["remote"]["approx"] is False
    assert res["local"] == {"offset": None, "percentage": None}


def test_pull_reports_a_queued_push(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    fake.put_status = 500
    run(capsys, "kosync-push", book.path)
    _, res, _ = run(capsys, "kosync-pull", book.path)
    assert res["pending"] is True


def test_pull_errors_are_readable(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    fake.server.shutdown()
    fake.server.server_close()
    code, res, out = run(capsys, "kosync-pull", book.path)
    assert code == 1 and res["error"] == "Could not reach the sync server" and KEY not in out


# ---- asleep, disabled -----------------------------------------------------------------------------------------

def test_asleep_makes_no_http_call(cfg, capsys, fake, book, monkeypatch):
    login(cfg, capsys, fake)
    n = len(fake.requests)
    monkeypatch.setattr(power, "state", lambda: "screenSaver")
    for cmd in ("kosync-push", "kosync-pull"):
        code, res, _ = run(capsys, cmd, book.path)
        assert code == 0 and res == {"ok": True, "mode": "asleep"}
    assert len(fake.requests) == n and state_row(cfg) is None


@pytest.mark.parametrize("how", ["no file", "disabled", "unreadable"])
def test_sync_off_answers_enabled_false(cfg, capsys, fake, book, how):
    if how == "disabled":
        login(cfg, capsys, fake)
        run(capsys, "kosync-enable", "off")
    elif how == "unreadable":
        cfg.kosync_path.write_text("{not json")
    n = len(fake.requests)
    for argv in (("kosync-push", book.path), ("kosync-pull", book.path)):
        code, res, _ = run(capsys, *argv)
        assert code == 0 and res == {"ok": True, "enabled": False}
    _, res, _ = run(capsys, "kosync-status")
    assert res["enabled"] is False
    if how != "disabled":
        _, res, _ = run(capsys, "kosync-enable", "on")
        assert res == {"ok": True, "enabled": False}
    assert len(fake.requests) == n


def test_sync_can_be_turned_off_and_on_without_the_password(cfg, capsys, fake):
    before = login(cfg, capsys, fake)
    _, res, _ = run(capsys, "kosync-enable", "off")
    assert res["enabled"] is False
    _, res, _ = run(capsys, "kosync-status")
    assert res == {"ok": True, "enabled": False, "configured": True, "url": fake.url, "username": "ayo",
                   "source": "custom", "auto": True}
    _, res, _ = run(capsys, "kosync-enable", "on")
    assert res["enabled"] is True and json.loads(cfg.kosync_path.read_text()) == before
    assert stat.S_IMODE(cfg.kosync_path.stat().st_mode) == 0o600


def test_auto_defaults_on(cfg, capsys, fake):
    assert kosync.auto_on(cfg) is True
    assert "auto" not in login(cfg, capsys, fake)
    assert kosync.auto_on(cfg) is True
    _, res, _ = run(capsys, "kosync-status")
    assert res["auto"] is True


def test_kosync_auto_off_written_0600_and_kept_on_login(cfg, capsys, fake):
    login(cfg, capsys, fake)
    code, res, out = run(capsys, "kosync-auto", "off")
    assert code == 0 and res == {"ok": True, "auto": False} and KEY not in out
    assert stat.S_IMODE(cfg.kosync_path.stat().st_mode) == 0o600
    assert json.loads(cfg.kosync_path.read_text())["auto"] is False and kosync.auto_on(cfg) is False
    assert login(cfg, capsys, fake)["auto"] is False
    _, res, _ = run(capsys, "kosync-status")
    assert res["auto"] is False and res["enabled"] is True
    _, res, _ = run(capsys, "kosync-auto", "on")
    assert res == {"ok": True, "auto": True} and kosync.auto_on(cfg) is True


def test_kosync_auto_without_a_login_is_kept_for_the_next_login(cfg, capsys, fake):
    code, res, _ = run(capsys, "kosync-auto", "off")
    assert code == 0 and res == {"ok": True, "auto": False} and not cfg.kosync_path.exists()
    assert json.loads(cfg.kosync_prefs_path.read_text()) == {"auto": False} and mode(cfg.kosync_prefs_path) == 0o600
    assert kosync.auto_on(cfg) is False
    assert login(cfg, capsys, fake)["auto"] is False


def test_auto_in_an_old_kosync_json_moves_to_prefs_on_a_switch(cfg, capsys, fake):
    old = login(cfg, capsys, fake)
    cfg.kosync_path.write_text(json.dumps({**old, "auto": False}))  # written by a build before kosync-prefs.json
    use_readest(cfg, capsys, fake)
    assert kosync.auto_on(cfg) is False and json.loads(cfg.kosync_prefs_path.read_text()) == {"auto": False}
    assert json.loads(cfg.kosync_path.read_text())["auto"] is False


def test_open_prep_auto_off_no_http(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    run(capsys, "kosync-auto", "off")
    n = len(fake.requests)
    code, res, _ = run(capsys, "open-prep", "--sync", "--lookup", "--", book.path)
    assert code == 0 and res["pull"] is None and res["candidates"] is None and "pull_error" not in res
    assert len(fake.requests) == n
    run(capsys, "open-prep", "--sync", "--manual", "--", book.path)
    assert len(fake.requests) > n  # Pull progress still asks the server


# ---- status ---------------------------------------------------------------------------------------------------

def test_status_shapes(cfg, capsys, fake, book):
    _, res, _ = run(capsys, "kosync-status")
    assert res == {"ok": True, "enabled": False, "configured": False, "source": "custom"}
    login(cfg, capsys, fake)
    n = len(fake.requests)
    _, res, out = run(capsys, "kosync-status")
    assert res == {"ok": True, "enabled": True, "configured": True, "url": fake.url, "username": "ayo",
                   "source": "custom", "auto": True, "pending": 0, "last_sync": None}
    assert len(fake.requests) == n and KEY not in out  # no network unless asked
    fake.put_status = 500
    run(capsys, "kosync-push", book.path)
    _, res, _ = run(capsys, "kosync-status", "--test")
    assert res["pending"] == 1 and res["reachable"] is True and "error" not in res


def test_status_test_reports_a_bad_login_and_a_dead_server(cfg, capsys, fake):
    s = login(cfg, capsys, fake)
    cfg.kosync_path.write_text(json.dumps({**s, "key": "2" * 32}))
    _, res, out = run(capsys, "kosync-status", "--test")
    assert res["reachable"] is True and res["error"] == "Wrong username or password" and "2" * 32 not in out
    cfg.kosync_path.write_text(json.dumps({**s, "url": "http://127.0.0.1:1"}))
    _, res, _ = run(capsys, "kosync-status", "--test")
    assert res["reachable"] is False and res["error"] == "Could not reach the server"


# ---- refresh --------------------------------------------------------------------------------------------------

QUEUED_AT = 1_790_000_000


def queue(cfg, capsys, fake, book, monkeypatch=None):
    login(cfg, capsys, fake)
    if monkeypatch is not None:
        monkeypatch.setattr(kosync, "_now", lambda: QUEUED_AT)
    fake.put_status = 500
    run(capsys, "kosync-push", book.path)
    fake.put_status = 200
    assert state_row(cfg)[2] == 1


def do_refresh(cfg):
    conn = db.open_db(cfg)
    try:
        return refresh(cfg, conn)
    finally:
        conn.close()


def test_refresh_retries_a_pending_push_once_and_clears_it(cfg, capsys, fake, book):
    queue(cfg, capsys, fake, book)
    puts = len(fake.calls("PUT"))
    r = do_refresh(cfg)
    assert r["kosync"] == {"pending": 1, "sent": 1, "dropped": 0}
    assert len(fake.calls("PUT")) == puts + 1
    assert state_row(cfg) == (XP[500], fake.clock, 0)
    r = do_refresh(cfg)
    assert "kosync" not in r and len(fake.calls("PUT")) == puts + 1


def test_refresh_keeps_the_flag_when_the_retry_fails_and_does_not_loop(cfg, capsys, fake, book):
    queue(cfg, capsys, fake, book)
    fake.put_status = 500
    puts = len(fake.calls("PUT"))
    r = do_refresh(cfg)
    assert r["kosync"] == {"pending": 1, "sent": 0, "dropped": 0}
    assert len(fake.calls("PUT")) == puts + 1 and state_row(cfg)[2] == 1


def test_refresh_does_not_retry_while_asleep_or_when_sync_is_off(cfg, capsys, fake, book, monkeypatch):
    queue(cfg, capsys, fake, book)
    puts = len(fake.calls("PUT"))
    monkeypatch.setattr(power, "state", lambda: "screenSaver")
    assert do_refresh(cfg)["mode"] == "asleep"
    monkeypatch.setattr(power, "state", lambda: "active")
    run(capsys, "kosync-enable", "off")
    do_refresh(cfg)
    assert len(fake.calls("PUT")) == puts and state_row(cfg)[2] == 1


def test_refresh_drops_a_pending_push_that_has_nothing_to_send(cfg, capsys, fake, book):
    queue(cfg, capsys, fake, book)
    (book.out / f"{book.cid}.posmap").unlink()
    puts = len(fake.calls("PUT"))
    do_refresh(cfg)
    assert len(fake.calls("PUT")) == puts and state_row(cfg)[2] == 0


def test_refresh_drops_a_queued_push_when_another_device_read_on(cfg, capsys, fake, book, monkeypatch):
    # Kindle offline (push queued), phone reads on and pushes, Kindle reconnects.
    queue(cfg, capsys, fake, book, monkeypatch)
    assert state_row(cfg)[2] == 1
    remote(fake, book, xp=XP[900], pct=0.9, ts=QUEUED_AT + 60)
    puts = len(fake.calls("PUT"))
    r = do_refresh(cfg)
    assert r["kosync"] == {"pending": 1, "sent": 0, "dropped": 1}
    assert len(fake.calls("PUT")) == puts and state_row(cfg)[2] == 0
    assert fake.records[book.did]["device_id"] == "readest"  # the phone's position stands
    assert fake.calls("GET")[-1]["path"] == f"/syncs/progress/{book.did}"


def test_refresh_sends_a_queued_push_when_the_other_device_read_before_it(cfg, capsys, fake, book, monkeypatch):
    queue(cfg, capsys, fake, book, monkeypatch)
    remote(fake, book, xp=XP[900], pct=0.9, ts=QUEUED_AT - 60)
    r = do_refresh(cfg)
    assert r["kosync"] == {"pending": 1, "sent": 1, "dropped": 0}
    assert fake.records[book.did]["device_id"] != "readest"


def test_refresh_sends_a_queued_push_when_the_newest_record_is_ours(cfg, capsys, fake, book, monkeypatch):
    queue(cfg, capsys, fake, book, monkeypatch)
    remote(fake, book, device="KoKindle", device_id=json.loads(cfg.kosync_path.read_text())["device_id"],
           ts=QUEUED_AT + 60)
    assert do_refresh(cfg)["kosync"]["sent"] == 1


def test_refresh_keeps_a_queued_push_when_the_check_fails(cfg, capsys, fake, book, monkeypatch):
    queue(cfg, capsys, fake, book, monkeypatch)
    puts = len(fake.calls("PUT"))
    monkeypatch.setattr(kosync, "READ_TIMEOUT", 0.2)
    fake.delay = 1.0
    r = do_refresh(cfg)
    assert r["kosync"] == {"pending": 1, "sent": 0, "dropped": 0} and state_row(cfg)[2] == 1
    assert len(fake.calls("PUT")) == puts


def test_the_queue_time_follows_the_latest_failed_push(cfg, capsys, fake, book, monkeypatch):
    login(cfg, capsys, fake)
    fake.put_status = 500
    for t, lpr in ((100, 600), (200, 950)):
        monkeypatch.setattr(kosync, "_now", lambda t=t: t)
        book.set_lpr(lpr)
        run(capsys, "kosync-push", book.path)
    conn = db.open_db(cfg)
    assert conn.execute("select queued_at from kosync_state").fetchone()[0] == 200
    conn.close()


def test_an_old_kosync_state_table_gets_queued_at(cfg):
    conn = db.open_db(cfg)
    conn.execute("drop table kosync_state")
    conn.execute("create table kosync_state(path text primary key, last_xpointer text, last_pushed_at int, "
                 "pending int not null default 0)")
    conn.commit()
    conn.close()
    conn = db.open_db(cfg)
    assert "queued_at" in [r[1] for r in conn.execute("pragma table_info(kosync_state)")]
    conn.close()


def test_a_push_the_unchanged_check_would_skip_clears_the_queue(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    run(capsys, "kosync-push", book.path)
    book.set_lpr(950)
    fake.put_status = 500
    run(capsys, "kosync-push", book.path)
    assert state_row(cfg)[2] == 1
    book.set_lpr(600)  # back to the pushed paragraph
    fake.put_status = 200
    _, res, _ = run(capsys, "kosync-push", book.path)
    assert res["skipped"] == "unchanged" and state_row(cfg)[2] == 0


# ---- force, minors --------------------------------------------------------------------------------------------

def test_force_pushes_an_unchanged_position(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    run(capsys, "kosync-push", book.path)
    puts = len(fake.calls("PUT"))
    _, res, _ = run(capsys, "kosync-push", book.path)
    assert res["skipped"] == "unchanged"
    code, res, _ = run(capsys, "kosync-push", "--force", "--", book.path)
    assert code == 0 and res["pushed"] is True and res["xpointer"] == XP[500]
    assert len(fake.calls("PUT")) == puts + 1 and state_row(cfg) == (XP[500], fake.clock, 0)


def test_force_does_not_bypass_the_other_checks(cfg, capsys, fake, book, monkeypatch):
    login(cfg, capsys, fake)
    (book.out / f"{book.cid}.kf8.version").write_text("7-kf8")
    _, res, _ = run(capsys, "kosync-push", "--force", "--", book.path)
    assert res["skipped"] == "no-map" and fake.calls("PUT") == []
    monkeypatch.setattr(power, "state", lambda: "screenSaver")
    _, res, _ = run(capsys, "kosync-push", "--force", "--", book.path)
    assert res == {"ok": True, "mode": "asleep"}


def test_a_path_starting_with_a_dash_works_after_double_dash(cfg, capsys, fake):
    login(cfg, capsys, fake)
    code, res, _ = run(capsys, "kosync-push", "--", "-odd.epub")
    assert code == 1 and res["error"] == "not found: -odd.epub"


def test_a_response_without_a_timestamp_keeps_the_last_one(cfg, capsys, fake, book, monkeypatch):
    login(cfg, capsys, fake)
    run(capsys, "kosync-push", book.path)
    sent_at = fake.clock
    monkeypatch.setattr(kosync, "_put", lambda s, plan: None)
    book.set_lpr(950)
    run(capsys, "kosync-push", book.path)
    assert state_row(cfg) == (XP[900], sent_at, 0)


def test_pull_404_means_no_remote(cfg, capsys, fake, book, monkeypatch):
    login(cfg, capsys, fake)
    monkeypatch.setattr(kosync, "_request", lambda s, m, p, b=None: (404, {"message": "not found"}))
    code, res, _ = run(capsys, "kosync-pull", book.path)
    assert code == 0 and res["remote"] is None and res["local"]["offset"] == 600


def test_pull_with_a_rejected_login_is_an_error(cfg, capsys, fake, book):
    s = login(cfg, capsys, fake)
    cfg.kosync_path.write_text(json.dumps({**s, "key": "0" * 32}))
    code, res, out = run(capsys, "kosync-pull", book.path)
    assert code == 1 and res["error"] == "Wrong username or password" and "0" * 32 not in out


def test_the_tls_handshake_gets_the_read_timeout_not_the_connect_timeout(monkeypatch):
    import socket
    import time
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)  # accepts the TCP connection in the kernel and never speaks TLS
    monkeypatch.setattr(kosync, "CONNECT_TIMEOUT", 0.05)
    monkeypatch.setattr(kosync, "READ_TIMEOUT", 0.4)
    s = {"url": f"https://127.0.0.1:{srv.getsockname()[1]}", "username": "u", "key": KEY}
    t = time.monotonic()
    with pytest.raises(kosync._Unreachable):
        kosync._request(s, "GET", "/users/auth")
    srv.close()
    assert 0.3 < time.monotonic() - t < 3


# ---- storage, start-up ----------------------------------------------------------------------------------------

def test_an_existing_schema_2_database_gets_the_table(cfg):
    conn = db.open_db(cfg)
    conn.execute("drop table kosync_state")
    conn.commit()
    conn.close()
    conn = db.open_db(cfg)
    assert conn.execute("select count(*) from kosync_state").fetchone()[0] == 0
    conn.close()


def test_scan_prunes_state_of_removed_books(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    run(capsys, "kosync-push", book.path)
    (cfg.documents / book.path).unlink()
    conn = db.open_db(cfg)
    scan(cfg, conn)
    conn.close()
    assert state_row(cfg) is None


def test_start_up_does_not_import_the_sync_client(cfg, capsys, fake):
    login(cfg, capsys, fake)  # settings present, nothing pending
    import subprocess
    import sys
    from pathlib import Path
    code = ("import sys; from kokindle_index.__main__ import main; main(['refresh']); "
            "print('kokindle_index.kosync' in sys.modules, 'http.client' in sys.modules)")
    root = Path(__file__).resolve().parents[2] / "extension/kokindle/indexer"
    env = {**os.environ, "PYTHONPATH": str(root)}
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True).stdout
    assert out.strip().splitlines()[-1] == "False False"


# ---- lazy kosync_id -------------------------------------------------------------------------------------------

def _forget_id(cfg):
    conn = db.open_db(cfg)
    conn.execute("update books set kosync_id = null")
    conn.commit()
    conn.close()


def _stored_id(cfg):
    conn = db.open_db(cfg)
    try:
        return conn.execute("select kosync_id from books").fetchone()[0]
    finally:
        conn.close()


def test_push_computes_and_stores_a_missing_kosync_id(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    _forget_id(cfg)
    code, res, _ = run(capsys, "kosync-push", book.path)
    assert code == 0 and res["pushed"] is True
    assert fake.calls("PUT")[0]["body"]["document"] == book.did
    assert _stored_id(cfg) == book.did


def test_pull_computes_and_stores_a_missing_kosync_id(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    _forget_id(cfg)
    remote(fake, book, xp=XP[500])
    _, res, _ = run(capsys, "kosync-pull", book.path)
    assert res["remote"]["offset"] == 500
    assert fake.calls("GET")[-1]["path"] == f"/syncs/progress/{book.did}"
    assert _stored_id(cfg) == book.did


def test_missing_id_with_an_unreadable_file_still_skips_with_no_id(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    _forget_id(cfg)
    (cfg.documents / book.path).unlink()
    _, res, _ = run(capsys, "kosync-push", book.path)
    assert res["skipped"] == "no-id"
    _, res, _ = run(capsys, "kosync-pull", book.path)
    assert res["skipped"] == "no-id"
    assert _stored_id(cfg) is None


# ---- last sync ------------------------------------------------------------------------------------------------

def test_status_reports_the_last_push_and_pull(cfg, capsys, fake, book, monkeypatch):
    login(cfg, capsys, fake)
    monkeypatch.setattr(kosync, "_now", lambda: 1_790_000_100)
    run(capsys, "kosync-push", book.path)
    _, res, _ = run(capsys, "kosync-status")
    assert res["last_sync"] == {"at": 1_790_000_100, "device": "KoKindle", "kind": "push"}
    monkeypatch.setattr(kosync, "_now", lambda: 1_790_000_200)
    remote(fake, book, xp=XP[100], device="KOReader", device_id="kor", ts=fake.clock + 500)
    run(capsys, "kosync-pull", book.path)
    _, res, _ = run(capsys, "kosync-status")
    assert res["last_sync"] == {"at": 1_790_000_200, "device": "KOReader", "kind": "pull"}


def test_a_pull_with_no_remote_still_counts_and_a_failed_pull_does_not(cfg, capsys, fake, book, monkeypatch):
    login(cfg, capsys, fake)
    monkeypatch.setattr(kosync, "_now", lambda: 1_790_000_300)
    run(capsys, "kosync-pull", book.path)
    _, res, _ = run(capsys, "kosync-status")
    assert res["last_sync"] == {"at": 1_790_000_300, "device": None, "kind": "pull"}
    s = json.loads(cfg.kosync_path.read_text())
    cfg.kosync_path.write_text(json.dumps({**s, "url": "http://127.0.0.1:1"}))
    monkeypatch.setattr(kosync, "_now", lambda: 1_790_000_400)
    run(capsys, "kosync-pull", book.path)
    _, res, _ = run(capsys, "kosync-status")
    assert res["last_sync"]["at"] == 1_790_000_300


def test_a_queued_push_is_not_a_sync(cfg, capsys, fake, book, monkeypatch):
    login(cfg, capsys, fake)
    fake.put_status = 500
    monkeypatch.setattr(kosync, "_now", lambda: 1_790_000_500)
    run(capsys, "kosync-push", book.path)
    _, res, _ = run(capsys, "kosync-status")
    assert res["last_sync"] is None


# ---- paragraph granularity ------------------------------------------------------------------------------------

def test_an_echo_of_our_xpointer_with_the_page_deep_in_a_long_paragraph_is_the_same(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    book.set_lpr(800)  # 300 units into the paragraph that starts at 500
    remote(fake, book, xp=XP[500], device="Readest", device_id="readest", ts=1_800_000_000)
    _, res, _ = run(capsys, "kosync-pull", book.path)
    assert res["remote"]["offset"] == 500 and res["remote"]["same"] is True
    assert res["local"]["offset"] == 800


def test_the_character_offset_does_not_matter(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    book.set_lpr(800)
    remote(fake, book, xp=XP[500] + "/text().57", device_id="readest")
    _, res, _ = run(capsys, "kosync-pull", book.path)
    assert res["remote"]["same"] is True


def test_another_paragraph_is_not_the_same(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    book.set_lpr(800)
    remote(fake, book, xp=XP[100], device_id="readest")
    _, res, _ = run(capsys, "kosync-pull", book.path)
    assert res["remote"]["same"] is False and res["remote"]["offset"] == 100


def test_our_last_pushed_paragraph_coming_back_is_the_same_even_after_reading_on(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    run(capsys, "kosync-push", book.path)  # lpr 600 -> paragraph 500
    book.set_lpr(950)
    remote(fake, book, xp=XP[500] + "/text().12", device_id="readest", ts=fake.clock + 500)
    _, res, _ = run(capsys, "kosync-pull", book.path)
    assert res["remote"]["same"] is True


def test_stay_then_the_echo_comes_back_is_the_same(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    book.set_lpr(950)
    code, res, _ = run(capsys, "kosync-push", "--force", "--", book.path)  # what Stay does
    assert res["pushed"] is True
    sent = fake.calls("PUT")[-1]["body"]["progress"]
    remote(fake, book, xp=sent, device_id="readest", ts=fake.clock + 500)
    _, res, _ = run(capsys, "kosync-pull", book.path)
    assert res["remote"]["same"] is True


# ---- a jump followed by a close without reading ---------------------------------------------------------------

def test_close_after_a_jump_without_reading_pushes_nothing(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    for lpr in (150, 450, 600):  # the paragraph before the target (100..500), then the target (500..900)
        book.set_lpr(lpr)
        _, res, _ = run(capsys, "kosync-push", "--jumped-to", "500", "--", book.path)
        assert res["skipped"] == "unchanged", lpr
    assert not fake.calls("PUT")


def test_close_after_a_jump_with_reading_pushes(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    book.set_lpr(950)
    _, res, _ = run(capsys, "kosync-push", "--jumped-to", "500", "--", book.path)
    assert res["pushed"] is True and res["xpointer"] == XP[900]


def test_jumped_to_far_before_the_page_still_pushes(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    book.set_lpr(600)
    _, res, _ = run(capsys, "kosync-push", "--jumped-to", "0", "--", book.path)
    assert res["pushed"] is True


# ---- status without the index lock ----------------------------------------------------------------------------

def test_status_answers_while_the_index_is_locked(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    with db.lock(cfg):
        t0 = time.monotonic()
        _, res, _ = run(capsys, "kosync-status")
    assert time.monotonic() - t0 < 5
    assert res["enabled"] is True and res["configured"] is True and res["username"] == "ayo"
    assert res["pending"] is None and res["last_sync"] is None


# ---- switching account ----------------------------------------------------------------------------------------

def test_login_to_another_account_forgets_the_sync_state(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    run(capsys, "kosync-push", book.path)
    assert state_row(cfg) is not None
    fake.user = "bob"
    code, res, _ = run(capsys, "kosync-login", "--", fake.url, "bob", KEY)
    assert code == 0 and state_row(cfg) is None
    _, res, _ = run(capsys, "kosync-status")
    assert res["last_sync"] is None and res["pending"] == 0


def test_login_to_another_server_forgets_the_sync_state(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    run(capsys, "kosync-push", book.path)
    other = Fake()
    try:
        code, _, _ = run(capsys, "kosync-login", "--", other.url, "ayo", KEY)
        assert code == 0 and state_row(cfg) is None
    finally:
        other.server.shutdown()
        other.server.server_close()


def test_login_again_to_the_same_account_keeps_the_sync_state(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    run(capsys, "kosync-push", book.path)
    login(cfg, capsys, fake)
    assert state_row(cfg) is not None


# ---- sideloaded MOBI (native: no conversion, the book's own .sdr) -----------------------------------------------

MP = "".join(f"<p>Paragraph {i}</p>\n" for i in range(1, 41))
MHTML = ("<html><head><title>T</title></head><body>" + MP + "</body></html>").encode()


def mxp(n, chars=0):
    return f"/html/body/body/p[{n}]/text().{chars}"


def moff(n):
    return MHTML.index(f"<p>Paragraph {n}<".encode())


class MBook:
    def __init__(self, cfg, cid, did):
        self.cfg, self.cid, self.did, self.path = cfg, cid, did, "Achebe/Chike.mobi"
        self.sdr = cfg.documents / "Achebe" / "Chike.sdr"

    def set_lpr(self, lpr):
        """The stock reader's state of a native book: lpr is `<pos>:<pos>:<n>:<base64>`."""
        self.sdr.mkdir(exist_ok=True)
        (self.sdr / getattr(self, "state", "Chike.mbs")).write_bytes(krds([("lpr", LPR(f"{lpr}:{lpr}:1:REFUQQAAAFhFQkFSAAAAAQAAAABFQlZT"))]))


def make_mobi(cfg, name="Chike.mobi", **kw):
    p = cfg.documents / "Achebe" / name
    p.parent.mkdir(exist_ok=True)
    p.write_bytes(build_native(MHTML, **kw))
    conn = db.open_db(cfg)
    scan(cfg, conn)
    cid, did = conn.execute("select content_id, kosync_id from books where path = ?", (f"Achebe/{name}",)).fetchone()
    conn.close()
    b = MBook(cfg, cid, did)
    b.path = f"Achebe/{name}"
    b.sdr = cfg.documents / "Achebe" / (name.rsplit(".", 1)[0] + ".sdr")
    b.state = name.rsplit(".", 1)[0] + ".mbs"
    return b


@pytest.fixture
def mbook(cfg):
    b = make_mobi(cfg)
    b.set_lpr(moff(12) + 7)
    return b


def mremote(fake, b, *, xp=None, pct=0.3, device="KindlePaperWhite", device_id="kpw", ts=1_800_000_000):
    fake.records[b.did] = {"document": b.did, "progress": xp or mxp(30), "percentage": pct,
                           "device": device, "device_id": device_id, "timestamp": ts}


def test_the_mobi_is_identified_by_the_partial_md5_of_the_file(cfg, mbook):
    from kokindle_index.kosync_id import partial_md5
    assert mbook.did == partial_md5(cfg.documents / mbook.path)


def test_mobi_push_reads_the_books_own_sdr_and_sends_the_mobi_xpointer(cfg, capsys, fake, mbook):
    login(cfg, capsys, fake)
    _, res, _ = run(capsys, "kosync-push", mbook.path)
    assert res["pushed"] is True and res["xpointer"] == mxp(12)
    (put,) = fake.calls("PUT")
    assert put["body"] == {"document": mbook.did, "progress": mxp(12), "percentage": (moff(12) + 7) / len(MHTML),
                           "device": "KoKindle", "device_id": json.loads(cfg.kosync_path.read_text())["device_id"]}
    assert (cfg.state / "posmaps" / f"{mbook.cid}.posmap").is_file()
    assert state_row(cfg)[0] == mxp(12)


def test_mobi_push_of_an_unchanged_position_sends_nothing(cfg, capsys, fake, mbook):
    login(cfg, capsys, fake)
    run(capsys, "kosync-push", mbook.path)
    mbook.set_lpr(moff(12) + 12)  # the same paragraph
    _, res, _ = run(capsys, "kosync-push", mbook.path)
    assert res["skipped"] == "unchanged" and len(fake.calls("PUT")) == 1


def test_mobi_push_follows_the_reader_to_another_paragraph(cfg, capsys, fake, mbook):
    login(cfg, capsys, fake)
    run(capsys, "kosync-push", mbook.path)
    mbook.set_lpr(moff(31) + 1)
    _, res, _ = run(capsys, "kosync-push", mbook.path)
    assert res["pushed"] is True and res["xpointer"] == mxp(31)


def test_mobi_push_without_reader_state_has_no_position(cfg, capsys, fake, mbook):
    login(cfg, capsys, fake)
    (mbook.sdr / "Chike.mbs").unlink()
    _, res, _ = run(capsys, "kosync-push", mbook.path)
    assert res["skipped"] == "no-position" and fake.calls("PUT") == []


def test_an_unmappable_mobi_pushes_nothing_and_says_no_map(cfg, capsys, fake):
    b = make_mobi(cfg, compression=17480)
    b.set_lpr(100)
    login(cfg, capsys, fake)
    _, res, _ = run(capsys, "kosync-push", b.path)
    assert res["skipped"] == "no-map" and fake.calls("PUT") == []
    assert "nomap=1" in (cfg.state / "posmaps" / f"{b.cid}.posmap").read_text()


def test_mobi_pull_maps_the_xpointer_to_an_offset(cfg, capsys, fake, mbook):
    login(cfg, capsys, fake)
    mremote(fake, mbook, xp=mxp(30, 4), pct=0.74)
    _, res, _ = run(capsys, "kosync-pull", mbook.path)
    assert res["remote"] == {"device": "KindlePaperWhite", "device_id": "kpw", "percentage": 0.74,
                             "xpointer": mxp(30, 4), "timestamp": 1_800_000_000, "same": False,
                             "offset": moff(30) + 3 + 4, "approx": False}
    assert res["local"] == {"offset": moff(12) + 7, "percentage": (moff(12) + 7) / len(MHTML)}
    assert fake.calls("GET")[-1]["path"] == f"/syncs/progress/{mbook.did}"


def test_mobi_pull_with_the_k5_character_offset_clamps_inside_the_paragraph(cfg, capsys, fake, mbook):
    login(cfg, capsys, fake)
    mremote(fake, mbook, xp=mxp(37, 95))
    _, res, _ = run(capsys, "kosync-pull", mbook.path)
    assert res["remote"]["offset"] == MHTML.index(b"</p>", moff(37)) - 1 and res["remote"]["approx"] is False


def test_mobi_pull_of_our_own_push_is_the_same(cfg, capsys, fake, mbook):
    login(cfg, capsys, fake)
    run(capsys, "kosync-push", mbook.path)
    _, res, _ = run(capsys, "kosync-pull", mbook.path)
    assert res["remote"]["same"] is True and res["remote"]["device"] == "KoKindle"


def test_mobi_pull_echo_of_the_paragraph_with_a_character_offset_is_the_same(cfg, capsys, fake, mbook):
    login(cfg, capsys, fake)
    mbook.set_lpr(moff(30) + 9)
    mremote(fake, mbook, xp=mxp(30, 5))
    _, res, _ = run(capsys, "kosync-pull", mbook.path)
    assert res["remote"]["same"] is True


def test_mobi_pull_with_an_unresolvable_xpointer_falls_back_to_the_percentage(cfg, capsys, fake, mbook):
    login(cfg, capsys, fake)
    mremote(fake, mbook, xp="/body/DocFragment[3]/body/p[7]/text().0", pct=0.25)
    _, res, _ = run(capsys, "kosync-pull", mbook.path)
    assert res["remote"]["offset"] == round(0.25 * len(MHTML)) and res["remote"]["approx"] is True


def test_an_unmappable_mobi_pulls_approximately(cfg, capsys, fake):
    b = make_mobi(cfg, compression=17480)
    b.set_lpr(100)
    login(cfg, capsys, fake)
    mremote(fake, b, xp=mxp(30), pct=0.5)
    _, res, _ = run(capsys, "kosync-pull", b.path)
    assert res["remote"]["offset"] == round(0.5 * len(MHTML)) and res["remote"]["approx"] is True
    assert res["local"]["offset"] == 100


def test_mobi_pull_without_any_state_still_answers(cfg, capsys, fake, mbook):
    login(cfg, capsys, fake)
    (mbook.sdr / "Chike.mbs").unlink()
    mremote(fake, mbook, xp=mxp(30))
    _, res, _ = run(capsys, "kosync-pull", mbook.path)
    assert res["remote"]["offset"] == moff(30) and res["local"] == {"offset": None, "percentage": None}


def test_a_mobi_indexed_before_ids_gets_one_on_push(cfg, capsys, fake, mbook):
    login(cfg, capsys, fake)
    conn = db.open_db(cfg)
    conn.execute("update books set kosync_id = null")
    conn.commit()
    conn.close()
    _, res, _ = run(capsys, "kosync-push", mbook.path)
    assert res["pushed"] is True and fake.calls("PUT")[0]["body"]["document"] == mbook.did


def test_mobi_close_after_a_jump_without_reading_pushes_nothing(cfg, capsys, fake, mbook):
    login(cfg, capsys, fake)
    mbook.set_lpr(moff(30) + 2)
    _, res, _ = run(capsys, "kosync-push", "--jumped-to", str(moff(30) + 7), "--", mbook.path)
    assert res["skipped"] == "unchanged" and not fake.calls("PUT")


def test_other_formats_still_do_not_sync(cfg, capsys, fake):
    (cfg.documents / "a.azw3").write_bytes(b"azw3")
    conn = db.open_db(cfg)
    scan(cfg, conn)
    conn.close()
    login(cfg, capsys, fake)
    _, res, _ = run(capsys, "kosync-push", "a.azw3")
    assert res["skipped"] == "not-epub" and not fake.calls("PUT")


def test_a_queued_mobi_push_is_retried_by_refresh(cfg, capsys, fake, mbook):
    login(cfg, capsys, fake)
    fake.put_status = 500
    _, res, _ = run(capsys, "kosync-push", mbook.path)
    assert res["queued"] is True
    fake.put_status = 200
    do_refresh(cfg)
    assert fake.calls("PUT")[-1]["body"]["progress"] == mxp(12) and state_row(cfg)[2] == 0


# ---- linking a book to another copy (title match, alias) ---------------------------------------------------------

OTHER = "c" * 32
OTHER2 = "d" * 32


def doc(did, title, author="Chinua Achebe", filename=None):
    return {"document": did, "title": title, "authors": author, "filename": filename or f"{title}.mobi",
            "status": "reading"}


@pytest.fixture
def chike(cfg):
    """A MOBI whose title comes from the long file name."""
    b = make_mobi(cfg, "Chike and the River - Chinua Achebe.mobi")
    b.set_lpr(moff(12) + 7)
    return b


def candidates(capsys, path, *flags):
    return run(capsys, "kosync-candidates", *flags, "--", path)[1]


def link(capsys, path, document):
    return run(capsys, "kosync-link", "--", path, document)


def test_candidates_match_the_title_by_case_punctuation_and_leading_article(cfg, capsys, fake, chike):
    login(cfg, capsys, fake)
    fake.docs = {"documents": [
        doc(OTHER, "CHIKE AND THE RIVER"), doc(OTHER2, "The Chike and the River."),
        doc("e" * 32, "Anthills of the Savannah"), doc("f" * 32, "Chike and the River", author="Someone Else"),
        doc(chike.did, "Chike and the River"), doc("1" * 32, "Chike and the River Part 2")]}
    res = candidates(capsys, chike.path)
    assert [c["document"] for c in res["candidates"]] == [OTHER, OTHER2]
    assert res["candidates"][0] == {"document": OTHER, "title": "CHIKE AND THE RIVER", "author": "Chinua Achebe",
                                    "filename": "CHIKE AND THE RIVER.mobi", "device": None}
    assert fake.calls("GET")[-1]["headers"]["x-auth-key"] == KEY


def test_candidates_accept_the_list_shapes_and_author_forms_of_the_server(cfg, capsys, fake, chike):
    login(cfg, capsys, fake)
    fake.docs = [{"document_hash": OTHER, "title": "Chike and the River", "author": "Achebe, Chinua"},
                 {"id": OTHER2, "title": "Chike and the River"}]  # no author: still a match
    res = candidates(capsys, chike.path)
    assert [c["document"] for c in res["candidates"]] == [OTHER, OTHER2]
    assert res["candidates"][0]["author"] == "Achebe, Chinua"


def test_candidates_name_the_device_of_the_newest_progress(cfg, capsys, fake, chike):
    login(cfg, capsys, fake)
    fake.docs = {"documents": [doc(OTHER, "Chike and the River")]}
    fake.devices[OTHER] = {"devices": [{"device": "Readest", "timestamp": 10}, {"device": "KindlePaperWhite", "timestamp": 99}]}
    (c,) = candidates(capsys, chike.path)["candidates"]
    assert c["device"] == "KindlePaperWhite"
    assert fake.calls("GET")[-1]["path"] == f"/api/v1/progress/{OTHER}"


def test_candidates_on_a_server_without_the_list_say_unsupported(cfg, capsys, fake, chike):
    login(cfg, capsys, fake)
    assert candidates(capsys, chike.path) == {"ok": True, "enabled": True, "candidates": [], "unsupported": True,
                                              "linked": None}


def test_candidates_with_sync_off_or_a_bad_login(cfg, capsys, fake, chike):
    assert candidates(capsys, chike.path)["enabled"] is False and not fake.requests
    login(cfg, capsys, fake)
    fake.user = "someone-else"
    code, res, _ = run(capsys, "kosync-candidates", "--", chike.path)
    assert code == 1 and res["error"] == "Wrong username or password"


def test_candidates_are_bounded_and_not_offered_for_other_formats(cfg, capsys, fake, chike):
    login(cfg, capsys, fake)
    fake.docs = {"documents": [doc(f"{i:032x}", "Chike and the River") for i in range(1, 30)]}
    assert len(candidates(capsys, chike.path)["candidates"]) == 5
    (cfg.documents / "a.pdf").write_bytes(b"%PDF")
    conn = db.open_db(cfg)
    scan(cfg, conn)
    conn.close()
    assert candidates(capsys, "a.pdf")["skipped"] == "not-epub"


def test_link_then_push_sends_under_the_linked_document_and_unlink_goes_back(cfg, capsys, fake, chike):
    login(cfg, capsys, fake)
    code, res, _ = link(capsys, chike.path, OTHER)
    assert code == 0 and res["linked"] == OTHER
    _, res, _ = run(capsys, "kosync-push", "--", chike.path)
    assert res["pushed"] is True and fake.calls("PUT")[-1]["body"]["document"] == OTHER
    link(capsys, chike.path, "-")
    _, res, _ = run(capsys, "kosync-push", "--", chike.path)
    assert res["pushed"] is True and fake.calls("PUT")[-1]["body"]["document"] == chike.did


def test_the_first_push_after_linking_is_not_skipped_as_unchanged(cfg, capsys, fake, chike):
    login(cfg, capsys, fake)
    run(capsys, "kosync-push", "--", chike.path)
    link(capsys, chike.path, OTHER)
    _, res, _ = run(capsys, "kosync-push", "--", chike.path)
    assert res["pushed"] is True and fake.calls("PUT")[-1]["body"]["document"] == OTHER


def test_link_then_pull_reads_the_linked_document(cfg, capsys, fake, chike):
    login(cfg, capsys, fake)
    link(capsys, chike.path, OTHER)
    fake.records[OTHER] = {"document": OTHER, "progress": mxp(30), "percentage": moff(30) / len(MHTML),
                           "device": "KindlePaperWhite", "device_id": "kpw", "timestamp": 1_800_000_000}
    _, res, _ = run(capsys, "kosync-pull", "--", chike.path)
    assert fake.calls("GET")[-1]["path"] == f"/syncs/progress/{OTHER}"
    assert res["remote"]["offset"] == moff(30) and res["remote"]["approx"] is False


def test_a_linked_pull_is_trusted_within_five_points_and_approximate_beyond(cfg, capsys, fake, chike):
    login(cfg, capsys, fake)
    link(capsys, chike.path, OTHER)
    at = moff(30) / len(MHTML)
    for pct, approx in ((at + 0.049, False), (at - 0.049, False), (at + 0.06, True), (at - 0.2, True)):
        mremote(fake, chike, xp=mxp(30), pct=pct)
        fake.records[OTHER] = fake.records.pop(chike.did)
        _, res, _ = run(capsys, "kosync-pull", "--", chike.path)
        assert res["remote"]["approx"] is approx, pct
        want = round(pct * len(MHTML)) if approx else moff(30)
        assert res["remote"]["offset"] == want, pct


def test_an_unlinked_pull_keeps_trusting_the_xpointer_whatever_the_percentage(cfg, capsys, fake, chike):
    login(cfg, capsys, fake)
    mremote(fake, chike, xp=mxp(30), pct=0.99)
    _, res, _ = run(capsys, "kosync-pull", "--", chike.path)
    assert res["remote"]["approx"] is False and res["remote"]["offset"] == moff(30)


def test_a_link_of_epub_applies_the_same_check(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    link(capsys, book.path, OTHER)
    fake.records[OTHER] = {"document": OTHER, "progress": XP[500], "percentage": 0.9, "device": "KOReader",
                           "device_id": "k", "timestamp": 1_800_000_000}
    _, res, _ = run(capsys, "kosync-pull", "--", book.path)
    assert res["remote"]["approx"] is True and res["remote"]["offset"] == 900


def test_a_link_never_outlives_the_file_it_was_made_for(cfg, capsys, fake, chike):
    login(cfg, capsys, fake)
    link(capsys, chike.path, OTHER)
    conn = db.open_db(cfg)
    conn.execute("update books set kosync_id = ?", ("9" * 32,))  # the file at this path is another book now
    conn.commit()
    conn.close()
    _, res, _ = run(capsys, "kosync-push", "--", chike.path)
    assert res["pushed"] is True and fake.calls("PUT")[-1]["body"]["document"] == "9" * 32
    run(capsys, "kosync-pull", "--", chike.path)
    assert fake.calls("GET")[-1]["path"] == f"/syncs/progress/{'9' * 32}"
    assert candidates(capsys, chike.path)["linked"] is None


def test_a_no_is_remembered_and_candidates_are_not_offered_again(cfg, capsys, fake, chike):
    login(cfg, capsys, fake)
    fake.docs = {"documents": [doc(OTHER, "Chike and the River")]}
    assert len(candidates(capsys, chike.path)["candidates"]) == 1
    link(capsys, chike.path, "-")
    n = len(fake.requests)
    res = candidates(capsys, chike.path)
    assert res["candidates"] == [] and res["declined"] is True and len(fake.requests) == n
    assert len(candidates(capsys, chike.path, "--force")["candidates"]) == 1  # Change, from Book actions
    _, res, _ = run(capsys, "kosync-push", "--", chike.path)
    assert fake.calls("PUT")[-1]["body"]["document"] == chike.did


def test_candidates_report_the_current_link(cfg, capsys, fake, chike):
    login(cfg, capsys, fake)
    fake.docs = {"documents": [doc(OTHER, "Chike and the River")]}
    link(capsys, chike.path, OTHER)
    assert candidates(capsys, chike.path)["linked"] == OTHER


@pytest.mark.parametrize("doc_id", ["", "has space", "a/b", "x" * 200, "short", "-x"])
def test_link_rejects_a_bad_document_id(cfg, capsys, fake, chike, doc_id):
    login(cfg, capsys, fake)
    code, res, _ = run(capsys, "kosync-link", "--", chike.path, doc_id)
    assert code == 1 and res["ok"] is False


def test_link_to_our_own_id_and_to_an_unknown_book_are_errors(cfg, capsys, fake, chike):
    login(cfg, capsys, fake)
    assert link(capsys, chike.path, chike.did)[0] == 1
    code, res, _ = link(capsys, "nope.mobi", OTHER)
    assert code == 1 and res["error"] == "not found: nope.mobi"


def test_link_works_with_sync_off_and_makes_no_http_call(cfg, capsys, fake, chike):
    code, res, _ = link(capsys, chike.path, OTHER)
    assert code == 0 and res["linked"] == OTHER and not fake.requests


def test_a_queued_push_of_a_linked_book_goes_to_the_link(cfg, capsys, fake, chike):
    login(cfg, capsys, fake)
    link(capsys, chike.path, OTHER)
    fake.put_status = 500
    run(capsys, "kosync-push", "--", chike.path)
    fake.put_status = 200
    do_refresh(cfg)
    assert fake.calls("PUT")[-1]["body"]["document"] == OTHER


def test_an_old_kosync_state_table_gets_the_alias_columns(cfg):
    conn = db.open_db(cfg)
    conn.execute("drop table kosync_state")
    conn.execute("create table kosync_state(path text primary key, last_xpointer text, last_pushed_at int, "
                 "pending int not null default 0, queued_at int, synced_at int, synced_device text, synced_kind text)")
    conn.commit()
    conn.close()
    conn = db.open_db(cfg)
    cols = {r[1] for r in conn.execute("pragma table_info(kosync_state)")}
    conn.close()
    conn = db.open_db(cfg)  # idempotent
    conn.close()
    assert {"alias", "alias_of"} <= cols


# ---- map failures and stale maps (Batch A review) ---------------------------------------------------------------

def test_a_damaged_mobi_is_decoded_once_not_on_every_push_and_pull(cfg, capsys, fake, monkeypatch):
    from kokindle_index import mobi_posmap
    b = make_mobi(cfg, compression=17480)
    b.set_lpr(100)
    login(cfg, capsys, fake)
    calls = []
    real = mobi_posmap._decode
    monkeypatch.setattr(mobi_posmap, "_decode", lambda p: calls.append(1) or real(p))
    for _ in range(3):
        run(capsys, "kosync-push", "--", b.path)
        run(capsys, "kosync-pull", "--", b.path)
    assert len(calls) == 1


def test_an_unreadable_mobi_is_not_remembered_as_unmappable(cfg, tmp_path):
    from kokindle_index import mobi_posmap
    assert mobi_posmap.ensure(cfg, "c1", tmp_path / "missing.mobi") is None
    assert not (cfg.state / "posmaps" / "c1.posmap").exists()


def test_an_edited_book_of_the_same_content_id_never_serves_the_old_map(cfg, tmp_path):
    from kokindle_index import mobi_posmap
    book = tmp_path / "b.mobi"
    book.write_bytes(build_native(MHTML))
    assert len(mobi_posmap.ensure(cfg, "c1", book)) == 40
    longer = MHTML.replace(b"</body>", b"<p>one more</p></body>")
    book.write_bytes(build_native(longer))
    assert len(mobi_posmap.ensure(cfg, "c1", book)) == 41


def test_the_pull_survives_any_decoder_failure_while_refining(cfg, capsys, fake, mbook, monkeypatch):
    from kokindle_index import mobi_posmap
    login(cfg, capsys, fake)
    for exc in (IndexError, OverflowError, ValueError, OSError):
        def boom(p, exc=exc):
            raise exc("x")
        monkeypatch.setattr(mobi_posmap, "decode_text", boom)
        mremote(fake, mbook, xp=mxp(30, 4))
        _, res, _ = run(capsys, "kosync-pull", "--", mbook.path)
        assert res["remote"]["offset"] == moff(30), exc


def test_pull_reports_the_link_state_for_the_ui(cfg, capsys, fake, chike):
    login(cfg, capsys, fake)
    _, res, _ = run(capsys, "kosync-pull", "--", chike.path)
    assert res["linked"] is None and res["declined"] is False
    link(capsys, chike.path, OTHER)
    _, res, _ = run(capsys, "kosync-pull", "--", chike.path)
    assert res["linked"] == OTHER and res["declined"] is False
    link(capsys, chike.path, "-")
    _, res, _ = run(capsys, "kosync-pull", "--", chike.path)
    assert res["linked"] is None and res["declined"] is True


@pytest.mark.parametrize("a,b,agree", [
    ("Achebe, Chinua", "Chinua Achebe", True),
    ("Chinua Achebe", "Unknown", True),
    ("", "Someone", True),
    ("A and B", "C and D", False),
    ("A B & C D", "E F & G H", False),
    ("Ann Lee & Bo Kim", "Cy Fox and Di Roe", False),
    ("Ann Lee with Bo Kim", "Cy Fox et Di Roe", False),
    ("Ann Lee y Bo Kim", "Cy Fox und Di Roe", False),
    ("Ann Lee and Bo Kim", "Bo Kim et Ann Lee", True),
    ("J. K. Rowling", "Rowling, J.K.", True),
    ("J. Smith", "K. Jones", False),
])
def test_authors_agree_on_a_name_part_not_on_a_connector_or_an_initial(a, b, agree):
    assert kosync._authors_agree(a, b) is agree


# ---- a first push under a link must not go backward (final review) ----------------------------------------------

def other_ahead(fake, pct, device_id="kpw"):
    fake.records[OTHER] = {"document": OTHER, "progress": mxp(39), "percentage": pct, "device": "KindlePaperWhite",
                           "device_id": device_id, "timestamp": 1_800_000_000}


def test_the_first_push_under_a_link_skips_when_the_other_copy_is_ahead(cfg, capsys, fake, chike):
    login(cfg, capsys, fake)
    link(capsys, chike.path, OTHER)
    other_ahead(fake, 0.9)
    _, res, _ = run(capsys, "kosync-push", "--", chike.path)
    assert res["skipped"] == "remote-ahead" and fake.calls("PUT") == []
    assert fake.calls("GET")[-1]["path"] == f"/syncs/progress/{OTHER}"
    _, res, _ = run(capsys, "kosync-push", "--", chike.path)  # still ahead: still skipped, nothing recorded
    assert res["skipped"] == "remote-ahead"
    assert state_row(cfg)[1] is None
    chike.set_lpr(int(len(MHTML) * 0.95))  # the user read past it
    _, res, _ = run(capsys, "kosync-push", "--", chike.path)
    assert res["pushed"] is True and fake.calls("PUT")[-1]["body"]["document"] == OTHER


def test_the_first_push_under_a_link_goes_when_the_other_copy_is_behind_or_level_or_ours(cfg, capsys, fake, chike):
    login(cfg, capsys, fake)
    mine = (moff(12) + 7) / len(MHTML)
    for pct, dev in ((0.0, "kpw"), (mine, "kpw"), (mine + 0.01, "kpw"), (0.99, json.loads(cfg.kosync_path.read_text())["device_id"])):
        link(capsys, chike.path, OTHER)
        other_ahead(fake, pct, dev)
        _, res, _ = run(capsys, "kosync-push", "--", chike.path)
        assert res["pushed"] is True, (pct, dev)


def test_after_the_first_push_a_linked_book_pushes_without_asking_the_server(cfg, capsys, fake, chike):
    login(cfg, capsys, fake)
    link(capsys, chike.path, OTHER)
    run(capsys, "kosync-push", "--", chike.path)
    gets = len(fake.calls("GET"))
    chike.set_lpr(moff(31) + 1)
    _, res, _ = run(capsys, "kosync-push", "--", chike.path)
    assert res["pushed"] is True and len(fake.calls("GET")) == gets


def test_the_check_is_for_linked_books_only_and_force_skips_it(cfg, capsys, fake, chike, mbook):
    login(cfg, capsys, fake)
    gets = len(fake.calls("GET"))
    run(capsys, "kosync-push", "--", mbook.path)  # not linked
    assert len(fake.calls("GET")) == gets
    link(capsys, chike.path, OTHER)
    other_ahead(fake, 0.9)
    _, res, _ = run(capsys, "kosync-push", "--force", "--", chike.path)  # Stay: the user chose to keep this place
    assert res["pushed"] is True


def test_the_first_push_under_a_link_queues_when_the_server_cannot_be_asked(cfg, capsys, fake, chike):
    login(cfg, capsys, fake)
    link(capsys, chike.path, OTHER)
    fake.server.shutdown()
    fake.server.server_close()
    _, res, _ = run(capsys, "kosync-push", "--", chike.path)
    assert res["queued"] is True


def test_a_queued_first_push_under_a_link_is_dropped_when_the_other_copy_is_ahead(cfg, capsys, fake, chike):
    login(cfg, capsys, fake)
    link(capsys, chike.path, OTHER)
    fake.put_status = 500
    other_ahead(fake, 0.1)
    run(capsys, "kosync-push", "--", chike.path)  # behind: tried, the PUT failed, queued
    fake.put_status = 200
    other_ahead(fake, 0.9)
    do_refresh(cfg)
    assert state_row(cfg)[2] == 0
    assert len([p for p in fake.calls("PUT") if p["body"]["document"] == OTHER]) == 1  # only the failed attempt


def test_candidates_name_each_document_once(cfg, capsys, fake, chike):
    login(cfg, capsys, fake)
    fake.docs = {"documents": [doc(OTHER, "Chike and the River"), doc(OTHER, "Chike and the River")]}
    assert len(candidates(capsys, chike.path)["candidates"]) == 1


# ---- the link follows the book (final review) ------------------------------------------------------------------

def states(cfg):
    conn = db.open_db(cfg)
    try:
        return {r[0]: tuple(r[1:]) for r in conn.execute("select path, alias, alias_of, last_xpointer, pending from kosync_state")}
    finally:
        conn.close()


def linked_and_pushed(cfg, capsys, fake, chike):
    login(cfg, capsys, fake)
    link(capsys, chike.path, OTHER)
    run(capsys, "kosync-push", "--", chike.path)
    return states(cfg)[chike.path]


def test_moving_a_linked_book_keeps_its_link_and_position(cfg, capsys, fake, chike):
    before = linked_and_pushed(cfg, capsys, fake, chike)
    run(capsys, "mkdir", "--", "", "Other")
    code, res, _ = run(capsys, "move", "--", chike.path, "Other")
    assert code == 0
    assert states(cfg) == {res["path"]: before}
    _, pushed, _ = run(capsys, "kosync-pull", "--", res["path"])
    assert pushed["linked"] == OTHER


def test_renaming_a_declined_book_keeps_its_never(cfg, capsys, fake, chike):
    login(cfg, capsys, fake)
    link(capsys, chike.path, "-")
    code, res, _ = run(capsys, "rename", "--", chike.path, "Chike renamed")
    assert code == 0
    assert states(cfg)[res["path"]][:2] == ("", chike.did) and len(states(cfg)) == 1
    fake.docs = {"documents": [doc(OTHER, "Chike and the River")]}
    assert candidates(capsys, res["path"])["declined"] is True


def test_moving_or_renaming_a_folder_moves_the_state_of_every_book_under_it(cfg, capsys, fake, chike):
    before = linked_and_pushed(cfg, capsys, fake, chike)
    run(capsys, "mkdir", "--", "", "Other")
    run(capsys, "move-folder", "--", "Achebe", "Other")
    (path,) = states(cfg)
    assert path.startswith("Other/Achebe/") and states(cfg)[path] == before
    run(capsys, "rename-folder", "--", "Other/Achebe", "Nigeria")
    (path,) = states(cfg)
    assert path.startswith("Other/Nigeria/") and states(cfg)[path] == before


def test_a_stale_state_row_at_the_destination_does_not_block_a_move(cfg, capsys, fake, chike):
    before = linked_and_pushed(cfg, capsys, fake, chike)
    run(capsys, "mkdir", "--", "", "Other")
    conn = db.open_db(cfg)
    conn.execute("insert into kosync_state(path, pending) values (?, 1)", ("Other/" + chike.path.split("/")[1],))
    conn.commit()
    conn.close()
    code, res, _ = run(capsys, "move", "--", chike.path, "Other")
    assert code == 0 and states(cfg) == {res["path"]: before}


# ---- Readest as the server ------------------------------------------------------------------------------------

RKEY = "k1"
RMD5 = hashlib.md5(RKEY.encode()).hexdigest()
RUSER = "reader@example.com"


def readest_fake(fake):
    fake.key, fake.user, fake.prefix = RMD5, RUSER, "/api/crosspoint"


def sign_in_readest(cfg, fake, username=RUSER, base=None):
    cfg.readest_path.write_text(json.dumps({"version": 1, "base_url": base or fake.url, "key": RKEY,
                                            "key_id": "kid", "username": username}))


def use_readest(cfg, capsys, fake):
    readest_fake(fake)
    sign_in_readest(cfg, fake)
    return run(capsys, "kosync-source", "readest")


def mode(path):
    return stat.S_IMODE(path.stat().st_mode)


def test_auto_off_survives_a_source_switch_both_ways(cfg, capsys, fake):
    login(cfg, capsys, fake)
    run(capsys, "kosync-auto", "off")
    use_readest(cfg, capsys, fake)
    assert kosync.auto_on(cfg) is False
    run(capsys, "kosync-auto", "on")
    run(capsys, "kosync-source", "custom")
    assert kosync.auto_on(cfg) is True


def test_source_readest_writes_kosync_json(cfg, capsys, fake):
    old = login(cfg, capsys, fake)
    code, res, out = use_readest(cfg, capsys, fake)
    assert code == 0 and res == {"ok": True, "source": "readest", "enabled": True}
    assert json.loads(cfg.kosync_path.read_text()) == {
        "url": fake.url + "/api/crosspoint", "username": RUSER, "key": RMD5, "device_id": old["device_id"],
        "enabled": True, "source": "readest"}
    assert json.loads(cfg.kosync_custom_path.read_text()) == old
    assert mode(cfg.kosync_path) == 0o600 and mode(cfg.kosync_custom_path) == 0o600
    assert RKEY not in out and RMD5 not in out


def test_source_readest_with_no_custom_login_makes_a_fresh_device_id(cfg, capsys, fake):
    use_readest(cfg, capsys, fake)
    s = json.loads(cfg.kosync_path.read_text())
    assert s["source"] == "readest" and len(s["device_id"]) == 32 and not cfg.kosync_custom_path.exists()


def test_source_readest_again_keeps_the_saved_custom_login(cfg, capsys, fake):
    old = login(cfg, capsys, fake)
    use_readest(cfg, capsys, fake)
    run(capsys, "kosync-enable", "off")
    code, res, _ = run(capsys, "kosync-source", "readest")
    assert res["enabled"] is True and json.loads(cfg.kosync_custom_path.read_text()) == old


def test_source_readest_falls_back_to_a_label_for_an_unusable_username(cfg, capsys, fake):
    readest_fake(fake)
    fake.user = "readest"
    sign_in_readest(cfg, fake, username="")
    run(capsys, "kosync-source", "readest")
    assert json.loads(cfg.kosync_path.read_text())["username"] == "readest"


def test_percentage_of_a_book_not_in_the_index_is_none(cfg, book):
    conn = db.open_db(cfg)
    try:
        assert kosync.percentage(cfg, conn, "Wells/Red.epub") == 0.6
        assert kosync.percentage(cfg, conn, "Gone/Away.epub") is None
    finally:
        conn.close()


def test_source_readest_without_signin(cfg, capsys, fake):
    old = login(cfg, capsys, fake)
    code, res, _ = run(capsys, "kosync-source", "readest")
    assert res == {"ok": False, "error": "Sign in to Readest first"}
    assert json.loads(cfg.kosync_path.read_text()) == old and not cfg.kosync_custom_path.exists()


def test_source_readest_refuses_a_plain_http_server(cfg, capsys, fake):
    sign_in_readest(cfg, fake, base="http://readest.example.test")
    _, res, _ = run(capsys, "kosync-source", "readest")
    assert res["ok"] is False and not cfg.kosync_path.exists()


def test_source_custom_restores(cfg, capsys, fake):
    old = login(cfg, capsys, fake)
    use_readest(cfg, capsys, fake)
    code, res, _ = run(capsys, "kosync-source", "custom")
    assert code == 0 and res == {"ok": True, "source": "custom", "enabled": True}
    assert json.loads(cfg.kosync_path.read_text()) == {**old, "source": "custom"}
    assert mode(cfg.kosync_path) == 0o600 and not cfg.kosync_custom_path.exists()
    assert run(capsys, "kosync-status")[1]["source"] == "custom"


def test_source_custom_without_a_saved_login_turns_sync_off(cfg, capsys, fake):
    use_readest(cfg, capsys, fake)
    code, res, out = run(capsys, "kosync-source", "custom")
    assert res == {"ok": True, "source": "custom", "enabled": False}
    assert not cfg.kosync_path.exists() and RMD5 not in out
    assert run(capsys, "kosync-status")[1] == {"ok": True, "enabled": False, "configured": False, "source": "custom"}


def test_auto_off_survives_leaving_readest_with_no_saved_login(cfg, capsys, fake):
    use_readest(cfg, capsys, fake)
    run(capsys, "kosync-auto", "off")
    run(capsys, "kosync-source", "custom")
    assert not cfg.kosync_path.exists() and mode(cfg.kosync_prefs_path) == 0o600
    run(capsys, "kosync-source", "readest")
    assert kosync.auto_on(cfg) is False and json.loads(cfg.kosync_path.read_text())["auto"] is False


def test_auto_off_parked_with_no_login_reaches_the_next_custom_login(cfg, capsys, fake):
    use_readest(cfg, capsys, fake)
    run(capsys, "kosync-auto", "off")
    run(capsys, "kosync-source", "custom")
    fake.key, fake.user, fake.prefix = KEY, "ayo", ""
    assert login(cfg, capsys, fake)["auto"] is False


def test_leaving_readest_with_auto_unset_parks_nothing(cfg, capsys, fake):
    use_readest(cfg, capsys, fake)
    run(capsys, "kosync-source", "custom")
    assert not cfg.kosync_prefs_path.exists()


def test_source_custom_while_already_custom_changes_nothing(cfg, capsys, fake):
    old = login(cfg, capsys, fake)
    _, res, _ = run(capsys, "kosync-source", "custom")
    assert res == {"ok": True, "source": "custom", "enabled": True}
    assert json.loads(cfg.kosync_path.read_text()) == old


def test_source_switch_clears_server_state(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    run(capsys, "kosync-push", book.path)
    conn = db.open_db(cfg)
    conn.execute("update kosync_state set pending = 1, queued_at = 5, alias = 'abc', alias_of = ?", (book.did,))
    conn.commit()
    conn.close()
    use_readest(cfg, capsys, fake)

    def row():
        c = db.open_db(cfg)
        try:
            return tuple(c.execute("select last_xpointer, last_pushed_at, pending, queued_at, synced_at, synced_device, "
                                   "synced_kind, alias, alias_of from kosync_state").fetchone())
        finally:
            c.close()
    assert row() == (None, None, 0, None, None, None, None, "abc", book.did)
    conn = db.open_db(cfg)
    conn.execute("update kosync_state set alias = '', last_xpointer = 'x', last_pushed_at = 9")
    conn.commit()
    conn.close()
    run(capsys, "kosync-source", "custom")
    assert row() == (None, None, 0, None, None, None, None, "", book.did)  # a remembered "Never" survives


def test_push_readest_sends_metadata(cfg, capsys, fake, book):
    use_readest(cfg, capsys, fake)
    code, res, _ = run(capsys, "kosync-push", book.path)
    assert code == 0 and res["pushed"] is True
    (put,) = fake.calls("PUT")
    assert put["path"] == "/api/crosspoint/syncs/progress"
    # Field names Readest's linkCopy reads: metadata.title and metadata.authors (one string, joined with ", ").
    assert put["body"]["metadata"] == {"title": "All Systems Red", "authors": "Martha Wells"}
    assert put["headers"]["x-auth-key"] == RMD5 and put["headers"]["x-auth-user"] == RUSER


def test_push_readest_joins_authors_with_commas(cfg, capsys, fake, book):
    conn = db.open_db(cfg)
    conn.execute("update books set authors = 'A One & B Two'")
    conn.commit()
    conn.close()
    use_readest(cfg, capsys, fake)
    run(capsys, "kosync-push", book.path)
    assert fake.calls("PUT")[0]["body"]["metadata"]["authors"] == "A One, B Two"


def test_push_custom_sends_no_metadata(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    run(capsys, "kosync-push", book.path)
    assert "metadata" not in fake.calls("PUT")[0]["body"]


def test_retry_after_a_failed_readest_push_still_carries_metadata(cfg, capsys, fake, book):
    use_readest(cfg, capsys, fake)
    fake.put_status = 500
    run(capsys, "kosync-push", book.path)
    fake.put_status = 200
    do_refresh(cfg)
    assert fake.calls("PUT")[-1]["body"]["metadata"]["title"] == "All Systems Red"


def test_candidates_readest_no_http(cfg, capsys, fake, chike):
    use_readest(cfg, capsys, fake)
    n = len(fake.requests)
    res = candidates(capsys, chike.path)
    assert res["candidates"] == [] and res["unsupported"] is True and res["linked"] is None
    assert len(fake.requests) == n
    res = candidates(capsys, chike.path, "--force")
    assert res["unsupported"] is True and len(fake.requests) == n


def test_pull_from_readest_uses_the_readest_mount(cfg, capsys, fake, book):
    use_readest(cfg, capsys, fake)
    fake.records[book.did] = {"document": book.did, "progress": XP[500], "percentage": 0.6, "device": "Readest",
                              "device_id": "readest", "timestamp": 1_800_000_000}
    _, res, _ = run(capsys, "kosync-pull", book.path)
    assert res["remote"]["device"] == "Readest" and fake.calls("GET")[0]["path"] == f"/api/crosspoint/syncs/progress/{book.did}"


# ---- Readest: aliases, a revoked key, switching mid-flight -----------------------------------------------------

def set_alias(cfg, path, alias, alias_of):
    conn = db.open_db(cfg)
    conn.execute("insert or ignore into kosync_state(path, pending) values (?, 0)", (path,))
    conn.execute("update kosync_state set alias = ?, alias_of = ? where path = ?", (alias, alias_of, path))
    conn.commit()
    conn.close()


def test_push_readest_uses_the_own_id_even_with_an_alias(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    run(capsys, "kosync-link", "--", book.path, OTHER)
    use_readest(cfg, capsys, fake)
    run(capsys, "kosync-push", book.path)
    (put,) = fake.calls("PUT")
    assert put["body"]["document"] == book.did and "metadata" in put["body"]
    assert [r for r in fake.calls("GET") if "/syncs/progress/" in r["path"]] == []  # no first-push verification


def test_push_custom_still_uses_the_alias(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    run(capsys, "kosync-link", "--", book.path, OTHER)
    run(capsys, "kosync-push", book.path)
    assert fake.calls("PUT")[0]["body"]["document"] == OTHER


def record(fake, doc, xp=None, pct=0.5):
    fake.records[doc] = {"document": doc, "progress": xp or XP[500], "percentage": pct, "device": "Readest",
                         "device_id": "readest", "timestamp": 1_800_000_000}


def test_pull_readest_tries_the_own_id_first_and_needs_no_alias_when_found(cfg, capsys, fake, book):
    use_readest(cfg, capsys, fake)
    set_alias(cfg, book.path, OTHER, book.did)
    fake.missing_404 = True
    record(fake, book.did)
    _, res, _ = run(capsys, "kosync-pull", book.path)
    assert res["remote"]["percentage"] == 0.5 and res["linked"] is None
    assert [r["path"].rsplit("/", 1)[1] for r in fake.calls("GET")] == [book.did]


def test_pull_readest_falls_back_to_the_alias_on_404(cfg, capsys, fake, book):
    use_readest(cfg, capsys, fake)
    set_alias(cfg, book.path, OTHER, book.did)
    fake.missing_404 = True
    record(fake, OTHER)
    _, res, _ = run(capsys, "kosync-pull", book.path)
    assert res["remote"]["percentage"] == 0.5 and res["linked"] == OTHER
    assert [r["path"].rsplit("/", 1)[1] for r in fake.calls("GET")] == [book.did, OTHER]


def test_pull_readest_without_an_alias_asks_once(cfg, capsys, fake, book):
    use_readest(cfg, capsys, fake)
    fake.missing_404 = True
    _, res, _ = run(capsys, "kosync-pull", book.path)
    assert res["remote"] is None and len(fake.calls("GET")) == 1


def test_open_prep_pull_readest_falls_back_to_the_alias(cfg, capsys, fake, book):
    use_readest(cfg, capsys, fake)
    set_alias(cfg, book.path, OTHER, book.did)
    fake.missing_404 = True
    record(fake, OTHER)
    r = kosync.OpenPull(cfg, book.path).finish()
    assert r["pull"]["remote"]["percentage"] == 0.5 and r["pull"]["linked"] == OTHER


def revoke(fake):
    fake.key = "00" * 16  # the server no longer knows our key


def test_a_readest_401_also_removes_readest_json(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    use_readest(cfg, capsys, fake)
    assert cfg.readest_path.exists()
    revoke(fake)
    run(capsys, "kosync-push", book.path)
    assert not cfg.readest_path.exists()


def test_a_busy_index_fails_the_source_switch_and_changes_nothing(cfg, capsys, fake, book, monkeypatch):
    login(cfg, capsys, fake)
    use_readest(cfg, capsys, fake)
    run(capsys, "kosync-push", book.path)
    before, row = cfg.kosync_path.read_text(), state_row(cfg)
    monkeypatch.setenv("KOKINDLE_LOCK_TIMEOUT", "0.1")
    with db.lock(cfg):
        with pytest.raises(kosync.IndexerError, match="busy, try again"):
            kosync.set_source(cfg, "custom")
    assert cfg.kosync_path.read_text() == before and state_row(cfg) == row and cfg.kosync_custom_path.exists()


def test_a_readest_401_on_pull_also_removes_readest_json(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    use_readest(cfg, capsys, fake)
    revoke(fake)
    code, res, _ = run(capsys, "kosync-pull", "--", book.path)
    assert res["ok"] is False and not cfg.readest_path.exists()
    assert json.loads(cfg.kosync_path.read_text())["source"] == "custom"


def test_a_readest_401_on_open_prep_also_removes_readest_json(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    use_readest(cfg, capsys, fake)
    revoke(fake)
    run(capsys, "open-prep", "--sync", "--", book.path)
    assert not cfg.readest_path.exists()


def test_push_readest_401_switches_back_and_says_so(cfg, capsys, fake, book):
    old = login(cfg, capsys, fake)
    use_readest(cfg, capsys, fake)
    revoke(fake)
    code, res, _ = run(capsys, "kosync-push", book.path)
    assert res == {"ok": False, "error": "Sign in to Readest again"}
    assert json.loads(cfg.kosync_path.read_text()) == {**old, "source": "custom"}
    assert not cfg.kosync_custom_path.exists()


def test_pull_readest_401_switches_back(cfg, capsys, fake, book):
    use_readest(cfg, capsys, fake)
    revoke(fake)
    _, res, _ = run(capsys, "kosync-pull", book.path)
    assert res["ok"] is False and res["error"] == "Sign in to Readest again"
    assert not cfg.kosync_path.exists()  # no custom login saved: sync off


def test_open_pull_readest_401_switches_back(cfg, capsys, fake, book):
    use_readest(cfg, capsys, fake)
    revoke(fake)
    r = kosync.OpenPull(cfg, book.path).finish()
    assert r["pull_error"] == "Sign in to Readest again" and not cfg.kosync_path.exists()


def test_status_test_readest_401_switches_back(cfg, capsys, fake):
    use_readest(cfg, capsys, fake)
    revoke(fake)
    _, res, _ = run(capsys, "kosync-status", "--test")
    assert res["error"] == "Sign in to Readest again" and not cfg.kosync_path.exists()


def test_refresh_does_not_keep_hitting_a_revoked_readest_key(cfg, capsys, fake, book):
    use_readest(cfg, capsys, fake)
    fake.put_status = 500
    run(capsys, "kosync-push", book.path)
    fake.put_status = 200
    revoke(fake)
    n = len(fake.requests)
    do_refresh(cfg)
    assert len(fake.requests) == n + 1 and not cfg.kosync_path.exists()
    do_refresh(cfg)
    assert len(fake.requests) == n + 1


def test_a_custom_401_is_still_a_wrong_password(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    revoke(fake)
    _, res, _ = run(capsys, "kosync-push", book.path)
    assert res["error"] == "Wrong username or password" and json.loads(cfg.kosync_path.read_text())["enabled"] is True


def switch_mid_flight(monkeypatch, cfg, then_fail):
    orig = kosync._put

    def put(s, plan):
        out = orig(s, plan)
        kosync.set_source(cfg, "custom")
        if then_fail:
            raise kosync._Unreachable
        return out
    monkeypatch.setattr(kosync, "_put", put)


@pytest.mark.parametrize("then_fail", [False, True])
def test_a_push_in_flight_across_a_switch_records_nothing(cfg, capsys, fake, book, monkeypatch, then_fail):
    login(cfg, capsys, fake)
    use_readest(cfg, capsys, fake)
    switch_mid_flight(monkeypatch, cfg, then_fail)
    _, res, _ = run(capsys, "kosync-push", book.path)
    assert res.get("pushed") is not True and res.get("queued") is not True
    assert state_row(cfg) is None or state_row(cfg) == (None, None, 0)


def test_login_while_on_readest_drops_the_parked_login_and_keeps_aliases(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    use_readest(cfg, capsys, fake)
    set_alias(cfg, book.path, OTHER, book.did)
    other = Fake()
    try:
        code, res, _ = run(capsys, "kosync-login", "--", other.url, "ayo", KEY)
        assert code == 0 and res["ok"] is True
    finally:
        other.server.shutdown()
        other.server.server_close()
    assert not cfg.kosync_custom_path.exists()
    assert "source" not in json.loads(cfg.kosync_path.read_text())
    c = db.open_db(cfg)
    try:
        assert tuple(c.execute("select alias, alias_of from kosync_state").fetchone()) == (OTHER, book.did)
    finally:
        c.close()
