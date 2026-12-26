"""Position map of a sideloaded MOBI, built from the file itself: text offset <-> the XPointer KOReader sends for it.

The stock reader's `lpr` for such a book is a byte offset into the decoded text of its own records. The text is
decoded here (PalmDOC records only), and its HTML is walked with the CRe sibling-index rules that kf8_html pins
for EPUB, giving KOReader's MOBI form /html/body/body/<path>/text().<chars> (docs/findings/positions-and-sync.md).
HUFF/CDIC, DRM, KF8 and anything damaged give no map: callers fall back to the percentage."""
import re
import struct
from pathlib import Path

from . import posmap
from .kf8_html import _BLOCKS, _DROP_VOID, _Node, _Parser
from .mobi_html import _VOID
from .reader_state import _text_length

RULES = 1  # bump when the walk changes: cached maps with another value are rebuilt
_MAX_TEXT = 64 << 20
_ENCODINGS = {65001: "utf8", 1252: "cp1252"}
_NO_KF8 = 0xFFFFFFFF
_LEAVES = _VOID | _DROP_VOID
_RAW = {"script", "style"}
# A start tag of these ends an open <p> (HTML's implied end tag); the barriers stop the search for that <p>.
_P_CLOSERS = _BLOCKS | {"ul", "ol", "dl", "hr", "address", "aside", "header", "footer", "nav", "form", "center"}
_P_BARRIERS = _BLOCKS | {"body", "table", "tbody", "thead", "tr", "td", "th", "ul", "ol", "dl", "dt", "dd"}
_TOKEN = re.compile(rb"<!--.*?-->|<![^>]*>|<\?.*?\?>|<(/?)([A-Za-z][^\s/>]*)((?:\"[^\"]*\"|'[^']*'|[^>\"'])*)>", re.S)
_ENTITY = re.compile(rb"&(?:#[0-9]+|#[xX][0-9a-fA-F]+|[A-Za-z][A-Za-z0-9]*);")


class Unsupported(ValueError):
    """A MOBI whose text cannot be decoded here (HUFF/CDIC, DRM, KF8, an unknown encoding)."""


# ---- text records -----------------------------------------------------------------------------------------------

def palmdoc_decompress(data: bytes) -> bytes:
    out, i, n = bytearray(), 0, len(data)
    while i < n:
        c = data[i]
        i += 1
        if c == 0 or 0x09 <= c <= 0x7F:
            out.append(c)
        elif c <= 8:
            if i + c > n:
                raise ValueError("truncated literal run")
            out += data[i:i + c]
            i += c
        elif c >= 0xC0:
            out += bytes((0x20, c ^ 0x80))
        else:
            if i >= n:
                raise ValueError("truncated reference")
            c = c << 8 | data[i]
            i += 1
            dist, length = c >> 3 & 0x7FF, (c & 7) + 3
            if not 0 < dist <= len(out):
                raise ValueError("reference before the start of the text")
            for _ in range(length):
                out.append(out[-dist])
        if len(out) > _MAX_TEXT:
            raise ValueError("text too long")
    return bytes(out)


def _strip_trailing(rec: bytes, flags: int) -> bytes:
    """Drops the trailing entries of a text record: one per set bit above 0 (a backward varint holding the entry's
    size, itself included; the lowest bit is outermost), then the multibyte overflow (bit 0)."""
    end = len(rec)
    for bit in range(1, 16):
        if flags >> bit & 1:
            size, shift, i = 0, 0, end
            while True:
                i -= 1
                if i < 0:
                    raise ValueError("trailing entry outside the record")
                size |= (rec[i] & 0x7F) << shift
                shift += 7
                if rec[i] & 0x80 or shift >= 28:
                    break
            if not 0 < size <= end:
                raise ValueError("bad trailing entry size")
            end -= size
    if flags & 1:
        if end < 1:
            raise ValueError("no multibyte entry")
        end -= (rec[end - 1] & 3) + 1
        if end < 0:
            raise ValueError("bad multibyte entry")
    return rec[:end]


def _exth_kf8_boundary(r0: bytes, hdr_len: int) -> int | None:
    if not struct.unpack_from(">I", r0, 0x80)[0] & 0x40:
        return None
    e = 16 + hdr_len
    if r0[e:e + 4] != b"EXTH":
        return None
    count, p = struct.unpack_from(">I", r0, e + 8)[0], e + 12
    for _ in range(count):
        if p + 8 > len(r0):
            break
        t, ln = struct.unpack_from(">II", r0, p)
        if ln < 8:
            break
        if t == 121 and ln == 12:
            return struct.unpack_from(">I", r0, p + 8)[0]
        p += ln
    return None


