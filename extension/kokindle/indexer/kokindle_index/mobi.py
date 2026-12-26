"""MOBI version 6 writer: PalmDB container, uncompressed UTF-8 text, image records.

Written from the public MobileRead format notes (PalmDOC/MOBI/EXTH headers, multibyte
trailing entries, FLIS/FCIS/EOF). The 5.19 stock reader opens these by path.
"""
import hashlib
import io
import re
import struct
import time
from typing import BinaryIO

RECORD_SIZE = 4096
NULL_INDEX = 0xFFFFFFFF
MOBI_HEADER_LEN = 232
EOF_RECORD = b"\xe9\x8e\x0d\x0a"


def uid_for(key: str) -> int:
    """MOBI header unique ID: stable per book, so a rebuilt copy keeps it. Never 0."""
    return int.from_bytes(hashlib.sha1(key.encode("utf-8")).digest()[:4], "big") or 1


def _text_records(text: bytes) -> list[bytes]:
    """4096-byte slices; each ends with a multibyte trailing entry (extra-data flag bit 0).

    The entry repeats the continuation bytes of a character split at the record end,
    then one byte holding their count; readers drop (last & 3) + 1 bytes.
    """
    out = []
    for start in range(0, len(text), RECORD_SIZE):
        chunk = text[start:start + RECORD_SIZE]
        end = start + len(chunk)
        n = 0
        while end + n < len(text) and n < 3 and (text[end + n] & 0xC0) == 0x80:
            n += 1
        out.append(chunk + text[end:end + n] + bytes([n]))
    return out


def _exth(records: list[tuple[int, bytes]]) -> bytes:
    body = b"".join(struct.pack(">II", t, len(d) + 8) + d for t, d in records)
    length = 12 + len(body)
    pad = (-length) % 4
    return b"EXTH" + struct.pack(">II", length, len(records)) + body + b"\0" * pad


def _palm_name(title: str) -> bytes:
    name = re.sub(r"[^A-Za-z0-9]+", "_", title).strip("_") or "book"
    return name.encode("ascii")[:31]


def _palmdb(title: str, sizes: list[int]) -> bytes:
    """PalmDB header, record table and the 2-byte gap, for records of the given sizes in order."""
    n = len(sizes)
    now = int(time.time())
    header = bytearray(78)
    header[0:32] = _palm_name(title).ljust(32, b"\0")
    struct.pack_into(">HHIII", header, 32, 0, 0, now, now, 0)
    header[60:68] = b"BOOKMOBI"
    struct.pack_into(">IIH", header, 68, 2 * n - 1, 0, n)
    offset = 78 + 8 * n + 2
    entries = bytearray()
    for i, size in enumerate(sizes):
        entries += struct.pack(">II", offset, (2 * i) & 0xFFFFFF)
        offset += size
    return bytes(header) + bytes(entries) + b"\0\0"


def _flis() -> bytes:
    return b"FLIS" + struct.pack(">IHHIIHHIII", 8, 65, 0, 0, NULL_INDEX, 1, 3, 3, 1, NULL_INDEX)


def _fcis(text_length: int) -> bytes:
    return b"FCIS" + struct.pack(">IIIIIIIIHHI", 20, 16, 1, 0, text_length, 0, 32, 8, 1, 1, 0)


def _record0(text_length: int, text_count: int, first_nonbook: int, first_image: int,
             last_content: int, flis: int, fcis: int, title: str, exth: bytes, uid: int) -> bytes:
    palmdoc = struct.pack(">HHIHHHH", 1, 0, text_length, text_count, RECORD_SIZE, 0, 0)
    h = bytearray(MOBI_HEADER_LEN)
    full_name = title.encode("utf-8")
    name_offset = 16 + MOBI_HEADER_LEN + len(exth)

    def put(off: int, fmt: str, *vals) -> None:  # off: from the start of record 0
        struct.pack_into(fmt, h, off - 16, *vals)

    h[0:4] = b"MOBI"
    put(0x14, ">IIII", MOBI_HEADER_LEN, 2, 65001, uid)
    put(0x24, ">I", 6)
    for off in range(0x28, 0x50, 4):  # orthographic, inflection, names, keys, extra 0-5
        put(off, ">I", NULL_INDEX)
    put(0x50, ">III", first_nonbook, name_offset, len(full_name))
    put(0x5C, ">IIII", 9, 0, 0, 6)  # locale English, input/output language, min version
    put(0x6C, ">I", first_image)
    put(0x80, ">I", 0x40)  # EXTH present
    put(0xA4, ">III", NULL_INDEX, NULL_INDEX, 0)  # unknown, DRM offset, DRM count
    put(0xC0, ">HHI", 1, last_content, 1)
    put(0xC8, ">IIII", fcis, 1, flis, 1)
    put(0xE0, ">I", NULL_INDEX)
    put(0xF2, ">HI", 1, NULL_INDEX)  # extra data flags: multibyte; no INDX record
    rec = palmdoc + bytes(h) + exth + full_name
    return rec + b"\0" * (2 + (-(len(rec) + 2)) % 4)


def write_mobi(out: BinaryIO, text: bytes, images: list, *, title: str, authors: list[str],
               language: str = "en", cover_index: int | None = None, identifier: str | None = None,
               start: int | None = None, uid: int | None = None) -> None:
    """Streams a MOBI6 file to `out`.

    text: MOBI6 HTML (UTF-8); `recindex` N refers to images[N-1]. images: bytes, or (size, read)
    pairs read one at a time while writing, so large comics never sit in memory together.
    cover_index: 1-based index into images. identifier: stable id the reader keys its state by.
    start: text offset a new book opens at (EXTH 116); the 5.19 reader ignores the <guide> start.
    uid: header unique ID; default uid_for(identifier or title).
    """
    images = [(len(i), lambda i=i: i) if isinstance(i, (bytes, bytearray)) else i for i in images]
    texts = _text_records(text)
    first_nonbook = 1 + len(texts)
    first_image = first_nonbook if images else NULL_INDEX
    flis = first_nonbook + len(images)
    fcis = flis + 1
    last_content = flis - 1
    meta = [(100, a.encode()) for a in authors if a]
    meta += [(503, title.encode()), (524, (language or "en").encode()), (501, b"PDOC")]
    if identifier:
        meta += [(113, identifier.encode()), (504, identifier.encode())]
    if start is not None:
        meta.append((116, struct.pack(">I", start)))
    if cover_index is not None and images:
        rel = struct.pack(">I", cover_index - 1)
        meta += [(201, rel), (202, rel)]
    rec0 = _record0(len(text), len(texts), first_nonbook, first_image, last_content,
                    flis, fcis, title, _exth(meta), uid_for(identifier or title) if uid is None else uid)
    tail = [_flis(), _fcis(len(text)), EOF_RECORD]
    sizes = [len(rec0), *map(len, texts), *(size for size, _ in images), *map(len, tail)]

    out.write(_palmdb(title, sizes) + rec0)
    for t in texts:
        out.write(t)
    for size, read in images:
        data = read()
        if len(data) != size:
            raise ValueError(f"image record size changed: expected {size}, got {len(data)}")
        out.write(data)
    for t in tail:
        out.write(t)


def build_mobi(text: bytes, images: list, **kw) -> bytes:
    """write_mobi into memory (tests, small books)."""
    buf = io.BytesIO()
    write_mobi(buf, text, images, **kw)
    return buf.getvalue()
