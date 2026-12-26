import hashlib
import os
import re
import struct
import tracemalloc
import uuid

import pytest

import kf8_reader
from epub_fixtures import tiny_jpeg, unreadable_member, write_epub, xhtml

from kokindle_index import epub, kf8, kf8_html

IDPF = "http://www.idpf.org/2008/embedding"
ADOBE = "http://ns.adobe.com/pdf/enc#RC"
UID = "urn:uuid:0f1e2d3c-4b5a-6978-8796-a5b4c3d2e1f0"
FONT = b"\x00\x01\x00\x00" + bytes(range(256)) * 8


def xor(data: bytes, key: bytes, n: int) -> bytes:
    head = bytes(b ^ key[i % len(key)] for i, b in enumerate(data[:n]))
    return head + data[n:]


def idpf(data: bytes, uid: str) -> bytes:
    return xor(data, hashlib.sha1("".join(uid.split()).encode()).digest(), 1040)


def adobe(data: bytes, uid: str) -> bytes:
    return xor(data, uuid.UUID(uid.removeprefix("urn:uuid:")).bytes, 1024)


def encryption(*members_algos) -> str:
    return ('<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container" '
            'xmlns:enc="http://www.w3.org/2001/04/xmlenc#">'
            + "".join(f'<enc:EncryptedData><enc:EncryptionMethod Algorithm="{a}"/><enc:CipherData>'
                      f'<enc:CipherReference URI="{m}"/></enc:CipherData></enc:EncryptedData>'
                      for m, a in members_algos) + "</encryption>")


def convert(tmp_path, chapters, **kw):
    with epub.open_epub(write_epub(tmp_path / "b.epub", chapters, **kw)) as b:
        book = kf8_html.build(b)
        return book, kf8_reader.read(kf8.build_kf8(book))


def embeds(css: bytes) -> list[int]:
    return [int(n, 32) for n in re.findall(rb"kindle:embed:([0-9A-V]{4})", css)]


def test_idpf_font_deobfuscates():
    uid = "  urn:uuid:1234  "
    obf = xor(FONT, hashlib.sha1(b"urn:uuid:1234").digest(), 1040)
    assert obf != FONT
    assert kf8_html.deobfuscate(obf, IDPF, uid) == FONT


def test_adobe_font_deobfuscates():
    obf = xor(FONT, bytes.fromhex("0f1e2d3c4b5a69788796a5b4c3d2e1f0"), 1024)
    assert obf[1024:] == FONT[1024:] and obf != FONT
    assert kf8_html.deobfuscate(obf, ADOBE, UID) == FONT


def test_deobfuscate_rejects_unknown_algorithm_and_non_uuid_adobe_key():
    with pytest.raises(ValueError):
        kf8_html.deobfuscate(FONT, "http://example.com/aes", UID)
    with pytest.raises(ValueError):
        kf8_html.deobfuscate(FONT, ADOBE, "isbn:9780000000000")


def test_epub_exposes_uid_and_obfuscated_fonts(tmp_path):
    path = write_epub(tmp_path / "e.epub", {"c.xhtml": xhtml("<p>x</p>")}, identifier=f"  {UID} ",
                      files={"fonts/a b.ttf": b"x"}, encryption=encryption(("OEBPS/fonts/a%20b.ttf", IDPF)))
    with epub.open_epub(path) as b:
        assert b.uid == f"  {UID} "
        assert b.obfuscated == {"OEBPS/fonts/a b.ttf": IDPF}
    with epub.open_epub(write_epub(tmp_path / "p.epub", {"c.xhtml": xhtml("<p>x</p>")})) as b:
        assert b.uid == "" and b.obfuscated == {}


