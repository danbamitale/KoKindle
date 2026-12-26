"""Test-only KF8 (MOBI version 8) reader. Layouts: docs/findings/kf8-format.md."""
import struct

NULL = 0xFFFFFFFF

HEADER_FIELDS = {  # name: (offset from the start of record 0, struct format)
    "compression": (0x00, ">H"), "text_length": (0x04, ">I"), "text_count": (0x08, ">H"),
    "record_size": (0x0A, ">H"), "encryption": (0x0C, ">H"),
    "header_length": (0x14, ">I"), "mobi_type": (0x18, ">I"), "encoding": (0x1C, ">I"),
    "uid": (0x20, ">I"), "version": (0x24, ">I"), "first_nonbook": (0x50, ">I"),
    "full_name_offset": (0x54, ">I"), "full_name_length": (0x58, ">I"), "locale": (0x5C, ">I"),
    "min_version": (0x68, ">I"), "first_resource": (0x6C, ">I"), "huff_record": (0x70, ">I"),
    "exth_flags": (0x80, ">I"), "drm_offset": (0xA8, ">I"),
    "fdst": (0xC0, ">I"), "fdst_count": (0xC4, ">I"), "fcis": (0xC8, ">I"), "flis": (0xD0, ">I"),
    "srcs": (0xE0, ">I"), "extra_flags": (0xF0, ">I"),
    "ncx_index": (0xF4, ">I"), "fragment_index": (0xF8, ">I"), "skeleton_index": (0xFC, ">I"),
    "datp": (0x100, ">I"), "guide_index": (0x104, ">I"),
}


def _records(data: bytes) -> list[bytes]:
    n, = struct.unpack(">H", data[76:78])
    offs = [struct.unpack(">I", data[78 + 8 * i:82 + 8 * i])[0] for i in range(n)] + [len(data)]
    return [data[offs[i]:offs[i + 1]] for i in range(n)]


def _fwd_varint(b: bytes, p: int) -> tuple[int, int]:
    """Forward varint: 7 bits per byte, big-endian; the last byte has bit 7 set."""
    v = 0
    while True:
        c = b[p]
        p += 1
        v = (v << 7) | (c & 0x7F)
        if c & 0x80:
            return v, p


def _trailing_size(rec: bytes) -> int:
    """Backward varint at the record end: bit 7 marks the first (leftmost) byte."""
    v = 0
    for c in rec[-4:]:
        if c & 0x80:
            v = 0
        v = (v << 7) | (c & 0x7F)
    return v


def _strip_trailing(rec: bytes, flags: int) -> bytes:
    for bit in range(15, 0, -1):
        if flags & (1 << bit):
            rec = rec[:len(rec) - _trailing_size(rec)]
    if flags & 1:
        rec = rec[:len(rec) - ((rec[-1] & 3) + 1)]
    return rec


def _palmdoc(rec: bytes) -> bytes:
    out = bytearray()
    i = 0
    while i < len(rec):
        c = rec[i]
        i += 1
        if 1 <= c <= 8:
            out += rec[i:i + c]
            i += c
        elif c < 0x80:
            out.append(c)
        elif c >= 0xC0:
            out += b" " + bytes([c ^ 0x80])
        else:
            pair = (c << 8) | rec[i]
            i += 1
            dist, length = (pair >> 3) & 0x7FF, (pair & 7) + 3
            for _ in range(length):
                out.append(out[-dist])
    return bytes(out)


def _exth(r0: bytes, hdr_len: int) -> dict[int, list[bytes]]:
    e = 16 + hdr_len
    assert r0[e:e + 4] == b"EXTH"
    count, = struct.unpack(">I", r0[e + 8:e + 12])
    out, p = {}, e + 12
    for _ in range(count):
        t, ln = struct.unpack(">II", r0[p:p + 8])
        out.setdefault(t, []).append(r0[p + 8:p + ln])
        p += ln
    return out


