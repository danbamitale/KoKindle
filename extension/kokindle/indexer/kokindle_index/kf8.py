"""Standalone KF8 (MOBI version 8) writer. Layouts: docs/findings/kf8-format.md.

Text is uncompressed. Raw flow 0 is each file's skeleton followed by its fragments; flows 1..N are CSS.
"""
import bisect
import io
import re
import struct
import zlib
from dataclasses import dataclass, field
from typing import BinaryIO

from .mobi import EOF_RECORD, _exth, _flis, _palmdb, _text_records, uid_for

NULL_INDEX = 0xFFFFFFFF
MOBI_HEADER_LEN = 264
RECORD_CAP = 0xFC00  # largest INDX data / CNCX record calibre writes; IDXT offsets are uint16
B32 = "0123456789ABCDEFGHIJKLMNOPQRSTUV"
_BODY = re.compile(rb"<body\b([^>]*)>")
_AID = re.compile(rb'(?:^|\s)aid="([^"]+)"')


@dataclass
class Kf8Book:
    """files: (skeleton, fragments) per spine file; the skeleton has an empty `<body aid="…"></body>`
    and its fragments are inserted, in order, between those two tags.
    css: flows 1..N. images, fonts: bytes or (size, read) pairs, as in mobi.write_mobi; fonts are FONT
    records (font_record). Resources are the images, then the fonts: font k is kindle:embed len(images)+k.
    ncx: (label, depth, file_index, offset_in_file). cover_index: 1-based into images (= kindle:embed n).
    """
    files: list[tuple[bytes, list[bytes]]]
    css: list[bytes] = field(default_factory=list)
    images: list = field(default_factory=list)
    fonts: list = field(default_factory=list)
    ncx: list[tuple[str, int, int, int]] = field(default_factory=list)
    title: str = ""
    authors: list[str] = field(default_factory=list)
    language: str = "en"
    identifier: str | None = None
    cover_index: int | None = None
    uid: int | None = None  # header unique ID; default uid_for(identifier or title)
    posmap: list[tuple[int, int, str]] = field(default_factory=list)  # (text offset, DocFragment n, path); not written


def b32(value: int, width: int = 0) -> str:
    out = ""
    while value:
        value, d = divmod(value, 32)
        out = B32[d] + out
    return (out or "0").rjust(width, "0")


def _insert_at(skeleton: bytes) -> int:
    at = skeleton.rfind(b"</body>")
    if at < 0:
        raise ValueError("skeleton has no </body>")
    return at


def pos_link(book: Kf8Book, file_index: int, offset_in_file: int) -> str:
    """`kindle:pos:fid:XXXX:off:YYYYYYYYYY` for a byte offset into rebuilt file `file_index`.

    fid is the global index of the fragment containing the offset; off is measured from that
    fragment's insert position. Both fields are fixed width, so a placeholder of the same length can
    be patched in place. An offset in the skeleton before the body content (head, `<body>` tag) maps
    to the file's first fragment at off 0, as calibre does for whole-file links. An offset at or past
    the end of the last fragment, in a file without fragments, in a file the book lacks, or a negative offset,
    raises ValueError.
    """
    return pos_linker(book)(file_index, offset_in_file)


def pos_linker(book: Kf8Book):
    """pos_link for many links: the fragment layout is read once, so it must not change while in use
    (patching equal-length placeholders does not change it)."""
    fid_off = _fid_locator(book)

    def link(file_index: int, offset_in_file: int) -> str:
        fid, off = fid_off(file_index, offset_in_file)
        return f"kindle:pos:fid:{b32(fid, 4)}:off:{b32(off, 10)}"
    return link