def test_font_face_becomes_font_record(tmp_path):
    css = ('@font-face { font-family: "Pub"; font-weight: bold;\n'
           '  src: local("Pub"), url("../fonts/pub.woff") format("woff"), url(../fonts/pub.ttf) format("truetype"); }\n'
           'p { font-family: "Pub", serif; }')
    book, r = convert(tmp_path, {"text/c.xhtml": xhtml('<p>hi</p><img src="../img/a.jpg"/>',
                                                       '<link rel="stylesheet" href="../css/s.css"/>')},
                      identifier=UID, files={"css/s.css": css.encode(), "img/a.jpg": tiny_jpeg(),
                                             "fonts/pub.ttf": idpf(FONT, UID), "fonts/pub.woff": b"wOFF..."},
                      encryption=encryption(("OEBPS/fonts/pub.ttf", IDPF)))
    assert [k for k, _ in r["resources"]] == ["image", "font"]
    assert r["resources"][1] == ("font", FONT)
    flow = b"".join(r["flows"][1:])
    assert re.search(rb"@font-face\s*\{[^}]*src:\s*url\(kindle:embed:0002\)\s*;", flow)
    assert b'font-family: "Pub"' in flow and b"font-weight: bold" in flow and b"woff" not in flow
    assert embeds(flow) == [2]
    assert struct.unpack(">I", r["exth"][125][0])[0] == 2
    assert r["header"]["exth_flags"] == 0x1050
    rec = next(x for x in r["records"] if x[:4] == b"FONT")
    assert struct.unpack(">IIIII", rec[4:24]) == (len(FONT), 1, 24, 0, 24) and rec[24:26] == b"\x78\xda"
    assert callable(book.fonts[0][1])


def test_fonts_follow_images_and_keep_cover_numbering(tmp_path):
    """Fonts number after every image (calibre's layout), even when CSS names them first."""
    css = b"@font-face { font-family: A; src: url(a.otf); } @font-face { font-family: B; src: url(b.ttf); }"
    otf = b"OTTO" + bytes(300)
    _, r = convert(tmp_path, {"c1.xhtml": xhtml("<p>one</p>", '<style>@font-face { font-family: B; src: url(b.ttf) }</style>'
                                                '<link rel="stylesheet" href="s.css"/>'),
                              "c2.xhtml": xhtml('<p>two</p><img src="i.png"/>', '<link rel="stylesheet" href="s.css"/>')},
                   cover="cover.jpg", files={"cover.jpg": tiny_jpeg(), "s.css": css, "a.otf": otf, "b.ttf": FONT,
                                             "i.png": b"\x89PNG\r\n\x1a\n" + bytes(20)})
    res = r["resources"]
    assert [k for k, _ in res] == ["image", "image", "font", "font"]
    assert res[2:] == [("font", FONT), ("font", otf)]
    assert r["exth"][129] == [b"kindle:embed:0001"] and struct.unpack(">I", r["exth"][125][0])[0] == 4
    assert sorted(embeds(b"".join(r["flows"][1:]))) == [3, 3, 4]


def test_bad_font_drops_its_font_face_only(tmp_path):
    css = (b"@font-face { font-family: W; src: url(w.woff); }"
           b"@font-face { font-family: K; src: url(k.ttf); }"
           b"@font-face { font-family: M; src: url(missing.ttf); }"
           b"@font-face { font-family: G; src: url(g.ttf); } p { color: red; }")
    _, r = convert(tmp_path, {"c.xhtml": xhtml("<p>x</p>", '<link rel="stylesheet" href="s.css"/>')},
                   identifier="isbn:123",
                   files={"s.css": css, "w.woff": b"wOFF" + bytes(50), "k.ttf": FONT, "g.ttf": FONT},
                   encryption=encryption(("OEBPS/k.ttf", ADOBE)))
    flow = b"".join(r["flows"][1:])
    assert flow.count(b"@font-face") == 1 and b"font-family: G" in flow and b"color: red" in flow
    assert [k for k, _ in r["resources"]] == ["font"] and embeds(flow) == [1]
    assert r["header"]["exth_flags"] == 0x1050


def test_wrong_key_is_caught_by_the_font_signature(tmp_path):
    css = b"@font-face { font-family: K; src: url(k.ttf); } p { font-family: K; }"
    _, r = convert(tmp_path, {"c.xhtml": xhtml("<p>x</p>", '<link rel="stylesheet" href="s.css"/>')},
                   identifier="urn:uuid:other", files={"s.css": css, "k.ttf": idpf(FONT, UID)},
                   encryption=encryption(("OEBPS/k.ttf", IDPF)))
    assert r["resources"] == [] and b"@font-face" not in b"".join(r["flows"][1:])
    assert r["header"]["exth_flags"] == 0x50


def test_write_kf8_streams_font_records():
    skel = b'<html><head></head><body aid="0"></body></html>'
    rec = kf8.font_record(FONT)
    reads = []
    book = kf8.Kf8Book(files=[(skel, [b"<p>x</p>"])], fonts=[(len(rec), lambda: reads.append(1) or rec)])
    r = kf8_reader.read(kf8.build_kf8(book))
    assert r["resources"] == [("font", FONT)] and reads == [1]
    bad = kf8.Kf8Book(files=[(skel, [b"<p>x</p>"])], fonts=[(len(rec) + 1, lambda: rec)])
    with pytest.raises(ValueError, match="size changed"):
        kf8.build_kf8(bad)