def _decode(path: Path, kf8: bool = False) -> tuple[bytes, str]:
    """(decoded text, "utf8" or "cp1252"). Unsupported for a book that is not plain PalmDOC MOBI6; ValueError for
    damage; OSError when the file cannot be read. kf8: a standalone KF8 file of ours (text records 1..count, the
    same layout) is accepted instead of refused."""
    with open(path, "rb") as f:
        head = f.read(78)
        if len(head) < 78 or head[60:68] != b"BOOKMOBI":
            raise Unsupported("not a MOBI")
        n = struct.unpack_from(">H", head, 76)[0]
        size = f.seek(0, 2)
        f.seek(78)
        table = f.read(8 * n)
        if n < 2 or len(table) < 8 * n:
            raise ValueError("short record table")
        offs = [struct.unpack_from(">I", table, 8 * i)[0] for i in range(n)] + [size]
        if offs[0] < 78 + 8 * n or any(a > b for a, b in zip(offs, offs[1:])) or offs[-2] > size:
            raise ValueError("bad record table")

        def record(i: int) -> bytes:
            f.seek(offs[i])
            return f.read(offs[i + 1] - offs[i])

        r0 = record(0)
        if len(r0) < 0x84 or r0[16:20] != b"MOBI":
            raise Unsupported("no MOBI header")
        comp, _, text_len, count, _, encryption = struct.unpack_from(">HHIHHH", r0)
        hdr_len, _, encoding, _, version = struct.unpack_from(">IIIII", r0, 20)
        if comp not in (1, 2) or encryption != 0:
            raise Unsupported(f"compression {comp}, encryption {encryption}")
        if (version >= 8 and not kf8) or hdr_len < 0x70 or 16 + hdr_len > len(r0):
            raise Unsupported("KF8 or an odd header")
        boundary = _exth_kf8_boundary(r0, hdr_len)
        if boundary not in (None, _NO_KF8) and not kf8:
            raise Unsupported("joint MOBI6/KF8 file: the reader opens the KF8 part")
        if encoding not in _ENCODINGS:
            raise Unsupported(f"encoding {encoding}")
        flags = struct.unpack_from(">H", r0, 0xF2)[0] if hdr_len >= 0xE4 else 0
        if not 1 <= count < n:
            raise ValueError("bad text record count")
        parts = []
        for i in range(1, count + 1):
            rec = _strip_trailing(record(i), flags)
            parts.append(palmdoc_decompress(rec) if comp == 2 else rec)
        text = b"".join(parts)
        if kf8 and version >= 8 and len(text) == text_len:
            text = _kf8_positions(text, _flow0_end(r0, record, n, len(text)))
    if len(text) != text_len:
        raise ValueError("decoded text length differs from the header")
    return text, _ENCODINGS[encoding]


def _flow0_end(r0: bytes, record, n: int, default: int) -> int:
    """The end of flow 0 (the HTML) in the text, from the FDST record; `default` when it cannot be read."""
    try:
        at = struct.unpack_from(">I", r0, 0xC0)[0]
        fdst = record(at) if 0 < at < n else b""
        if fdst[:4] == b"FDST" and struct.unpack_from(">I", fdst, 8)[0] >= 1:
            return struct.unpack_from(">II", fdst, 12)[1]
    except struct.error:
        pass
    return default


_SKELETON = re.compile(rb"<body\b[^>]*></body></html>")


def _kf8_positions(text: bytes, end: int) -> bytes:
    """Flow 0 stores each file as its skeleton followed by its fragments; the reader numbers positions as if the
    fragments sat inside the skeleton, between <body ...> and </body> (the fragment table's insert point). Splices
    them there, so offsets here are the reader's, and the writer's (kf8_html `_posmap`). A file whose skeleton
    is not ours is left as it is. Flows after flow 0 (CSS) follow unchanged."""
    html, rest = text[:end], text[end:]
    starts = [m.start() for m in re.finditer(rb"<\?xml ", html)]
    out = []
    for a, b in zip(starts, starts[1:] + [len(html)]):
        chunk = html[a:b]
        m = _SKELETON.search(chunk)
        if m is None:
            out.append(chunk)
            continue
        at = m.end() - len(b"</body></html>")
        out.append(chunk[:at] + chunk[m.end():] + chunk[at:m.end()])
    return html[:starts[0] if starts else 0] + b"".join(out) + rest


def decode_text(path: Path, kf8: bool = False) -> bytes:
    """The book's text. kf8: a standalone KF8 of ours, numbered as the reader numbers it (see _kf8_positions)."""
    return _decode(path, kf8)[0]


# ---- the walk ---------------------------------------------------------------------------------------------------

def _skip_raw(text: bytes, tag: str, at: int) -> int:
    m = re.compile(rb"</" + tag.encode() + rb"\s*>", re.I).search(text, at)
    return m.end() if m else len(text)