def _fid_locator(book: Kf8Book):
    """(file_index, offset_in_file) -> (global fragment index, offset from that fragment's insert
    position), with the per-file layout computed once: a book can have tens of thousands of lookups."""
    layout, fid = [], 0  # per file: (first fid, insert position, end of each fragment)
    for skeleton, frags in book.files:
        pos, ends = _insert_at(skeleton), []
        for frag in frags:
            ends.append((ends[-1] if ends else pos) + len(frag))
        layout.append((fid, pos, ends))
        fid += len(frags)

    def fid_off(file_index: int, offset_in_file: int) -> tuple[int, int]:
        if not 0 <= file_index < len(layout):
            raise ValueError(f"file {file_index} is not in the book")
        if offset_in_file < 0:
            raise ValueError(f"negative offset {offset_in_file} in file {file_index}")
        first, pos, ends = layout[file_index]
        if ends and offset_in_file < pos:  # skeleton head or <body> tag: real whole-file links land here
            return first, 0
        i = bisect.bisect_right(ends, offset_in_file)
        if i == len(ends):
            raise ValueError(f"offset {offset_in_file} is not inside a fragment of file {file_index}")
        return first + i, offset_in_file - (ends[i - 1] if i else pos)
    return fid_off


def font_record(font: bytes) -> bytearray:
    """FONT record: zlib-compressed, no XOR (the only layout calibre was seen to write unprompted).
    Compressed in slices into one buffer, so a large font costs about two copies, not three."""
    out = bytearray(b"FONT" + struct.pack(">IIIII", len(font), 1, 24, 0, 24))
    packer, view = zlib.compressobj(9), memoryview(font)
    for i in range(0, len(view), 65536):
        out += packer.compress(view[i:i + 65536])
    out += packer.flush()
    return out


def _varint(value: int) -> bytes:
    out = [value & 0x7F]
    value >>= 7
    while value:
        out.insert(0, value & 0x7F)
        value >>= 7
    out[-1] |= 0x80
    return bytes(out)


def _pad4(b: bytes) -> bytes:
    return b + b"\0" * (-len(b) % 4)


def _indx_header(**fields) -> bytearray:
    h = bytearray(192)
    h[0:4] = b"INDX"
    for off, val in {0x04: 0xC0, **fields}.items():
        struct.pack_into(">I", h, off, val)
    return h


def _idxt(offsets: list[int]) -> bytes:
    return _pad4(b"IDXT" + b"".join(struct.pack(">H", o) for o in offsets))


def _cncx(strings: list[str]) -> tuple[list[bytes], list[int]]:
    """CNCX records and each string's (record << 16 | offset); a string never crosses records."""
    recs, refs, cur, size = [], [], [], 0
    for s in strings:
        item = _varint(len(s.encode())) + s.encode()
        if len(item) > RECORD_CAP:
            raise ValueError(f"CNCX string of {len(item)} bytes does not fit a {RECORD_CAP}-byte record")
        if cur and size + len(item) + (-(size + len(item)) % 4) > RECORD_CAP:
            recs.append(_pad4(b"".join(cur)))
            cur, size = [], 0
        refs.append((len(recs) << 16) | size)
        cur.append(item)
        size += len(item)
    if cur:
        recs.append(_pad4(b"".join(cur)))
    return recs, refs


def _data_size(body: int, entries: int) -> int:
    return 192 + body + (-body % 4) + 4 + 2 * entries + (-(4 + 2 * entries) % 4)


def _index(tagx: list[tuple[int, int, int, int]], entries: list[tuple[bytes, bytes]],
           cncx: list[bytes]) -> list[bytes]:
    """INDX header record, data records (each at most RECORD_CAP bytes), then the CNCX records.
    entries: (name, control byte + tag varints)."""
    groups, cur, size = [], [], 0
    for name, body in entries:
        item = bytes([len(name)]) + name + body
        if cur and _data_size(size + len(item), len(cur) + 1) > RECORD_CAP:
            groups.append(cur)
            cur, size = [], 0
        cur.append((name, item))
        size += len(item)
    if cur:
        groups.append(cur)

    data = []
    for group in groups:
        parts, offs, at = [], [], 192
        for _, item in group:
            offs.append(at)
            parts.append(item)
            at += len(item)
        body = _pad4(b"".join(parts))
        h = _indx_header()
        struct.pack_into(">IIIIII", h, 0x0C, 1, 0, 192 + len(body), len(group), NULL_INDEX, NULL_INDEX)
        data.append(bytes(h) + body + _idxt(offs))

    tagx_rec = b"TAGX" + struct.pack(">II", 12 + 4 * len(tagx), 1) + b"".join(bytes(r) for r in tagx)
    geo, offs = b"", []
    for group in groups:
        offs.append(192 + len(tagx_rec) + len(geo))
        last = group[-1][0]
        geo += bytes([len(last)]) + last + struct.pack(">H", len(group))
    body = _pad4(tagx_rec + geo)
    h = _indx_header()
    struct.pack_into(">IIIII", h, 0x10, 2, 192 + len(body), len(groups), 65001, NULL_INDEX)
    struct.pack_into(">I", h, 0x24, len(entries))
    struct.pack_into(">I", h, 0x34, len(cncx))
    struct.pack_into(">I", h, 0xB4, 0xC0)
    return [bytes(h) + body + _idxt(offs), *data, *cncx]