def test_later_src_declaration_is_used_when_the_first_is_unusable(tmp_path):
    css = b"@font-face { font-family: E; src: url(e.eot); src: url(e.eot?#iefix) format('eot'), url(e.ttf); }"
    _, r = convert(tmp_path, {"c.xhtml": xhtml("<p>x</p>", '<link rel="stylesheet" href="s.css"/>')},
                   files={"s.css": css, "e.eot": b"\x00" * 60, "e.ttf": FONT})
    flow = b"".join(r["flows"][1:])
    assert r["resources"] == [("font", FONT)]
    assert flow.count(b"src:") == 1 and b"eot" not in flow and b"font-family: E" in flow


def test_ttcf_collection_is_not_embedded(tmp_path):
    css = b"@font-face { font-family: C; src: url(c.ttc); } p { font-family: C; }"
    _, r = convert(tmp_path, {"c.xhtml": xhtml("<p>x</p>", '<link rel="stylesheet" href="s.css"/>')},
                   files={"s.css": css, "c.ttc": b"ttcf" + bytes(100)})
    assert r["resources"] == [] and b"@font-face" not in b"".join(r["flows"][1:])


def test_adobe_font_uses_another_uuid_identifier_when_the_unique_one_is_not_a_uuid(tmp_path):
    css = b"@font-face { font-family: K; src: url(k.ttf); } p { font-family: K; }"
    _, r = convert(tmp_path, {"c.xhtml": xhtml("<p>x</p>", '<link rel="stylesheet" href="s.css"/>')},
                   identifier="isbn:9780000000000", extra_identifiers=("other", UID),
                   files={"s.css": css, "k.ttf": adobe(FONT, UID)},
                   encryption=encryption(("OEBPS/k.ttf", ADOBE)))
    assert r["resources"] == [("font", FONT)]


def test_idpf_font_falls_back_to_another_identifier(tmp_path):
    css = b"@font-face { font-family: K; src: url(k.ttf); } p { font-family: K; }"
    _, r = convert(tmp_path, {"c.xhtml": xhtml("<p>x</p>", '<link rel="stylesheet" href="s.css"/>')},
                   identifier="urn:isbn:1", extra_identifiers=(UID,),
                   files={"s.css": css, "k.ttf": idpf(FONT, UID)},
                   encryption=encryption(("OEBPS/k.ttf", IDPF)))
    assert r["resources"] == [("font", FONT)]


@pytest.mark.parametrize("kw", [{"method": 9}, {"encrypted": True}], ids=["deflate64", "encrypted"])
def test_unreadable_zip_members_drop_the_font_and_the_image(tmp_path, kw):
    css = b"@font-face { font-family: K; src: url(k.ttf); } p { font-family: K; }"
    path = write_epub(tmp_path / "b.epub", {"c.xhtml": xhtml('<p>x</p><img src="a.jpg"/><img src="b.jpg"/>',
                                                             '<link rel="stylesheet" href="s.css"/>')},
                      files={"s.css": css, "k.ttf": FONT, "a.jpg": tiny_jpeg(), "b.jpg": tiny_jpeg()})
    unreadable_member(path, "OEBPS/k.ttf", **kw)
    unreadable_member(path, "OEBPS/a.jpg", **kw)
    with epub.open_epub(path) as b:
        r = kf8_reader.read(kf8.build_kf8(kf8_html.build(b)))
    assert [k for k, _ in r["resources"]] == ["image"] and b"@font-face" not in b"".join(r["flows"][1:])


def test_font_record_building_holds_about_two_copies(tmp_path):
    size = 2_000_000
    font = b"\x00\x01\x00\x00" + os.urandom(size)
    css = b"@font-face { font-family: K; src: url(k.ttf); } p { font-family: K; }"
    path = write_epub(tmp_path / "b.epub", {"c.xhtml": xhtml("<p>x</p>", '<link rel="stylesheet" href="s.css"/>')},
                      identifier=UID, files={"s.css": css, "k.ttf": idpf(font, UID)},
                      encryption=encryption(("OEBPS/k.ttf", IDPF)))
    with epub.open_epub(path) as b:
        conv = kf8_html._Converter(b)
        tracemalloc.start()
        try:
            rec = conv._font_record("OEBPS/k.ttf")
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
    assert rec[:4] == b"FONT" and len(rec) > size
    assert peak < 2.3 * size, peak / size
