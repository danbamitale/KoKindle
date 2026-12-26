import hashlib
import http.client
import importlib.util
import json
import threading
from pathlib import Path

import pytest

from kokindle_index.kosync_id import partial_md5

SPEC = importlib.util.spec_from_file_location("fake_readest", Path(__file__).resolve().parents[2] / "tools/fake-readest.py")
fake_readest = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(fake_readest)


@pytest.fixture
def server(tmp_path):
    srv = fake_readest.serve(0, 25, tmp_path / "books")
    threading.Thread(target=lambda: srv.serve_forever(poll_interval=0.01), daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def call(srv, method, path, body=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=5)
    h = dict(headers or {})
    data = None
    if body is not None:
        data = json.dumps(body)
        h["Content-Type"] = "application/json"
    c.request(method, path, data, h)
    r = c.getresponse()
    raw = r.read()
    c.close()
    return r.status, (json.loads(raw) if r.getheader("Content-Type") == "application/json" else raw)


def test_flow(server, capsys):
    s, d = call(server, "POST", "/api/auth/device/code", {})
    assert s == 200 and d["user_code"] == "BCDF-GHJK" and d["expires_in"] == 600
    dc = {"device_code": d["device_code"]}
    assert call(server, "POST", "/api/auth/device/token", dc) == (400, {"error": "authorization_pending"})
    assert call(server, "POST", "/approve")[0] == 200
    s, tok = call(server, "POST", "/api/auth/device/token", dc)
    assert s == 200 and len(tok["access_token"]) == 48 and tok["token_type"] == "bearer"
    assert call(server, "POST", "/api/auth/device/token", dc) == (400, {"error": "expired_token"})
    bearer = {"Authorization": f"Bearer {tok['access_token']}"}

    assert call(server, "GET", "/api/crosspoint/books")[0] == 401
    s, d = call(server, "GET", "/api/crosspoint/books?page=1&per_page=20", headers=bearer)
    assert s == 200 and len(d["items"]) == 21
    s, d2 = call(server, "GET", "/api/crosspoint/books?page=2&per_page=20", headers=bearer)
    assert len(d2["items"]) == 5
    assert d["items"][2]["author"] is None and d["items"][0]["title"] == "Fake Book 01"
    s, d3 = call(server, "GET", "/api/crosspoint/books?q=book%2003", headers=bearer)
    assert [i["title"] for i in d3["items"]] == ["Fake Book 03"]

    book = d["items"][0]
    s, link = call(server, "GET", f"/api/crosspoint/books/{book['id']}", headers=bearer)
    assert s == 200
    path = link["downloadUrl"].split("127.0.0.1:%d" % server.server_address[1])[1]
    s, data = call(server, "GET", path)
    assert s == 200
    f = Path(server.state.files[book["id"]].parent) / "dl.epub"
    f.write_bytes(data)
    assert partial_md5(f) == book["id"]
    assert len({b["id"] for b in server.state.books}) == 25

    kos = {"x-auth-key": hashlib.md5(tok["access_token"].encode()).hexdigest()}
    assert call(server, "GET", "/api/crosspoint/users/auth", headers=kos) == (200, {"authorized": "OK"})
    assert call(server, "GET", "/api/crosspoint/syncs/progress/abc", headers=kos)[0] == 404
    s, put = call(server, "PUT", "/api/crosspoint/syncs/progress",
                  {"document": "abc", "progress": "p", "percentage": 0.5}, kos)
    assert s == 200 and put["document"] == "abc"
    s, got = call(server, "GET", "/api/crosspoint/syncs/progress/abc", headers=kos)
    assert got["percentage"] == 0.5 and got["device"] == "Readest"

    assert call(server, "DELETE", f"/api/crosspoint/keys/{tok['id']}", headers=bearer) == (200, {})
    assert call(server, "GET", "/api/crosspoint/books", headers=bearer)[0] == 401
    out = capsys.readouterr().out
    assert tok["access_token"] not in out and "auth=yes" in out


def call_raw(srv, method, path, data: bytes, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=5)
    c.request(method, path, data, {**(headers or {}), "Content-Length": str(len(data))})
    r = c.getresponse()
    r.read()
    c.close()
    return r.status


def session_grant(srv):
    s, d = call(srv, "POST", "/api/auth/device/code", {})
    call(srv, "POST", "/approve")
    s, tok = call(srv, "POST", "/api/auth/device/token", {"device_code": d["device_code"], "grant": "session"})
    assert s == 200
    return tok


def test_session_grant_and_refresh(server):
    tok = session_grant(server)
    assert {"access_token", "refresh_token", "expires_at", "expires_in", "token_type", "user"} <= set(tok)
    assert "id" not in tok
    refresh = "/auth/v1/token?grant_type=refresh_token"
    assert call(server, "POST", refresh, {"refresh_token": tok["refresh_token"]})[0] == 401  # no apikey
    s, new = call(server, "POST", refresh, {"refresh_token": tok["refresh_token"]}, {"apikey": "k"})
    assert s == 200 and new["access_token"] != tok["access_token"] and new["refresh_token"] != tok["refresh_token"]
    assert call(server, "POST", refresh, {"refresh_token": tok["refresh_token"]}, {"apikey": "k"})[0] == 400


def test_upload_flow_round_trips_into_the_device_list(server, tmp_path):
    tok = session_grant(server)
    bearer = {"Authorization": f"Bearer {tok['access_token']}"}
    book = tmp_path / "new.epub"
    fake_readest.make_epub(book, "Uploaded Book", "Ann")
    h, data = partial_md5(book), book.read_bytes()
    assert call(server, "GET", f"/api/storage/list?bookHash={h}")[0] == 401
    assert call(server, "GET", f"/api/storage/list?bookHash={h}", headers=bearer) == (200, {"files": []})
    key = f"Readest/Books/{h}/{h}.epub"
    s, up = call(server, "POST", "/api/storage/upload", {"fileName": key, "fileSize": len(data), "bookHash": h}, bearer)
    assert s == 200 and up["fileKey"] == key and {"uploadUrl", "usage", "quota"} <= set(up)
    assert call_raw(server, "PUT", up["uploadUrl"].split(f":{server.server_address[1]}")[1], data) == 200
    rec = {"hash": h, "bookHash": h, "format": "EPUB", "title": "Uploaded Book", "author": "Ann"}
    s, synced = call(server, "POST", "/api/sync", {"books": [rec], "notes": [], "configs": []}, bearer)
    assert s == 200 and synced["books"] == [rec] and server.state.synced == [rec]
    s, lst = call(server, "GET", f"/api/storage/list?bookHash={h}", headers=bearer)
    assert [f["file_key"] for f in lst["files"]] == ["fake-account-id/" + key]  # real keys carry the account id (K10)

    s, d = call(server, "POST", "/api/auth/device/code", {})
    call(server, "POST", "/approve")
    s, dev = call(server, "POST", "/api/auth/device/token", {"device_code": d["device_code"]})
    dbearer = {"Authorization": f"Bearer {dev['access_token']}"}
    s, books = call(server, "GET", "/api/crosspoint/books?page=2&per_page=20", headers=dbearer)
    assert h in {b["id"] for b in books["items"]}
    s, link = call(server, "GET", f"/api/crosspoint/books/{h}", headers=dbearer)
    s, got = call(server, "GET", link["downloadUrl"].split(f":{server.server_address[1]}")[1])
    assert s == 200 and got == data
    assert call(server, "GET", f"/api/storage/list?bookHash={h}", headers=dbearer)[0] == 401  # a device key is not a session


def test_quota_full_hook(server):
    tok = session_grant(server)
    bearer = {"Authorization": f"Bearer {tok['access_token']}"}
    body = {"fileName": "Readest/Books/h/h.epub", "fileSize": 1, "bookHash": "h"}
    assert call(server, "POST", "/api/storage/upload", body, bearer)[0] == 200
    assert call(server, "POST", "/quota-full")[0] == 200
    s, d = call(server, "POST", "/api/storage/upload", body, bearer)
    assert s == 403 and "quota" in d["error"].lower()


def device_key(srv):
    s, d = call(srv, "POST", "/api/auth/device/code", {})
    call(srv, "POST", "/approve")
    s, tok = call(srv, "POST", "/api/auth/device/token", {"device_code": d["device_code"]})
    return {"Authorization": f"Bearer {tok['access_token']}"}


def test_clippings_and_sessions(server):
    url = "/api/crosspoint/api/v1/clippings/abc123"
    item = {"id": "kk-1", "text": "some words", "spine": 1, "created_at": 5, "start_offset": 3, "end_offset": 13}
    assert call(server, "PUT", url, {"items": [item]})[0] == 401
    assert call(server, "POST", "/api/crosspoint/sessions", {})[0] == 401
    bearer = device_key(server)
    s, d = call(server, "PUT", url, {"items": [item, {"id": "kk-2", "text": "more", "spine": 0}]}, bearer)
    assert s == 200 and d["accepted"] == 2
    assert call(server, "PUT", url, {"items": [{**item, "text": "other"}]}, bearer)[0] == 200  # a repeated id is kept
    s, d = call(server, "GET", url, headers=bearer)
    assert s == 200 and [i["id"] for i in d["items"]] == ["kk-1", "kk-2"] and d["items"][0]["text"] == "some words"
    for bad in ({"items": []}, {"items": [{"id": "has space", "text": "x", "spine": 0}]},
                {"items": [{"id": "k", "text": "", "spine": 0}]}, {"items": [{"id": "k", "text": "x" * 4097, "spine": 0}]},
                {"items": [{"id": "k", "text": "x", "spine": 0, "start_offset": 5}]},
                {"items": [{"id": "k", "text": "x", "spine": 0, "start_offset": 5, "end_offset": 5}]}):
        assert call(server, "PUT", url, bad, bearer)[0] == 400
    assert call(server, "PUT", "/api/crosspoint/api/v1/clippings/bad%20doc", {"items": [item]}, bearer)[0] == 400
    body = {"document": "abc123", "start_time": 100, "duration": 600, "start_bp": 1000, "end_bp": 1500}
    assert call(server, "POST", "/api/crosspoint/sessions", body, bearer) == (200, {"pages": 5})
    assert call(server, "POST", "/api/crosspoint/sessions", {**body, "duration": "x"}, bearer)[0] == 400
    assert server.state.reading_sessions == [body]
