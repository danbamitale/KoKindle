import hashlib
import re
import struct
import zipfile
from pathlib import Path

import pytest

import kf8_reader
from epub_fixtures import EBOOK_CONVERT, calibre_run, tiny_jpeg

from kokindle_index import kf8


def skeleton(aid: str, title: str = "T") -> bytes:
    return ('<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml"><head>'
            f'<title>{title}</title><meta http-equiv="Content-Type" content="text/html; charset=utf-8"/>'
            '<link rel="stylesheet" type="text/css" href="kindle:flow:0001?mime=text/css"/>'
            f'</head><body aid="{aid}"></body></html>').encode()


def two_chapter_book(**kw) -> kf8.Kf8Book:
    args = dict(
        files=[(skeleton("0"), [b'<h1 aid="1">Chapter One</h1><p aid="2">Alpha text</p>']),
               (skeleton("UGI0"), [b'<h1 aid="UGI1">Chapter Two</h1><p aid="UGI2">Beta text</p>'])],
        css=[b"p { color: red; }"], images=[], fonts=[], ncx=[],
        title="Two Chapters", authors=["Ann", "Bo"], language="en", identifier="kokindle:test-1",
        cover_index=None)
    args.update(kw)
    return kf8.Kf8Book(**args)


def build(book: kf8.Kf8Book) -> dict:
    return kf8_reader.read(kf8.build_kf8(book))


def rebuilt(book: kf8.Kf8Book) -> bytes:
    out = b""
    for skel, frags in book.files:
        at = skel.index(b"</body>")
        out += skel[:at] + b"".join(frags) + skel[at:]
    return out


def test_round_trips_text_and_tables():
    book = two_chapter_book()
    r = build(book)
    assert r["version"] == 8 and r["header"]["min_version"] == 8
    assert r["text"] == rebuilt(book)
    assert r["flows"][1:] == book.css
    assert len(r["skeletons"]) == 2 and [s["frag_count"] for s in r["skeletons"]] == [1, 1]
    assert [f["seq"] for f in r["fragments"]] == [0, 1] and [f["file"] for f in r["fragments"]] == [0, 1]
    assert [f["selector"] for f in r["fragments"]] == ["P-//*[@aid='0']", "P-//*[@aid='UGI0']"]
    assert r["header"]["fdst_count"] == 2 and r["header"]["ncx_index"] == kf8_reader.NULL


def test_long_multibyte_chapter_round_trips():
    """One 10,000-character fragment (25,000 bytes) of 'é漢' spans several 4096-byte text records, and
    record boundaries fall inside characters."""
    long = ("<p>" + "é漢" * 5000 + "</p>").encode()
    book = two_chapter_book(files=[(skeleton("0"), [long]), (skeleton("UGI0"), [b"<p>end</p>"])])
    r = build(book)
    assert r["text"] == rebuilt(book)
    assert ("é漢" * 5000).encode() in r["text"]
    assert len(r["fragments"]) == 2
    assert r["header"]["text_count"] >= 6
    assert any(0x80 <= r["text"][at] < 0xC0 for at in range(4096, len(r["text"]), 4096))


def test_metadata_and_cover_exth():
    jpeg = tiny_jpeg()
    book = two_chapter_book(images=[jpeg, (len(jpeg), lambda: jpeg)], cover_index=2)
    r = build(book)
    e = r["exth"]
    assert e[100] == [b"Ann", b"Bo"] and e[503] == [b"Two Chapters"] and e[524] == [b"en"]
    assert e[501] == [b"PDOC"]
    assert e[113] == [b"kokindle:test-1"] and e[504] == [b"kokindle:test-1"]
    assert struct.unpack(">I", e[201][0])[0] == 1
    assert e[129] == [b"kindle:embed:0002"]
    assert struct.unpack(">I", e[125][0])[0] == 2
    assert e[202] == e[201] and e[203] == [struct.pack(">I", 0)]
    assert e[131] == [struct.pack(">I", 0)] and e[528] == [b"true"]
    assert r["resources"] == [("image", jpeg), ("image", jpeg)]


def test_no_cover_and_no_resources():
    r = build(two_chapter_book())
    assert r["header"]["first_resource"] == kf8_reader.NULL
    assert not {201, 202, 203, 129, 125, 131} & r["exth"].keys()
    assert r["exth"][528] == [b"true"]