def _cncx(recs: list[bytes]) -> dict[int, str]:
    """CNCX string offset = (record number << 16) | offset in record; each string is varint length + UTF-8."""
    out = {}
    for n, rec in enumerate(recs):
        p = 0
        while p < len(rec) and rec[p]:
            start = p
            ln, p = _fwd_varint(rec, p)
            out[(n << 16) | start] = rec[p:p + ln].decode("utf-8")
            p += ln
    return out


def read_index(recs: list[bytes], first: int) -> tuple[list[tuple[str, dict[int, list[int]]]], dict[int, str]]:
    """INDX: a header record (with TAGX) then data records; CNCX records follow the data records."""
    hdr = recs[first]
    assert hdr[:4] == b"INDX"
    hlen, = struct.unpack(">I", hdr[4:8])
    n_data, = struct.unpack(">I", hdr[24:28])
    n_cncx, = struct.unpack(">I", hdr[52:56])
    t = hlen
    assert hdr[t:t + 4] == b"TAGX"
    tlen, cb_count = struct.unpack(">II", hdr[t + 4:t + 12])
    tagx = [tuple(hdr[p:p + 4]) for p in range(t + 12, t + tlen, 4)]
    entries = []
    for rec in recs[first + 1:first + 1 + n_data]:
        assert rec[:4] == b"INDX"
        idxt, count = struct.unpack(">II", rec[20:28])
        assert rec[idxt:idxt + 4] == b"IDXT"
        offs = [struct.unpack(">H", rec[idxt + 4 + 2 * i:idxt + 6 + 2 * i])[0] for i in range(count)]
        for off in offs:
            ln = rec[off]
            name = rec[off + 1:off + 1 + ln].decode("latin-1")
            p = off + 1 + ln
            cbs = rec[p:p + cb_count]
            p += cb_count
            plan, ci = [], 0
            for tag, nvals, mask, end in tagx:
                if end:
                    ci += 1
                    continue
                v = cbs[ci] & mask
                if not v:
                    continue
                if v == mask and bin(mask).count("1") > 1:
                    nbytes, p = _fwd_varint(rec, p)
                    plan.append((tag, None, nbytes, nvals))
                else:
                    while not mask & 1:
                        mask >>= 1
                        v >>= 1
                    plan.append((tag, v, None, nvals))
            tags = {}
            for tag, count_, nbytes, nvals in plan:
                vals = []
                if count_ is not None:
                    for _ in range(count_ * nvals):
                        x, p = _fwd_varint(rec, p)
                        vals.append(x)
                else:
                    end_p = p + nbytes
                    while p < end_p:
                        x, p = _fwd_varint(rec, p)
                        vals.append(x)
                tags[tag] = vals
            entries.append((name, tags))
    cncx_first = first + 1 + n_data
    return entries, _cncx(recs[cncx_first:cncx_first + n_cncx])


def _resource_kind(rec: bytes) -> str:
    if rec[:4] == b"FONT":
        return "font"
    if rec[:2] == b"\xff\xd8" or rec[:8] == b"\x89PNG\r\n\x1a\n" or rec[:4] == b"GIF8" or rec[:2] == b"BM":
        return "image"
    return "other"


def read_resources(recs: list[bytes], first: int, end: int) -> list[tuple[str, bytes]]:
    """resources[n - 1] is kindle:embed:n: every record from `first` up to `end` (the header's FDST
    record) counts, placeholders and RESC included, so numbering cannot drift."""
    out = []
    if first == NULL:
        return out
    for rec in recs[first:end]:
        kind = _resource_kind(rec)
        out.append((kind, _font(rec) if kind == "font" else rec))
    return out


