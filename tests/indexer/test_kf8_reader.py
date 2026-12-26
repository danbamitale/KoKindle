import re
import struct
import zlib

import pytest

import kf8_reader
from epub_fixtures import calibre_azw3, tiny_jpeg, write_epub, xhtml

NCX = ('<?xml version="1.0"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1"><head/>'
       '<docTitle><text>Book</text></docTitle><navMap>'
       '<navPoint id="n1" playOrder="1"><navLabel><text>Chapter One</text></navLabel><content src="ch1.xhtml"/></navPoint>'
       '<navPoint id="n2" playOrder="2"><navLabel><text>Chapter Two</text></navLabel><content src="ch2.xhtml"/></navPoint>'
       '</navMap></ncx>')
HEAD = '<link rel="stylesheet" type="text/css" href="s.css"/>'


def calibre_book(tmp_path, cover=None, **extra_files):
    files = {"img.jpg": tiny_jpeg(), "s.css": b"p { color: red; }", **extra_files}
    epub = write_epub(tmp_path / "in.epub", {
        "ch1.xhtml": xhtml('<h1>Chapter One</h1><p>Alpha text <a href="ch2.xhtml#b">go</a></p>'
                           '<p><img src="img.jpg" alt="i"/></p>', HEAD),
        "ch2.xhtml": xhtml('<h1>Chapter Two</h1><p>Filler.</p><p id="b">Beta text</p>', HEAD),
    }, ncx=NCX, files=files, cover=cover)
    out = calibre_azw3(epub, tmp_path / "out.azw3")
    if out is None:
        pytest.skip("calibre not installed")
    return kf8_reader.read(out.read_bytes())


def test_reads_calibre_output(tmp_path):
    book = calibre_book(tmp_path)
    text = book["text"]
    assert book["version"] == 8
    assert b"Alpha text" in text and b"Beta text" in text
    assert [e["label"] for e in book["ncx"]] == ["Chapter One", "Chapter Two"]
    assert sum(k == "image" for k, _ in book["resources"]) == 1

    fid, off = re.search(rb'href="kindle:pos:fid:([0-9A-V]{4}):off:([0-9A-V]{10})"', text).groups()
    pos = kf8_reader.resolve_pos(book, int(fid, 32), int(off, 32))
    beta = text.index(b"Beta text")
    assert pos <= beta
    element = text[pos:beta]
    assert element.startswith(b"<") and b"</" not in element


def test_ncx_positions_land_on_chapter_headings(tmp_path):
    book = calibre_book(tmp_path)
    for entry, word in zip(book["ncx"], (b"Chapter One", b"Chapter Two")):
        pos = kf8_reader.resolve_pos(book, entry["pos_fid"], entry["offset"])
        assert word in book["text"][pos:pos + 200]


def test_reads_embedded_font(tmp_path):
    font = b"\x00\x01\x00\x00" + bytes(range(256)) * 4
    files = {"f.ttf": font, "s.css": b'@font-face { font-family: F; src: url(f.ttf); } p { font-family: F; }'}
    book = calibre_book(tmp_path, **files)
    fonts = [d for k, d in book["resources"] if k == "font"]
    assert fonts == [font]
    assert any(b"kindle:embed:0002" in f for f in book["flows"][1:])


def test_resource_numbering_counts_every_record_up_to_fdst():
    """The range ends at the header's FDST index: a resource that begins with a section magic stays in."""
    font = b"OTTO" + b"\x01" * 50
    font_rec = b"FONT" + struct.pack(">IIIII", len(font), 1, 24, 0, 24) + zlib.compress(font)
    recs = [b"r0", b"\xff\xd8a", b"kindle:placeholder", b"", font_rec, b"FLIS-looking", b"\x89PNG\r\n\x1a\nb", b"FDST",
            b"\xff\xd8x"]
    res = kf8_reader.read_resources(recs, 1, 7)
    assert res == [("image", b"\xff\xd8a"), ("other", b"kindle:placeholder"), ("other", b""),
                   ("font", font), ("other", b"FLIS-looking"), ("image", b"\x89PNG\r\n\x1a\nb")]
    assert kf8_reader.read_resources(recs, kf8_reader.NULL, 7) == []