def test_header_layout():
    r = build(two_chapter_book())
    h = r["header"]
    assert h["header_length"] == 264 and h["extra_flags"] == 1 and h["compression"] == 1
    assert h["exth_flags"] == 0x50
    recs = r["records"]
    assert recs[h["fdst"]][:4] == b"FDST"
    assert recs[h["flis"]][:4] == b"FLIS" and recs[h["fcis"]][:4] == b"FCIS"
    assert recs[-1] == b"\xe9\x8e\r\n"
    assert recs[h["first_nonbook"]][:4] == b"INDX"
    assert h["first_nonbook"] == h["fragment_index"]
    r0 = recs[0]
    assert r0[-8192:] == bytes(8192)


def test_padding_record_aligns_first_index_record():
    for n in range(4):
        data = kf8.build_kf8(two_chapter_book(css=[b"p{}" + b" " * n]))
        r = kf8_reader.read(data)
        h = r["header"]
        off, = struct.unpack(">I", data[78 + 8 * h["first_nonbook"]:82 + 8 * h["first_nonbook"]])
        assert off % 4 == 0
        pad = r["records"][1 + h["text_count"]:h["first_nonbook"]]
        assert all(p == b"\0" * len(p) and 1 <= len(p) <= 3 for p in pad) and len(pad) <= 1


def test_large_book_splits_skeleton_index():
    n = 2600
    files = [(skeleton(f"{i}"), [f"<h1>H{i}</h1>".encode()]) for i in range(n)]
    r = build(two_chapter_book(files=files))
    recs = r["records"]
    sk = r["header"]["skeleton_index"]
    n_data, = struct.unpack(">I", recs[sk][24:28])
    assert n_data >= 2
    assert all(len(rec) <= 64512 for rec in recs[sk:sk + 1 + n_data])
    assert [s["name"] for s in r["skeletons"]] == [f"SKEL{i:010d}" for i in range(n)]
    assert r["text"] == rebuilt(two_chapter_book(files=files))


def test_cncx_splits_at_the_record_cap():
    strings = [f"label {i} " + "x" * 60 for i in range(2500)]
    recs, refs = kf8._cncx(strings)
    assert len(recs) >= 2 and all(len(r) <= 64512 and len(r) % 4 == 0 for r in recs)
    decoded = kf8_reader._cncx(recs)
    assert [decoded[r] for r in refs] == strings


def test_pos_link_resolves_to_the_offset():
    frags = [b"<p>one</p>", b"<p>two</p>", b"<p>three</p>"]
    book = two_chapter_book(files=[(skeleton("0"), [b"<h1>A</h1>"]), (skeleton("UGI0"), frags)])
    r = build(book)
    body = skeleton("UGI0").index(b"</body>")
    file1_start = len(rebuilt(two_chapter_book(files=book.files[:1])))
    for offset in (body, body + 3, body + len(frags[0]), body + len(frags[0]) + len(frags[1]) + 4):
        link = kf8.pos_link(book, 1, offset)
        m = re.fullmatch(r"kindle:pos:fid:([0-9A-V]{4}):off:([0-9A-V]{10})", link)
        assert m
        assert kf8_reader.resolve_pos(r, int(m[1], 32), int(m[2], 32)) == file1_start + offset
    assert kf8.pos_link(book, 1, body + len(frags[0])).startswith("kindle:pos:fid:0002:")
    assert kf8.pos_link(book, 1, 0) == "kindle:pos:fid:0001:off:0000000000"


@pytest.mark.skipif(not Path(EBOOK_CONVERT).exists(), reason="calibre not installed")
def test_calibre_reads_our_file(tmp_path):
    out = tmp_path / "out.azw3"
    with open(out, "wb") as f:
        kf8.write_kf8(f, two_chapter_book())
    back = tmp_path / "back.epub"
    calibre_run(out, back)
    with zipfile.ZipFile(back) as z:
        html = b"".join(z.read(n) for n in z.namelist() if n.endswith((".html", ".xhtml")))
    for word in (b"Chapter One", b"Alpha text", b"Chapter Two", b"Beta text"):
        assert word in html


