"""Kindle highlights on a converted EPUB, as Readest clippings.

The stock reader keeps them in <annotations_root>/<account>/ksdk_annotation_v1.db (nonsyncable_annotations,
dataset 1, book_id kokindle-<cid>-...), as KF8 text offsets with the end inclusive and no text
(docs/findings/positions-and-sync.md). The text comes from our converted copy; the anchor (spine, code-point
offsets over the section's <body> character data) is Readest's crosspoint form, best effort. The reader's files are
opened read-only."""
import hashlib
import html
import json
import re
import sqlite3
import unicodedata
import zipfile
import zlib
from html.parser import HTMLParser
from pathlib import Path

from . import epub, kosync, mobi_posmap, posmap
from .config import Config, IndexerError
from .mobi_html import _decode as _decode_markup

MAX_TEXT_BYTES = 4096
_KINDS = ("HIGHLIGHT", "UNDERLINE")
_FRAG = re.compile(r"DocFragment\[(\d+)\]")
_SKIPPED = frozenset(("head", "style", "script", "title", "rp"))
_HEAD = re.compile(r"<(head|style|script|title)\b.*?</\1\s*>", re.I | re.S)
_BREAK = re.compile(r"</?(?:p|div|br|hr|h[1-6]|li|ul|ol|dl|dt|dd|tr|td|th|table|blockquote|section|article|aside|"
                    r"header|footer|pre|figure|figcaption)\b[^>]*>", re.I)
_TAG = re.compile(r"<[^>]*>")
_PARTIAL_TAG = re.compile(r"<[^>]*$")
_ENTITY_BEFORE = re.compile(rb"&[#A-Za-z0-9]{0,31}$")
_ENTITY_REST = re.compile(rb"[#A-Za-z0-9]{0,31};")
_CDATA = re.compile(r"<!\[CDATA\[(.*?)\]\]>", re.S)
_GAP = re.compile(r"[\s­]")
_ANCHOR_ERRORS = (OSError, IndexerError, ValueError, KeyError, zipfile.BadZipFile, zlib.error, NotImplementedError,
                  EOFError)


# ---- the reader's store -----------------------------------------------------------------------------------------

def _position(v) -> int | None:
    try:
        if isinstance(v, (str, bytes)):
            v = json.loads(v)
        if isinstance(v, dict):
            v = v.get("shortPosition")
    except ValueError:
        return None
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def find(cfg: Config, cid: str) -> list[dict]:
    """This book's highlights from every account's store, by position: {start, end, created_ms}."""
    prefix = f"kokindle-{cid}-"
    found: dict[tuple[int, int], int] = {}
    try:
        stores = sorted(cfg.annotations_root.glob("*/ksdk_annotation_v1.db"))
    except OSError:
        return []
    for f in stores:
        try:
            conn = sqlite3.connect(f"{f.absolute().as_uri()}?mode=ro", uri=True, timeout=2)
        except sqlite3.Error:
            continue
        try:
            rows = conn.execute("select start_position, end_position, created_time, serialized_payload "
                                "from nonsyncable_annotations where dataset = 1 and substr(book_id, 1, ?) = ?",
                                (len(prefix), prefix)).fetchall()
        except sqlite3.Error:
            continue
        finally:
            conn.close()
        for start, end, created, payload in rows:
            try:
                kind = json.loads(payload).get("type")
            except (ValueError, AttributeError, TypeError):
                continue
            start, end = _position(start), _position(end)
            if kind in _KINDS and start is not None and end is not None and end >= start:
                found.setdefault((start, end), created if isinstance(created, int) and created > 0 else 0)
    return [{"start": s, "end": e, "created_ms": ms} for (s, e), ms in sorted(found.items())]


# ---- text -------------------------------------------------------------------------------------------------------