def entries(text: bytes) -> list[tuple[int, int, str]]:
    """(offset of the block's tag, 0, path below /html/body/body) in text order, for the elements kf8_html marks."""
    root: _Node | None = None
    stack: list[_Node] = []
    blocks: list[_Node] = []
    in_head = text_open = False
    pos = 0

    def open_root(at: int) -> None:
        nonlocal root
        root = _Node("body", None, at)
        stack.append(root)

    while True:
        m = _TOKEN.search(text, pos)
        gap_end = m.start() if m else len(text)
        if text[pos:gap_end].strip() and not in_head:
            if root is None:
                open_root(pos)
            if not text_open:
                stack[-1].texts += 1
            text_open = True
        if m is None:
            break
        pos = m.end()
        if m[2] is None:  # a comment or declaration does not split a text node
            continue
        tag = m[2].decode("latin-1").lower()
        text_open = False
        if m[1]:
            if tag == "head":
                in_head = False
            elif root is not None and tag not in ("body", "html"):
                for i in range(len(stack) - 1, 0, -1):
                    if stack[i].tag == tag:
                        del stack[i:]
                        break
            continue
        selfclosing = m[3].rstrip().endswith(b"/")
        if tag == "title" and root is None:
            pos = _skip_raw(text, tag, pos)
            continue
        if tag == "head" and root is None:
            in_head = not selfclosing
            continue
        if tag in ("html", "head", "body"):  # a second <body> (concatenated documents) is not a new root
            if tag == "body" and root is None:
                in_head = False
                open_root(m.start())
            continue
        if tag in _RAW and (in_head or root is None):
            pos = _skip_raw(text, tag, pos) if not selfclosing else pos
            continue
        if in_head:
            continue
        if root is None:
            open_root(m.start())
        if tag in _P_CLOSERS:
            for i in range(len(stack) - 1, 0, -1):
                if stack[i].tag == "p":
                    del stack[i:]
                    break
                if stack[i].tag in _P_BARRIERS:
                    break
        node = _Node(tag, stack[-1], m.start())
        if tag in _BLOCKS:
            blocks.append(node)
        if tag in _RAW:
            if not selfclosing:
                pos = _skip_raw(text, tag, pos)
        elif not (selfclosing or tag in _LEAVES):
            stack.append(node)
    out = []
    for node in blocks:
        _, path = _Parser._mark(node)
        if path is not None:
            out.append((node.offset, 0, path))
    return out


def char_offset(text: bytes, start: int, end: int, n: int, single_byte: bool = False) -> int:
    """The byte offset of character `n` of the first direct text node of the block that starts at `start` (its
    tag), searching up to `end`. Entities count as one character. Clamped to the last character of the node; the
    block's own offset when it has no direct text."""
    depth, pos, node = 0, start, None
    for m in _TOKEN.finditer(text, start, end):
        if depth == 1 and text[pos:m.start()].strip():
            node = (pos, m.start())
            break
        if m[2] is not None:
            if m[1]:
                depth -= 1
            elif not (m[3].rstrip().endswith(b"/") or m[2].decode("latin-1").lower() in _LEAVES):
                depth += 1
            if depth <= 0:
                return start
        pos = m.end()
    else:
        if depth == 1 and text[pos:end].strip():
            node = (pos, end)
    if node is None:
        return start
    seg = text[node[0]:node[1]]
    i = k = last = 0
    while i < len(seg) and k < n:
        last = i
        e = _ENTITY.match(seg, i) if seg[i] == 0x26 else None
        if e:
            i = e.end()
        else:
            i += 1
            while not single_byte and i < len(seg) and seg[i] & 0xC0 == 0x80 and seg[last] >= 0xC0:
                i += 1
        k += 1
    return node[0] + (last if i >= len(seg) else i)


# ---- building ---------------------------------------------------------------------------------------------------

_DAMAGE = (ValueError, struct.error, IndexError, OverflowError)


def build(path: Path) -> list[tuple[int, int, str]] | None:
    """The map entries of a MOBI, or None when it cannot be mapped (never an exception)."""
    try:
        return entries(_decode(path)[0])
    except _DAMAGE + (OSError,):
        return None


def _stamp(book: Path) -> str:
    """The text length from record 0: a cached map is only for a book whose text is that long."""
    try:
        return str(_text_length(book) or 0)
    except (OSError, ValueError, struct.error):
        return "0"


def ensure(cfg, cid: str, book: Path) -> "posmap.PosMap | None":
    """The map of the book with content id `cid`, from <state>/posmaps/<cid>.posmap, built on first use.
    A book that cannot be mapped (HUFF, DRM, damage) is remembered in the same file with `nomap=1`, so it is decoded
    once. An unreadable file is not remembered. The text length in the header guards against an edited book that keeps
    its content id (first 64 KB and size unchanged)."""
    f = cfg.state / "posmaps" / f"{cid}.posmap"
    stamp = _stamp(book)
    try:
        pm = posmap.load(f)
        if pm.form == "mobi" and pm.fields.get("rules") == str(RULES) and pm.fields.get("len") == stamp:
            return None if pm.fields.get("nomap") == "1" else pm
    except (OSError, ValueError):
        pass
    fields = {"rules": str(RULES), "len": stamp}
    try:
        text, enc = _decode(book)
        rows = entries(text)
        fields["enc"] = enc
    except OSError:
        return None
    except _DAMAGE:
        rows, fields["nomap"] = [], "1"
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        posmap.write(f, rows, "mobi", **fields)
    except OSError:
        pass  # an unwritable state dir: the answer still serves this call
    return None if fields.get("nomap") else posmap.PosMap(rows, "mobi", fields)
