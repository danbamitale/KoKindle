"""Minimal MOBI6 reader for tests: just enough to check what mobi.py writes."""
import struct


def read(data: bytes) -> dict:
    name = data[:32].split(b"\0")[0].decode()
    typ, creator = data[60:64], data[64:68]
    n = struct.unpack(">H", data[76:78])[0]
    offs = [struct.unpack(">I", data[78 + 8 * i:82 + 8 * i])[0] for i in range(n)] + [len(data)]
    recs = [data[offs[i]:offs[i + 1]] for i in range(n)]
    r0 = recs[0]
    comp, _, text_len, text_count, rec_size, enc = struct.unpack(">HHIHHH", r0[:14])
    assert r0[16:20] == b"MOBI"
    hdr_len, mobi_type, encoding, _uid, version = struct.unpack(">IIIII", r0[20:40])
    first_nonbook, = struct.unpack(">I", r0[0x50:0x54])
    name_off, name_len = struct.unpack(">II", r0[0x54:0x5C])
    first_image, = struct.unpack(">I", r0[0x6C:0x70])
    exth_flags, = struct.unpack(">I", r0[0x80:0x84])
    extra_flags, = struct.unpack(">H", r0[0xF2:0xF4])
    exth = {}
    if exth_flags & 0x40:
        e = 16 + hdr_len
        assert r0[e:e + 4] == b"EXTH"
        count, = struct.unpack(">I", r0[e + 8:e + 12])
        p = e + 12
        for _ in range(count):
            t, ln = struct.unpack(">II", r0[p:p + 8])
            exth.setdefault(t, []).append(r0[p + 8:p + ln])
            p += ln
    text = b""
    for rec in recs[1:1 + text_count]:
        if extra_flags & 1:
            rec = rec[:len(rec) - ((rec[-1] & 3) + 1)]
        text += rec
    return {
        "name": name, "type": typ, "creator": creator, "records": recs, "compression": comp,
        "text_length": text_len, "text_count": text_count, "record_size": rec_size, "encryption": enc,
        "header_length": hdr_len, "mobi_type": mobi_type, "encoding": encoding, "version": version,
        "first_nonbook": first_nonbook, "first_image": first_image, "exth_flags": exth_flags,
        "extra_flags": extra_flags, "exth": exth, "full_name": r0[name_off:name_off + name_len].decode(),
        "text": text,
    }