def _tables(book: Kf8Book) -> tuple[bytes, list[bytes], list[bytes]]:
    """Raw flow 0, the fragment index records and the skeleton index records."""
    flow0 = bytearray()
    skel_entries, frag_entries, selectors = [], [], []
    seq = 0
    if not book.files:
        raise ValueError("book has no files")
    for k, (skeleton, frags) in enumerate(book.files):
        body = _BODY.search(skeleton)
        m = _AID.search(body[1]) if body else None
        if not m:
            raise ValueError(f"file {k}: skeleton <body> has no aid")
        if body.end() != _insert_at(skeleton):
            raise ValueError(f"file {k}: skeleton <body> is not empty")
        start = len(flow0)
        insert = start + _insert_at(skeleton)
        flow0 += skeleton
        rel = 0
        for frag in frags:
            selectors.append(f"P-//*[@aid='{m[1].decode()}']")
            frag_entries.append((f"{insert:010d}".encode(), (k, seq, rel, len(frag))))
            flow0 += frag
            insert += len(frag)
            rel += len(frag)
            seq += 1
        n, length = len(frags), len(skeleton)
        skel_entries.append((f"SKEL{k:010d}".encode(),
                             b"\x0a" + b"".join(map(_varint, (n, n, start, length, start, length)))))

    unique = list(dict.fromkeys(selectors))
    cncx, refs = _cncx(unique)
    ref_of = dict(zip(unique, refs))
    frag_index = _index(
        [(2, 1, 0x01, 0), (3, 1, 0x02, 0), (4, 1, 0x04, 0), (6, 2, 0x08, 0), (0, 0, 0, 1)],
        [(name, b"\x0f" + b"".join(map(_varint, (ref_of[sel], k, s, rel, ln))))
         for (name, (k, s, rel, ln)), sel in zip(frag_entries, selectors)], cncx)
    skel_index = _index([(1, 1, 0x03, 0), (6, 2, 0x0C, 0), (0, 0, 0, 1)], skel_entries, [])
    return bytes(flow0), frag_index, skel_index


def _ncx_index(book: Kf8Book, flow0_len: int) -> list[bytes]:
    """NCX INDX records. book.ncx is in reading order (pre-order); entries are written breadth-first,
    and tags 21-23 index into that order."""
    starts, base = [], 0
    for skel, frags in book.files:
        starts.append(base)
        base += len(skel) + sum(map(len, frags))
    fid_off = _fid_locator(book)
    entries, stack = [], []  # stack: (TOC depth, entry index) of the open ancestors
    for label, depth, k, off in book.ncx:
        if not 0 <= k < len(book.files):
            raise ValueError(f"NCX entry {label!r}: file {k} is not in the book")
        fid, rel = fid_off(k, off)
        skel = book.files[k][0]
        if off < _insert_at(skel):  # whole-file entry: calibre points tag 1 at the <body tag
            off = _BODY.search(skel).start()
        while stack and stack[-1][0] >= depth:
            stack.pop()
        entries.append({"label": label, "depth": len(stack), "pos": starts[k] + off, "fid": fid, "off": rel,
                        "parent": stack[-1][1] if stack else None})
        stack.append((depth, len(entries) - 1))
    for e, length in zip(entries, _ncx_lengths([(e["pos"], e["depth"]) for e in entries], flow0_len)):
        e["length"] = length

    order = sorted(range(len(entries)), key=lambda i: entries[i]["depth"])  # stable: breadth-first
    new = {old: n for n, old in enumerate(order)}
    children: dict[int, list[int]] = {}
    for i in order:
        if entries[i]["parent"] is not None:
            children.setdefault(new[entries[i]["parent"]], []).append(new[i])
    width = max(2, len(f"{len(entries) - 1:X}"))
    cncx, refs = _cncx([entries[i]["label"] for i in order])
    rows = []
    for n, i in enumerate(order):
        e = entries[i]
        vals = [e["pos"], e["length"], refs[n], e["depth"]]
        control = 0x8F
        if e["parent"] is not None:
            control |= 0x10
            vals.append(new[e["parent"]])
        if n in children:
            control |= 0x60
            vals += [children[n][0], children[n][-1]]
        rows.append((f"{n:0{width}X}".encode(), bytes([control]) + b"".join(map(_varint, [*vals, e["fid"], e["off"]]))))
    return _index([(1, 1, 0x01, 0), (2, 1, 0x02, 0), (3, 1, 0x04, 0), (4, 1, 0x08, 0), (21, 1, 0x10, 0),
                   (22, 1, 0x20, 0), (23, 1, 0x40, 0), (6, 2, 0x80, 0), (0, 0, 0, 1)], rows, cncx)


