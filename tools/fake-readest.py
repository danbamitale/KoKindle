#!/usr/bin/env python3
"""Dev-only fake of Readest's device API, for the KoKindle 7b.1 emulator end-to-end check. Stdlib only.

    python3 tools/fake-readest.py --port 8765 --books 25 [--dir <scratch dir>]

Test hooks: POST /approve (approve the pending sign-in code), POST /revoke-all (invalidate every key),
POST /quota-full (the next uploads answer 403 "quota"). Highlights and reading time (device key): PUT/GET
/api/crosspoint/api/v1/clippings/<doc> and POST /api/crosspoint/sessions are stored and logged to stderr. Uploads: a code approved for {"grant": "session"} yields a
session, which /api/storage/* and /api/sync accept; /auth/v1/token?grant_type=refresh_token rotates it.
Point KoKindle at http://<host>:<port> (KOKINDLE_READEST_URL). Not for production: no TLS, no persistence."""
import argparse
import hashlib
import json
import re
import secrets
import sys
import tempfile
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "extension/kokindle/indexer"))
from kokindle_index.kosync_id import partial_md5  # noqa: E402

CONTAINER = ('<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
             '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
             '</rootfiles></container>')


def make_epub(path: Path, title: str, author: str | None) -> None:
    uid = f"urn:fake-readest:{title}"
    creator = f"<dc:creator>{author}</dc:creator>" if author else ""
    opf = ('<?xml version="1.0" encoding="utf-8"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0" '
           'unique-identifier="uid"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
           f'<dc:identifier id="uid">{uid}</dc:identifier><dc:title>{title}</dc:title>{creator}'
           '<dc:language>en</dc:language></metadata><manifest>'
           '<item id="c0" href="ch1.xhtml" media-type="application/xhtml+xml"/></manifest>'
           '<spine><itemref idref="c0"/></spine></package>')
    paras = "".join(f"<p>{title}, paragraph {i}. The quick brown fox jumps over the lazy dog.</p>" for i in range(1, 31))
    ch = ('<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml"><head>'
          f'<title>{title}</title></head><body><h1>{title}</h1>{paras}</body></html>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip")  # first, stored
        z.writestr("META-INF/container.xml", CONTAINER)
        z.writestr("OEBPS/content.opf", opf)
        z.writestr("OEBPS/ch1.xhtml", ch)


class State:
    def __init__(self, directory: Path, count: int):
        self.lock = threading.Lock()
        self.keys: dict[str, str] = {}  # key -> id
        self.pending: dict | None = None  # {device_code, approved, issued}
        self.progress: dict[str, dict] = {}
        self.books = []
        self.files: dict[str, Path] = {}
        self.dir = directory
        self.sessions: set[str] = set()  # access tokens
        self.refresh_tokens: set[str] = set()
        self.session_ttl = 3600
        self.quota_full = False
        self.objects: dict[str, bytes] = {}  # file key -> PUT body
        self.synced: list[dict] = []  # book records posted to /api/sync
        self.clippings: dict[str, dict[str, dict]] = {}  # document -> id -> item
        self.reading_sessions: list[dict] = []  # bodies posted to /api/crosspoint/sessions
        directory.mkdir(parents=True, exist_ok=True)
        for n in range(1, count + 1):
            title = f"Fake Book {n:02d}"
            author = None if n == 3 else ("Author A" if n % 2 else "Author B")
            p = directory / f"fake-book-{n:02d}.epub"
            make_epub(p, title, author)
            bid = partial_md5(p)
            self.books.append({"id": bid, "title": title, "author": author})
            self.files[bid] = p

    def new_session(self) -> dict:
        """Caller holds the lock."""
        access, refresh = "sess-" + secrets.token_hex(24), "refresh-" + secrets.token_hex(16)
        self.sessions.add(access)
        self.refresh_tokens.add(refresh)
        return {"access_token": access, "refresh_token": refresh, "token_type": "bearer",
                "expires_in": self.session_ttl, "expires_at": int(time.time()) + self.session_ttl}

    def add_uploaded(self, rec: dict) -> None:
        """A synced book whose bytes were PUT shows in the device list, as on the real server."""
        h = rec.get("hash")
        data = self.objects.get(f"Readest/Books/{h}/{h}.epub")
        if not isinstance(h, str) or data is None:
            return
        with self.lock:
            self.synced.append(rec)
            if h not in self.files:
                p = self.dir / f"uploaded-{h}.epub"
                p.write_bytes(data)
                self.files[h] = p
                self.books.append({"id": h, "title": rec.get("title") or "", "author": rec.get("author") or None})

    def valid_key(self, key: str) -> bool:
        return key in self.keys

    def valid_md5(self, h: str) -> bool:
        return any(hashlib.md5(k.encode()).hexdigest() == h for k in self.keys)


DOC = re.compile(r"[A-Za-z0-9_-]{1,64}")
ITEM_ID = re.compile(r"[!-~]{1,64}")


def is_uint(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def valid_clipping(i) -> bool:
    """Readest's item rules: id, text up to 4096 bytes, a spine, offsets both or neither with start < end."""
    if not isinstance(i, dict) or not (isinstance(i.get("id"), str) and ITEM_ID.fullmatch(i["id"])):
        return False
    t = i.get("text")
    offs = [i.get("start_offset"), i.get("end_offset")]
    return (isinstance(t, str) and 0 < len(t.encode()) <= 4096 and is_uint(i.get("spine")) and i["spine"] <= 0xFFFF
            and (offs == [None, None] or (all(is_uint(o) for o in offs) and offs[0] < offs[1])))


def make_handler(st: State):
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def _send(self, status, body, ctype="application/json"):
            raw = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            try:
                self.wfile.write(raw)
            except OSError:
                pass

        def _bearer(self):
            a = self.headers.get("Authorization") or ""
            return a[7:] if a.startswith("Bearer ") and st.valid_key(a[7:]) else None

        def _handle(self):
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(n) if n else b""
            try:
                body = json.loads(raw) if raw else None
            except ValueError:
                body = None
            u = urlsplit(self.path)
            path, qs = u.path, parse_qs(u.query)
            auth = "yes" if self.headers.get("Authorization") or self.headers.get("x-auth-key") else "no"
            print(f"{self.command} {self.path} auth={auth}" +
                  (f" body={json.dumps(body)}" if self.command == "PUT" else ""), flush=True)
            host = self.headers.get("Host") or "localhost"
            m = self.command
            if m == "POST" and path == "/api/auth/device/code":
                with st.lock:
                    st.pending = {"device_code": secrets.token_hex(16), "approved": False, "issued": False}
                    dc = st.pending["device_code"]
                return self._send(200, {"device_code": dc, "user_code": "BCDF-GHJK",
                                        "verification_uri": f"http://{host}/link",
                                        "verification_uri_complete": f"http://{host}/link?user_code=BCDF-GHJK",
                                        "expires_in": 600, "interval": 5})
            if m == "POST" and path == "/api/auth/device/token":
                dc = body.get("device_code") if isinstance(body, dict) else None
                with st.lock:
                    p = st.pending
                    if p is None or p["device_code"] != dc or p["issued"]:
                        return self._send(400, {"error": "expired_token"})
                    if not p["approved"]:
                        return self._send(400, {"error": "authorization_pending"})
                    p["issued"] = True
                    if isinstance(body, dict) and body.get("grant") == "session":
                        return self._send(200, {**st.new_session(), "user": {"id": "fake-user"}})
                    key, kid = secrets.token_hex(24), secrets.token_hex(8)
                    st.keys[key] = kid
                return self._send(200, {"access_token": key, "token_type": "bearer", "id": kid,
                                        "username": "test@example"})
            if m == "POST" and path == "/approve":
                with st.lock:
                    if st.pending:
                        st.pending["approved"] = True
                return self._send(200, {"approved": st.pending is not None})
            if m == "POST" and path == "/revoke-all":
                with st.lock:
                    st.keys.clear()
                return self._send(200, {})
            if m == "POST" and path == "/quota-full":
                st.quota_full = True
                return self._send(200, {})
            if m == "POST" and path == "/auth/v1/token" and qs.get("grant_type") == ["refresh_token"]:
                if not self.headers.get("apikey"):
                    return self._send(401, {"message": "No API key found in request"})
                with st.lock:
                    old = body.get("refresh_token") if isinstance(body, dict) else None
                    if old not in st.refresh_tokens:
                        return self._send(400, {"error": "invalid_grant", "error_description": "Invalid Refresh Token"})
                    st.refresh_tokens.discard(old)
                    return self._send(200, st.new_session())
            if m == "PUT" and path.startswith("/obj-upload/"):
                with st.lock:
                    st.objects[unquote(path[len("/obj-upload/"):])] = raw
                return self._send(200, {})
            if path in ("/api/storage/list", "/api/storage/upload", "/api/sync"):
                a = self.headers.get("Authorization") or ""
                if a[7:] not in st.sessions:
                    return self._send(401, {"error": "Not authenticated"})
                if m == "GET" and path == "/api/storage/list":
                    h = qs.get("bookHash", [""])[0]
                    key = f"Readest/Books/{h}/{h}.epub"
                    return self._send(200, {"files": [{"file_key": "fake-account-id/" + key, "book_hash": h, "file_size": len(st.objects[key])}]
                                            if key in st.objects else []})
                if m == "POST" and path == "/api/storage/upload" and isinstance(body, dict) \
                        and isinstance(body.get("fileName"), str):
                    if st.quota_full:
                        return self._send(403, {"error": "Insufficient storage quota"})
                    name = body["fileName"]
                    return self._send(200, {"uploadUrl": f"http://{host}/obj-upload/{name}?sig=fake", "fileKey": name,
                                            "usage": 0, "quota": 1 << 30})
                if m == "POST" and path == "/api/sync" and isinstance(body, dict):
                    records = [r for r in body.get("books") or [] if isinstance(r, dict)]
                    for r in records:
                        st.add_uploaded(r)
                    return self._send(200, {"books": records})
            if m == "GET" and path.startswith("/obj/") and path.endswith(".epub"):
                f = st.files.get(unquote(path[5:-5]))
                if f is None:
                    return self._send(404, {"message": "Not found"})
                return self._send(200, f.read_bytes(), "application/epub+zip")
            if path.startswith("/api/crosspoint/users/auth") and m == "GET":
                ok = st.valid_md5(self.headers.get("x-auth-key") or "")
                return self._send(200, {"authorized": "OK"}) if ok else self._send(401, {"message": "Unauthorized"})
            if path.startswith("/api/crosspoint/syncs/progress"):
                if not st.valid_md5(self.headers.get("x-auth-key") or ""):
                    return self._send(401, {"message": "Unauthorized"})
                if m == "PUT" and path == "/api/crosspoint/syncs/progress" and isinstance(body, dict) \
                        and isinstance(body.get("document"), str):
                    ts = int(time.time())
                    with st.lock:
                        st.progress[body["document"]] = {**{k: body.get(k) for k in ("document", "progress", "percentage",
                                                                                     "metadata")}, "timestamp": ts}
                    return self._send(200, {"document": body["document"], "timestamp": ts})
                if m == "GET" and path.startswith("/api/crosspoint/syncs/progress/"):
                    doc = unquote(path.rsplit("/", 1)[1])
                    e = st.progress.get(doc)
                    if e is None:
                        return self._send(404, {"message": "Not found"})
                    return self._send(200, {"document": doc, "progress": e["progress"], "percentage": e["percentage"],
                                            "device": "Readest", "device_id": "readest", "timestamp": e["timestamp"]})
                return self._send(404, {"message": "Not found"})
            if path.startswith("/api/crosspoint/"):
                key = self._bearer()
                if key is None:
                    return self._send(401, {"message": "Unauthorized"})
                if m == "DELETE" and path.startswith("/api/crosspoint/keys/"):
                    kid = unquote(path.rsplit("/", 1)[1])
                    with st.lock:
                        for k in [k for k, v in st.keys.items() if v == kid]:
                            del st.keys[k]
                    return self._send(200, {})
                if path.startswith("/api/crosspoint/api/v1/clippings/") and m in ("PUT", "GET"):
                    doc = unquote(path.rsplit("/", 1)[1])
                    if not DOC.fullmatch(doc):
                        return self._send(400, {"message": "Invalid document"})
                    if m == "GET":
                        items = list(st.clippings.get(doc, {}).values())
                        return self._send(200, {"document": doc, "sync_version": 2, "cursor": len(items),
                                                "more": False, "items": items})
                    items = body.get("items") if isinstance(body, dict) else None
                    if not (isinstance(items, list) and 1 <= len(items) <= 50 and all(valid_clipping(i) for i in items)):
                        return self._send(400, {"message": "Invalid clippings"})
                    with st.lock:
                        for i in items:
                            st.clippings.setdefault(doc, {}).setdefault(i["id"], i)  # a repeated id is ignored
                    print(f"fake-readest: clippings {doc}: {[i['id'] for i in items]}", file=sys.stderr, flush=True)
                    return self._send(200, {"until": int(time.time()), "accepted": len(items)})
                if m == "POST" and path == "/api/crosspoint/sessions":
                    if not (isinstance(body, dict) and isinstance(body.get("document"), str)
                            and all(is_uint(body.get(k)) for k in ("start_time", "duration", "start_bp", "end_bp"))):
                        return self._send(400, {"message": "Invalid session"})
                    with st.lock:
                        st.reading_sessions.append(body)
                    print(f"fake-readest: session {body}", file=sys.stderr, flush=True)
                    return self._send(200, {"pages": abs(body["end_bp"] - body["start_bp"]) // 100})
                if m == "GET" and path == "/api/crosspoint/books":
                    try:
                        page = max(1, int(qs.get("page", ["1"])[0]))
                        per = max(1, int(qs.get("per_page", ["20"])[0]))
                    except ValueError:
                        return self._send(400, {"message": "Bad request"})
                    q = (qs.get("q", [""])[0]).lower()
                    rows = [b for b in st.books if not q or q in b["title"].lower() or q in (b["author"] or "").lower()]
                    items = [{**b, "url": f"http://{host}/api/crosspoint/books/{b['id']}"}
                             for b in rows[(page - 1) * per:page * per + 1]]
                    return self._send(200, {"items": items})
                if m == "GET" and path.startswith("/api/crosspoint/books/"):
                    h = unquote(path.rsplit("/", 1)[1])
                    if h not in st.files:
                        return self._send(404, {"message": "Not found"})
                    return self._send(200, {"downloadUrl": f"http://{host}/obj/{h}.epub"})
            return self._send(404, {"message": "Not found"})

        do_GET = do_POST = do_PUT = do_DELETE = _handle

    return H


def serve(port: int, count: int, directory: Path) -> ThreadingHTTPServer:
    st = State(directory, count)
    srv = ThreadingHTTPServer(("0.0.0.0", port), make_handler(st))
    srv.daemon_threads = True
    srv.state = st
    return srv


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--books", type=int, default=25)
    ap.add_argument("--dir", type=Path, default=None)
    a = ap.parse_args(argv)
    directory = a.dir or Path(tempfile.mkdtemp(prefix="fake-readest-"))
    srv = serve(a.port, a.books, directory)
    print(f"books in {directory}:")
    for b in srv.state.books:
        print(f"  {b['id']}  {b['title']}")
    print(f"listening on 0.0.0.0:{srv.server_address[1]}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
