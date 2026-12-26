"""Native-style MOBI fixtures: PalmDOC compression and trailing entries (extra flags), which mobi.py does not write."""
import struct

from kokindle_index import mobi
from mobi_reader import read


def palmdoc_compress(data: bytes) -> bytes:
    out, i, n = bytearray(), 0, len(data)
    while i < n:
        s = data.rfind(data[i:i + 3], max(0, i - 2047), i + 2) if n - i >= 3 else -1
        if 0 <= s < i:
            dist, length = i - s, 0
            while length < 10 and i + length < n and data[i + length - dist] == data[i + length]:
                length += 1
            out += (0x8000 | (dist << 3) | (length - 3)).to_bytes(2, "big")
            i += length
            continue
        b = data[i]
        if b == 0x20 and i + 1 < n and 0x40 <= data[i + 1] <= 0x7F:
            out.append(data[i + 1] ^ 0x80)
            i += 2
        elif b == 0 or 0x09 <= b <= 0x7F:
            out.append(b)
            i += 1
        else:
            j = i
            while j < n and j - i < 8 and not (data[j] == 0 or 0x09 <= data[j] <= 0x7F):
                j += 1
            out.append(j - i)
            out += data[i:j]
            i = j
    return bytes(out)


def _varint(n: int) -> bytes:
    """The size of a trailing entry, counted backward from the record end: the first byte carries the stop bit."""
    two = n + 1 > 0x7F
    return bytes([0x80 | (n + 2 >> 7), n + 2 & 0x7F]) if two else bytes([0x80 | n + 1])


def build_native(html: bytes, *, compression=2, extra_flags=3, encoding=65001, encryption=0, exth_121=None,
                 version=None, record_size=4096, tbs=b"\x86\x80\x05") -> bytes:
    """A MOBI like the ones sideloaded from the web: compressed text records, trailing entries per `extra_flags`.
    tbs: payload of every entry for bits 1+ (an entry is payload + its size varint)."""
    base = read(mobi.build_mobi(html, [], title="Native", authors=["A"]))
    recs = base["records"]
    n = base["text_count"]
    rec0 = bytearray(recs[0])
    struct.pack_into(">H", rec0, 0, compression)
    struct.pack_into(">H", rec0, 12, encryption)
    struct.pack_into(">I", rec0, 28, encoding)
    struct.pack_into(">H", rec0, 0xF2, extra_flags)
    if version is not None:
        struct.pack_into(">I", rec0, 36, version)
    if exth_121 is not None:
        e = rec0.index(b"EXTH")
        count = struct.unpack_from(">I", rec0, e + 8)[0]
        length = struct.unpack_from(">I", rec0, e + 4)[0]
        add = struct.pack(">II", 121, 12) + struct.pack(">I", exth_121)
        # Insert as the first record: the padding stays where it is, so the lengths grow by 12.
        rec0[e + 12:e + 12] = add
        struct.pack_into(">II", rec0, e + 4, length + len(add), count + 1)
        # Everything after EXTH moved by len(add): the full name offset in the MOBI header.
        name_off = struct.unpack_from(">I", rec0, 0x54)[0]
        struct.pack_into(">I", rec0, 0x54, name_off + len(add))
    text = []
    for k in range(n):
        chunk = html[k * record_size:(k + 1) * record_size]
        end = k * record_size + len(chunk)
        rec = palmdoc_compress(chunk) if compression == 2 else chunk
        if extra_flags & 1:
            m = 0
            while end + m < len(html) and m < 3 and (html[end + m] & 0xC0) == 0x80:
                m += 1
            rec += html[end:end + m] + bytes([m])
        for bit in range(1, 16):
            if extra_flags >> bit & 1:
                rec += tbs + _varint(len(tbs))
        text.append(rec)
    rest = recs[1 + n:]
    rec0 = bytes(rec0)
    sizes = [len(rec0), *map(len, text), *map(len, rest)]
    return mobi._palmdb("Native", sizes) + rec0 + b"".join(text) + b"".join(rest)