def _ncx_lengths(entries: list[tuple[int, int]], end: int) -> list[int]:
    """Each (pos, depth) entry runs to the smallest position after its own among later entries of the
    same or lower depth, else to `end`. Only later entries count, so an out-of-order TOC (real books have
    them) still gets positive lengths, which may then overlap an earlier-listed entry. Duplicate targets
    (same position) overlap with equal full length, as calibre writes them.
    One reverse pass: huge TOCs must not cost O(n^2) on the device."""
    later: list[list[int]] = []  # later[d]: negated positions of later depth-d entries, ascending
    out = [0] * len(entries)
    for i in range(len(entries) - 1, -1, -1):
        pos, depth = entries[i]
        stop = end
        for neg in later[:depth + 1]:
            j = bisect.bisect_left(neg, -pos)  # neg[:j] are the positions > pos
            if j:
                stop = min(stop, -neg[j - 1])
        out[i] = stop - pos
        while len(later) <= depth:
            later.append([])
        bisect.insort(later[depth], -pos)  # usually appends: TOCs run in text order
    return out


def _fdst(flows: list[bytes]) -> bytes:
    out, pos = b"FDST" + struct.pack(">II", 12, len(flows)), 0
    for f in flows:
        out += struct.pack(">II", pos, pos + len(f))
        pos += len(f)
    return out


def _fcis(text_length: int) -> bytes:
    """KF8 variant (52 bytes); mobi._fcis is the 44-byte MOBI6 one."""
    return b"FCIS" + struct.pack(">IIIIIIIIIIHHI", 20, 16, 2, 0, text_length, 0, 0x28, 0, 0x28, 8, 1, 1, 0)


def _record0(book: Kf8Book, text_length: int, text_count: int, rec: dict[str, int], exth: bytes) -> bytes:
    palmdoc = struct.pack(">HHIHHHH", 1, 0, text_length, text_count, 4096, 0, 0)
    h = bytearray(MOBI_HEADER_LEN)
    full_name = book.title.encode("utf-8")

    def put(off: int, fmt: str, *vals) -> None:  # off: from the start of record 0
        struct.pack_into(fmt, h, off - 16, *vals)

    h[0:4] = b"MOBI"
    uid = uid_for(book.identifier or book.title) if book.uid is None else book.uid
    put(0x14, ">IIIII", MOBI_HEADER_LEN, 2, 65001, uid, 8)
    for off in range(0x28, 0x50, 4):
        put(off, ">I", NULL_INDEX)
    put(0x50, ">III", rec["first_nonbook"], 16 + MOBI_HEADER_LEN + len(exth), len(full_name))
    put(0x5C, ">IIIII", 9, 0, 0, 8, rec["first_resource"])
    put(0x80, ">I", 0x1050 if book.fonts else 0x50)
    put(0xA4, ">II", NULL_INDEX, NULL_INDEX)
    put(0xC0, ">IIIIII", rec["fdst"], rec["flows"], rec["fcis"], 1, rec["flis"], 1)
    put(0xE0, ">IIII", NULL_INDEX, 0, NULL_INDEX, NULL_INDEX)
    put(0xF0, ">IIIIII", 1, rec["ncx_index"], rec["fragment_index"], rec["skeleton_index"], NULL_INDEX, NULL_INDEX)
    put(0x108, ">IIII", NULL_INDEX, 0, NULL_INDEX, 0)
    return palmdoc + bytes(h) + exth + full_name + bytes(8192)


