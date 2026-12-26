import hashlib
import struct

from mobi_reader import read
from epub_fixtures import tiny_jpeg

from kokindle_index import mobi


def build(html="<html><body><p>Hello</p></body></html>", images=(), **kw):
    args = {"title": "A Book", "authors": ["Ann", "Bo"], "language": "en", "cover_index": None}
    args.update(kw)
    return read(mobi.build_mobi(html.encode(), list(images), **args))


def test_header_identifies_an_uncompressed_utf8_mobi6_book():
    m = build()
    assert (m["type"], m["creator"]) == (b"BOOK", b"MOBI")
    assert (m["compression"], m["record_size"], m["encryption"]) == (1, 4096, 0)
    assert (m["mobi_type"], m["encoding"], m["version"], m["header_length"]) == (2, 65001, 6, 232)
    assert m["exth_flags"] & 0x40 and m["extra_flags"] == 1


def test_text_round_trips_across_records_with_a_split_multibyte_char():
    body = "x" * 4095 + "é" + "y" * 5000 + "€"
    html = f"<html><body>{body}</body></html>"
    m = build(html)
    assert m["text_length"] == len(html.encode())
    assert m["text_count"] == -(-len(html.encode()) // 4096)
    assert m["text"].decode() == html
    assert all(len(r) - ((r[-1] & 3) + 1) <= 4096 for r in m["records"][1:1 + m["text_count"]])


def test_metadata_goes_to_exth_and_full_name():
    m = build(title="Ender's Game — Ü", authors=["Orson Scott Card"], language="de")
    assert m["full_name"] == "Ender's Game — Ü"
    assert m["exth"][503] == ["Ender's Game — Ü".encode()]
    assert m["exth"][100] == [b"Orson Scott Card"]
    assert m["exth"][524] == [b"de"]
    assert m["name"] == "Enders_Game"[:31] or m["name"].isascii()
    assert len(m["name"].encode()) <= 31


def test_images_follow_text_and_cover_offset_is_relative():
    imgs = [b"\xff\xd8img1", b"\x89PNGimg2"]
    m = build(images=imgs, cover_index=2)
    fi = m["first_image"]
    assert fi == m["first_nonbook"] == 1 + m["text_count"]
    assert m["records"][fi:fi + 2] == imgs
    assert m["exth"][201] == [struct.pack(">I", 1)]
    assert m["exth"][202] == [struct.pack(">I", 1)]


def test_trailer_records_are_flis_fcis_eof():
    m = build()
    assert m["records"][-3][:4] == b"FLIS"
    assert m["records"][-2][:4] == b"FCIS"
    assert m["records"][-1] == b"\xe9\x8e\x0d\x0a"


def test_identifier_and_document_type_are_written():
    m = build(identifier="abc-123")
    assert m["exth"][113] == [b"abc-123"] and m["exth"][504] == [b"abc-123"]
    assert m["exth"][501] == [b"PDOC"]
    assert 113 not in build()["exth"]


def test_streamed_write_matches_build_and_reads_lazy_images_once_in_order(monkeypatch):
    import io
    monkeypatch.setattr(mobi.time, "time", lambda: 1_800_000_000)
    calls = []
    lazy = [(3, lambda: calls.append(1) or b"abc"), (2, lambda: calls.append(2) or b"de")]
    buf = io.BytesIO()
    kw = dict(title="T", authors=["A"], cover_index=1)
    mobi.write_mobi(buf, b"<html>x</html>", lazy, **kw)
    assert calls == [1, 2]
    assert buf.getvalue() == mobi.build_mobi(b"<html>x</html>", [b"abc", b"de"], **kw)


def test_lazy_image_with_wrong_size_is_an_error():
    import io
    import pytest
    with pytest.raises(ValueError):
        mobi.write_mobi(io.BytesIO(), b"x", [(5, lambda: b"abc")], title="T", authors=[])


def test_start_offset_goes_to_exth_116():
    m = build(start=1234)
    assert m["exth"][116] == [struct.pack(">I", 1234)]
    assert 116 not in build()["exth"]


def test_output_bytes_are_pinned(monkeypatch):
    """Golden digest taken before the PalmDB header was shared with the KF8 writer: it must not drift."""
    monkeypatch.setattr("time.time", lambda: 1700000000.0)
    html = "<html><body>" + "<p>Héllo wörld</p>" * 400 + "</body></html>"
    out = mobi.build_mobi(html.encode(), [tiny_jpeg(), tiny_jpeg()], title="Golden: Book!",
                          authors=["Ann", "Bo"], language="en", cover_index=1, identifier="kokindle-x", start=42,
                          uid=0x12345678)
    assert len(out) == 8950
    assert hashlib.sha256(out).hexdigest() == "9fc7e71985555f8a2412b138aae6cf381c08d9c60db69df8593c9f512bb112a5"


def _uid(data: bytes) -> int:
    rec0 = struct.unpack(">I", data[78:82])[0]
    return struct.unpack(">I", data[rec0 + 32:rec0 + 36])[0]


def test_unique_id_is_the_given_one_or_derived_from_the_identifier():
    html = b"<html><body>x</body></html>"
    assert _uid(mobi.build_mobi(html, [], title="T", authors=[], uid=0xCAFE)) == 0xCAFE
    a = mobi.build_mobi(html, [], title="T", authors=[], identifier="kokindle-a")
    assert _uid(a) == _uid(mobi.build_mobi(html, [], title="T", authors=[], identifier="kokindle-a")) != 0
    assert _uid(a) != _uid(mobi.build_mobi(html, [], title="T", authors=[], identifier="kokindle-b"))


def test_uid_for_is_sha1_based_unsigned_and_never_zero():
    assert mobi.uid_for("abc") == int.from_bytes(hashlib.sha1(b"abc").digest()[:4], "big")
    assert 0 < mobi.uid_for("abc") < 2 ** 32 and mobi.uid_for("abc") != mobi.uid_for("abd")