def _slice(data: bytes, start: int, end: int) -> str:
    """The visible text of data[start..end], end inclusive. A range that begins or ends inside a tag or a UTF-8
    character is widened or trimmed to whole ones."""
    if start < 0 or end < start or start >= len(data):
        return ""
    stop = min(end + 1, len(data))
    if data.rfind(b"<", 0, start) > data.rfind(b">", 0, start):
        start = data.find(b">", start) + 1
        if start == 0:
            return ""
    inside = _ENTITY_BEFORE.search(data, max(0, start - 32), start)
    if inside and _ENTITY_REST.match(data, start):
        start = inside.start()
    inside = _ENTITY_BEFORE.search(data, max(0, stop - 32), stop)
    if inside and (rest := _ENTITY_REST.match(data, stop)):
        stop = rest.end()
    while start > 0 and data[start] & 0xC0 == 0x80:
        start -= 1
    while stop < len(data) and data[stop] & 0xC0 == 0x80:
        stop += 1
    s = data[start:stop].decode("utf-8", "replace")
    s = _BREAK.sub(" ", _HEAD.sub(" ", s))
    s = _TAG.sub("", _PARTIAL_TAG.sub("", s))
    return " ".join(html.unescape(s).split())


def text(azw3: Path, start: int, end: int) -> str:
    return _slice(mobi_posmap.decode_text(azw3, kf8=True), start, end)


def clip_text(s: str) -> str:
    """At most 4096 UTF-8 bytes (Readest's limit), cut on a character boundary."""
    return s if len(s.encode("utf-8")) <= MAX_TEXT_BYTES else s.encode("utf-8")[:MAX_TEXT_BYTES].decode("utf-8", "ignore")


# ---- anchor -----------------------------------------------------------------------------------------------------

class _Body(HTMLParser):
    """The firmware's character data: everything inside <body>, whitespace included, outside _SKIPPED."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.in_body = False
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag == "body":
            self.in_body = True
        elif tag in _SKIPPED:
            self.skip += 1

    def handle_endtag(self, tag):
        if tag == "body":
            self.in_body = False
        elif tag in _SKIPPED:
            self.skip = max(0, self.skip - 1)

    def handle_data(self, data):
        if self.in_body and not self.skip:
            self.parts.append(data)


def _body_chars(markup: str) -> str:
    """CDATA is plain character data and a CRLF or lone CR is one LF, as an XML parser (the firmware's, foliate's)
    reads them."""
    markup = _CDATA.sub(lambda m: html.escape(m[1], quote=False), markup.replace("\r\n", "\n").replace("\r", "\n"))
    p = _Body()
    p.feed(markup)
    p.close()
    return "".join(p.parts)


def _estimate(pm: posmap.PosMap, n: int, start: int, size: int, data: bytes | None) -> int:
    """Where `start` falls in section n, counted in characters without whitespace (`size` is that count too): the text
    before it in the book text when `data` is given, else its share of the section's span (rough: the span includes
    the next file's skeleton)."""
    marks = [(off, int(m[1])) for off, xp in zip(pm.offsets, pm.xpointers) if (m := _FRAG.search(xp))]
    mine = [off for off, k in marks if k == n]
    if not mine:
        return 0
    lo = mine[0]
    if data is not None:
        return len(_GAP.sub("", _slice(data, lo, start - 1))) if start > lo else 0
    later = [off for off, k in marks if k > n]
    hi = later[0] if later else mine[-1] + (mine[-1] - lo) // max(len(mine) - 1, 1)
    return int(size * min(max((start - lo) / (hi - lo), 0.0), 1.0)) if hi > lo else 0


def _section(epub_path: Path, n: int, cache: dict | None) -> tuple[str, list[int]] | None:
    """(the section's characters without whitespace, each one's index in the section), or None when it cannot be
    read. `cache` keeps the answer per section for the caller's next highlight."""
    if cache is not None and n in cache:
        return cache[n]
    got = None
    try:
        with epub.open_epub(epub_path) as book:
            member = next((mb for mb, k in book.spine_numbers.items() if k == n), None)
            if member is not None:
                chars = _body_chars(_decode_markup(book.read(member)))
                at = [i for i, ch in enumerate(chars) if not _GAP.match(ch)]
                got = "".join(chars[i] for i in at), at
    except _ANCHOR_ERRORS:
        pass
    if cache is not None:
        cache[n] = got
    return got