def _metadata(book: Kf8Book, n_resources: int) -> list[tuple[int, bytes]]:
    meta = [(524, (book.language or "en").encode()), (503, book.title.encode())]
    meta += [(100, a.encode()) for a in book.authors if a]
    meta.append((501, b"PDOC"))
    if book.identifier:
        meta += [(113, book.identifier.encode()), (504, book.identifier.encode())]
    if book.cover_index is not None and book.images:
        rel = struct.pack(">I", book.cover_index - 1)
        meta += [(201, rel), (203, struct.pack(">I", 0)), (202, rel),
                 (129, f"kindle:embed:{b32(book.cover_index, 4)}".encode())]
    if n_resources:
        meta += [(125, struct.pack(">I", n_resources)), (131, struct.pack(">I", 0))]
    meta.append((528, b"true"))
    return meta


def write_kf8(out: BinaryIO, book: Kf8Book) -> None:
    """Streams a standalone KF8 file to `out`, reading resources one at a time."""
    if book.cover_index is not None and not 1 <= book.cover_index <= len(book.images):
        raise ValueError(f"cover_index {book.cover_index} is not an image number (1..{len(book.images)})")
    resources = [(len(i), lambda i=i: i) if isinstance(i, (bytes, bytearray)) else i
                 for i in [*book.images, *book.fonts]]
    flow0, frag_index, skel_index = _tables(book)
    ncx_index = _ncx_index(book, len(flow0)) if book.ncx else []
    flows = [flow0, *book.css]
    text = b"".join(flows)
    texts = _text_records(text)
    exth = _exth(_metadata(book, len(resources)))

    rec0_len = len(_record0(book, len(text), len(texts), dict.fromkeys(
        ("first_nonbook", "first_resource", "fdst", "flows", "fcis", "flis", "fragment_index",
         "skeleton_index", "ncx_index"), 0), exth))
    n_without_pad = 1 + len(texts) + len(frag_index) + len(skel_index) + len(ncx_index) + len(resources) + 4
    first_index_at = 78 + 8 * n_without_pad + 2 + rec0_len + sum(map(len, texts))
    pad = [b"\0" * (-first_index_at % 4)] if first_index_at % 4 else []

    first_nonbook = 1 + len(texts) + len(pad)
    skel_at = first_nonbook + len(frag_index)
    ncx_at = skel_at + len(skel_index)
    res_at = ncx_at + len(ncx_index)
    fdst = res_at + len(resources)
    rec = {"first_nonbook": first_nonbook, "fragment_index": first_nonbook, "skeleton_index": skel_at,
           "ncx_index": ncx_at if ncx_index else NULL_INDEX,
           "first_resource": res_at if resources else NULL_INDEX, "fdst": fdst, "flows": len(flows),
           "flis": fdst + 1, "fcis": fdst + 2}
    rec0 = _record0(book, len(text), len(texts), rec, exth)
    head = [rec0, *texts, *pad, *frag_index, *skel_index, *ncx_index]
    tail = [_fdst(flows), _flis(), _fcis(len(text)), EOF_RECORD]
    sizes = [*map(len, head), *(size for size, _ in resources), *map(len, tail)]

    out.write(_palmdb(book.title, sizes))
    for r in head:
        out.write(r)
    for size, read in resources:
        data = read()
        if len(data) != size:
            raise ValueError(f"resource record size changed: expected {size}, got {len(data)}")
        out.write(data)
    for r in tail:
        out.write(r)


def build_kf8(book: Kf8Book) -> bytes:
    """write_kf8 into memory (tests, small books)."""
    buf = io.BytesIO()
    write_kf8(buf, book)
    return buf.getvalue()