@pytest.mark.parametrize("cover_index", [0, 3, -1])
def test_cover_index_must_point_at_an_image(cover_index):
    jpeg = tiny_jpeg()
    with pytest.raises(ValueError, match="cover_index"):
        kf8.build_kf8(two_chapter_book(images=[jpeg, jpeg], cover_index=cover_index))


def test_a_book_needs_files():
    with pytest.raises(ValueError, match="no files"):
        kf8.build_kf8(two_chapter_book(files=[]))


def test_skeleton_body_must_be_empty():
    skel = skeleton("0").replace(b"></body>", b"><p>stray</p></body>")
    with pytest.raises(ValueError, match="not empty"):
        kf8.build_kf8(two_chapter_book(files=[(skel, [b"<p>x</p>"])]))


def test_body_aid_is_not_read_from_data_aid():
    skel = skeleton("0").replace(b'<body aid="0">', b'<body data-aid="7">')
    with pytest.raises(ValueError, match="no aid"):
        kf8.build_kf8(two_chapter_book(files=[(skel, [b"<p>x</p>"])]))
    skel = skeleton("0").replace(b'<body aid="0">', b'<body data-aid="7" aid="5">')
    r = build(two_chapter_book(files=[(skel, [b"<p>x</p>"])]))
    assert r["fragments"][0]["selector"] == "P-//*[@aid='5']"


def test_output_bytes_are_pinned(monkeypatch):
    """Golden digest taken before the PalmDB header was shared with the MOBI6 writer: it must not drift."""
    monkeypatch.setattr("time.time", lambda: 1700000000.0)
    out = kf8.build_kf8(two_chapter_book(images=[tiny_jpeg()], cover_index=1, ncx=[("A", 0, 0, 0), ("B", 1, 1, 0)],
                                         uid=0x12345678))
    assert len(out) == 11369
    assert hashlib.sha256(out).hexdigest() == "6ff3f19880dff069c6420564181a2a01f585e3700679924d10ead0b84844fbc0"


def test_skeleton_without_a_body_tag_is_a_value_error():
    skel = skeleton("0").replace(b'<body aid="0"></body>', b"")
    book = two_chapter_book(files=[(skel, [b"<p>x</p>"])])
    with pytest.raises(ValueError):
        kf8.build_kf8(book)
    with pytest.raises(ValueError):
        kf8.pos_link(book, 0, 0)


def test_skeleton_with_an_unclosed_body_is_a_value_error():
    skel = skeleton("0").replace(b"</body>", b"")
    with pytest.raises(ValueError):
        kf8.build_kf8(two_chapter_book(files=[(skel, [b"<p>x</p>"])]))


@pytest.mark.parametrize("file_index, offset", [(-1, 0), (2, 0), (0, -1)])
def test_pos_link_rejects_a_file_or_offset_outside_the_book(file_index, offset):
    book = two_chapter_book()
    with pytest.raises(ValueError):
        kf8.pos_link(book, file_index, offset)
    with pytest.raises(ValueError):
        kf8.pos_linker(book)(file_index, offset)


def test_pos_link_maps_the_skeleton_head_to_the_first_fragment():
    """Documented, not an error: whole-file links point into the head or at <body>."""
    book = two_chapter_book()
    body = skeleton("UGI0").index(b"</body>")
    assert {kf8.pos_link(book, 1, off) for off in (0, 40, body - 1)} == {"kindle:pos:fid:0001:off:0000000000"}
    with pytest.raises(ValueError):  # past the last fragment: the skeleton tail is not addressable
        kf8.pos_link(book, 1, body + len(book.files[1][1][0]))


def test_unique_id_is_the_given_one_or_derived_from_the_identifier():
    def uid(book):
        data = kf8.build_kf8(book)
        rec0 = struct.unpack(">I", data[78:82])[0]
        return struct.unpack(">I", data[rec0 + 32:rec0 + 36])[0]
    assert uid(two_chapter_book(uid=0xCAFE)) == 0xCAFE
    a = uid(two_chapter_book(identifier="kokindle-a"))
    assert a == uid(two_chapter_book(identifier="kokindle-a")) != 0
    assert a != uid(two_chapter_book(identifier="kokindle-b"))