def _font(rec: bytes) -> bytes:
    """FONT: decoded size, flags (1 zlib, 2 XOR), data offset, XOR key length, XOR key offset."""
    import zlib
    size, flags, data_off, key_len, key_off = struct.unpack(">IIIII", rec[4:24])
    data = bytearray(rec[data_off:])
    if flags & 2:
        key = rec[key_off:key_off + key_len]
        for i in range(min(1040, len(data))):
            data[i] ^= key[i % key_len]
    if flags & 1:
        data = zlib.decompress(bytes(data))
    assert len(data) == size
    return bytes(data)


def read(data: bytes) -> dict:
    recs = _records(data)
    r0 = recs[0]
    assert r0[16:20] == b"MOBI"
    header = {k: struct.unpack(f, r0[o:o + struct.calcsize(f)])[0] for k, (o, f) in HEADER_FIELDS.items()}
    exth = _exth(r0, header["header_length"]) if header["exth_flags"] & 0x40 else {}

    parts = []
    for rec in recs[1:1 + header["text_count"]]:
        rec = _strip_trailing(rec, header["extra_flags"])
        parts.append(_palmdoc(rec) if header["compression"] == 2 else rec)
    raw = b"".join(parts)[:header["text_length"]]

    fdst = recs[header["fdst"]]
    assert fdst[:4] == b"FDST"
    data_off, n_flows = struct.unpack(">II", fdst[4:12])
    flows = [raw[s:e] for s, e in (struct.unpack(">II", fdst[data_off + 8 * i:data_off + 8 * i + 8])
                                     for i in range(n_flows))]

    skel_entries, _ = read_index(recs, header["skeleton_index"])
    skeletons = [{"name": name, "frag_count": t[1][0], "start": t[6][0], "length": t[6][1]}
                 for name, t in skel_entries]
    frag_entries, frag_cncx = read_index(recs, header["fragment_index"])
    fragments = [{"insert_pos": int(name), "selector": frag_cncx[t[2][0]], "file": t[3][0],
                  "seq": t[4][0], "start": t[6][0], "length": t[6][1]} for name, t in frag_entries]

    text = _rebuild(flows[0], skeletons, fragments)

    ncx = []
    if header["ncx_index"] != NULL:
        ncx_entries, ncx_cncx = read_index(recs, header["ncx_index"])
        for name, t in ncx_entries:
            ncx.append({"label": ncx_cncx[t[3][0]], "depth": t[4][0], "pos_fid": t[6][0],
                        "offset": t[6][1], "length": t[2][0], "parent": t[21][0] if 21 in t else -1,
                        "pos": t[1][0], "tags": t})

    resources = read_resources(recs, header["first_resource"], header["fdst"])
    return {"version": header["version"], "header": header, "exth": exth, "flows": flows,
            "skeletons": skeletons, "fragments": fragments, "ncx": ncx, "resources": resources,
            "text": text, "raw_text": raw, "records": recs}


def _rebuild(flow0: bytes, skeletons: list[dict], fragments: list[dict]) -> bytes:
    """Raw flow 0 = skeleton i, then its fragments. A fragment's start is relative to the end of its
    skeleton; insert_pos is absolute in the rebuilt text."""
    out = bytearray()
    fi = 0
    for sk in skeletons:
        base = len(out)
        part = bytearray(flow0[sk["start"]:sk["start"] + sk["length"]])
        cursor = sk["start"] + sk["length"]
        for fr in fragments[fi:fi + sk["frag_count"]]:
            assert fr["start"] == cursor - sk["start"] - sk["length"], fr
            at = fr["insert_pos"] - base
            assert 0 <= at <= len(part), fr
            part[at:at] = flow0[cursor:cursor + fr["length"]]
            cursor += fr["length"]
        fi += sk["frag_count"]
        out += part
    assert fi == len(fragments) and len(out) == len(flow0)
    return bytes(out)


def resolve_pos(book: dict, fid: int, off: int) -> int:
    """kindle:pos:fid:F:off:O -> offset into book['text']: fragment F's insert position plus O."""
    return book["fragments"][fid]["insert_pos"] + off