def test_kindle_embed_numbers_match_calibre_resources(tmp_path):
    font = b"\x00\x01\x00\x00" + bytes(range(256))
    files = {"cover.jpg": tiny_jpeg(), "f.ttf": font,
             "s.css": b"@font-face { font-family: F; src: url(f.ttf); } p { font-family: F; }"}
    book = calibre_book(tmp_path, cover="cover.jpg", **files)
    res = book["resources"]
    cover_n = int(book["exth"][129][0].removeprefix(b"kindle:embed:"), 32)
    assert res[cover_n - 1][0] == "image" and struct.unpack(">I", book["exth"][201][0])[0] == cover_n - 1
    assert res[struct.unpack(">I", book["exth"][202][0])[0]][0] == "image"
    assert [book["exth"][k] for k in (203, 131, 528)] == [[bytes(4)], [bytes(4)], [b"true"]]  # as in test_kf8
    assert struct.unpack(">I", book["exth"][125][0])[0] == len(res)
    css = b"".join(book["flows"][1:])
    for n in {int(m, 32) for m in re.findall(rb"kindle:embed:([0-9A-V]{4})", css)}:
        assert res[n - 1] == ("font", font)
    for n in {int(m, 32) for m in re.findall(rb"kindle:embed:([0-9A-V]{4})\?mime=image/", book["text"])}:
        assert res[n - 1][0] == "image"


@pytest.mark.slow
def test_large_book_splits_index_records(tmp_path):
    """Calibre splits its skeleton index only at about 2000 spine files (1500 no longer splits), so the ~5 s conversion cannot shrink."""
    n = 2200
    label = "A long chapter label to fill the CNCX records {}"
    ncx = ('<?xml version="1.0"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1"><head/>'
           '<docTitle><text>B</text></docTitle><navMap>'
           + "".join(f'<navPoint id="n{i}" playOrder="{i + 1}"><navLabel><text>{label.format(i)}</text></navLabel>'
                     f'<content src="c{i}.xhtml"/></navPoint>' for i in range(n)) + "</navMap></ncx>")
    epub = write_epub(tmp_path / "big.epub", {f"c{i}.xhtml": xhtml(f"<h1>H{i}</h1><p>t{i}</p>") for i in range(n)},
                      ncx=ncx)
    out = calibre_azw3(epub, tmp_path / "big.azw3")
    if out is None:
        pytest.skip("calibre not installed")
    book = kf8_reader.read(out.read_bytes())
    recs = book["records"]

    def counts(first):
        return [struct.unpack(">I", recs[first][o:o + 4])[0] for o in (24, 52)]

    assert counts(book["header"]["skeleton_index"])[0] >= 2
    assert counts(book["header"]["ncx_index"])[1] >= 2
    assert [s["name"] for s in book["skeletons"]] == [f"SKEL{i:010d}" for i in range(n)]
    assert [e["label"] for e in book["ncx"]] == [label.format(i) for i in range(n)]
    names = [name for name, _ in kf8_reader.read_index(recs, book["header"]["ncx_index"])[0]]
    assert names == [f"{i:03X}" for i in range(n)]
    for i in (0, 1500, n - 1):
        pos = kf8_reader.resolve_pos(book, book["ncx"][i]["pos_fid"], book["ncx"][i]["offset"])
        assert book["text"][pos:].startswith(b"<h1") and f">H{i}<".encode() in book["text"][pos:pos + 80]


def test_palmdoc_decoder_handles_every_token_kind():
    """Literal, space+char (0xC0-0xFF), raw run (1-8), and a back-reference whose copy overlaps itself."""
    packed = b"Hi" + b"\xf4" + b"\x03\x01\x80\xff" + bytes([0x80, 0x22])
    assert kf8_reader._palmdoc(packed) == b"Hi t\x01\x80\xfft\x01\x80\xfft"
    assert kf8_reader._palmdoc(b"") == b""
    assert kf8_reader._palmdoc(b"ab" + bytes([0x80, 0x0B]) + b"\x00") == b"a" + b"b" * 7 + b"\x00"  # dist 1, len 6


def test_palmdoc_decoder_matches_calibre_compression(tmp_path):
    epub = write_epub(tmp_path / "in.epub", {
        "ch1.xhtml": xhtml("".join(f"<p>Paragraph {i} of the same words again and again, with a caf\u00e9.</p>"
                                   for i in range(300)), HEAD)}, ncx=NCX, files={"s.css": b"p { color: red; }"})
    plain = calibre_azw3(epub, tmp_path / "plain.azw3")
    packed = calibre_azw3(epub, tmp_path / "packed.azw3", compress=True)
    if plain is None:
        pytest.skip("calibre not installed")
    a, b = kf8_reader.read(plain.read_bytes()), kf8_reader.read(packed.read_bytes())
    assert a["header"]["compression"] == 1 and b["header"]["compression"] == 2
    assert len(packed.read_bytes()) < len(plain.read_bytes()) and b["text"] == a["text"]