def anchor(epub_path: Path, pm: posmap.PosMap, start: int, wanted: str, data: bytes | None = None,
           cache: dict | None = None) -> dict:
    """{spine} always; start_offset and end_offset too when `wanted` is found in that section, at the occurrence
    nearest the position estimated from the map (and the decoded book text `data`, when given). Readest compares
    without whitespace and soft hyphens. `cache`: one dict for all the highlights of a book, so a section is read once."""
    xp = pm.offset_to_xpointer(start)
    m = _FRAG.search(xp) if xp else None
    n = int(m[1]) if m else 1
    out = {"spine": max(n - 1, 0)}
    needle = _GAP.sub("", unicodedata.normalize("NFC", wanted))
    if not needle:
        return out
    got = _section(epub_path, n, cache)
    if got is None:
        return out
    squashed, at = got
    hits, i = [], squashed.find(needle)
    while i >= 0:
        hits.append(i)
        i = squashed.find(needle, i + 1)
    if not hits:
        return out
    want = _estimate(pm, n, start, len(squashed), data)
    best = min(hits, key=lambda h: abs(h - want))
    return {**out, "start_offset": at[best], "end_offset": at[best + len(needle) - 1] + 1}


# ---- items ------------------------------------------------------------------------------------------------------

def item_id(cid: str, start: int, end: int) -> str:
    return "kk-" + hashlib.sha1(f"{cid}:{start}:{end}".encode()).hexdigest()[:20]


def snapshot(cfg: Config, conn, path: str) -> dict:
    """What gather reads from the index: {cid, epub, rows, document}. The one part that needs the index lock; resolve
    needs none. IndexerError when the book is not in the index."""
    row = conn.execute("select path, content_id, ext, kosync_id from books where path = ?", (path,)).fetchone()
    if row is None:
        raise IndexerError("Book not found")
    if row["ext"] != "epub":
        return {"cid": row["content_id"], "epub": False}
    rows = dict(conn.execute("select item_id, sent_at from readest_highlights where path = ?", (path,)).fetchall())
    return {"cid": row["content_id"], "epub": True, "rows": rows, "document": kosync._kosync_id(cfg, conn, row)}


def resolve(cfg: Config, path: str, snap: dict) -> dict:
    """{document, total, sent, skipped, items} for the book at `path`: `items` are the clippings not yet recorded
    in readest_highlights, `skipped` the unsent highlights whose text could not be read. Reads the reader's store
    and the converted copy, never the index."""
    done = {"document": None, "total": 0, "sent": 0, "skipped": 0, "items": []}
    if not snap["epub"]:
        return done
    cid, rows = snap["cid"], snap["rows"]
    found = find(cfg, cid)
    fresh = [(h, item_id(cid, h["start"], h["end"])) for h in found]
    done["skipped"] = sum(1 for _, i in fresh if rows.get(i) == 0)  # rejected by Readest earlier
    fresh = [(h, i) for h, i in fresh if i not in rows]
    # What Readest holds counts to its cap, whether or not the highlight still exists here.
    done.update(document=snap["document"], total=len(found), sent=sum(1 for v in rows.values() if v > 0))
    if not fresh or not done["document"]:
        done["skipped"] += len(fresh) if not done["document"] else 0
        return done
    served, pm = kosync._served(cfg, cid)
    if served is None or served.suffix != ".azw3" or pm is None:
        done["skipped"] += len(fresh)
        return done
    try:
        data = mobi_posmap.decode_text(served, kf8=True)
    except (OSError, ValueError):
        done["skipped"] += len(fresh)
        return done
    sections: dict = {}
    for h, iid in fresh:
        words = clip_text(_slice(data, h["start"], h["end"]))
        if not words:
            done["skipped"] += 1
            continue
        a = anchor(cfg.documents / path, pm, h["start"], words, data, sections)
        done["items"].append({"id": iid, "text": words, "created_at": h["created_ms"] // 1000, **a})
    return done


def gather(cfg: Config, conn, path: str) -> dict:
    """snapshot, then resolve, for a caller that holds the connection throughout."""
    return resolve(cfg, path, snapshot(cfg, conn, path))


def items(cfg: Config, conn, path: str) -> list[dict]:
    return gather(cfg, conn, path)["items"]
