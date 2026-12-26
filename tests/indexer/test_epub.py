import pytest
from epub_fixtures import write_epub, xhtml

from kokindle_index import epub
from kokindle_index.config import IndexerError

NCX = ('<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/"><navMap>'
       '<navPoint><navLabel><text>One</text></navLabel><content src="text/ch%201.xhtml"/>'
       '<navPoint><navLabel><text>One A</text></navLabel><content src="text/ch%201.xhtml#a"/></navPoint></navPoint>'
       '<navPoint><navLabel><text>Two</text></navLabel><content src="text/ch2.xhtml"/></navPoint>'
       '</navMap></ncx>')
NAV = xhtml('<nav xmlns:epub="http://www.idpf.org/2007/ops" epub:type="toc"><ol>'
            '<li><a href="text/ch%201.xhtml">One</a><ol><li><a href="text/ch%201.xhtml#a">One A</a></li></ol></li>'
            '<li><a href="text/ch2.xhtml">Two</a></li></ol></nav>')
CHAPTERS = {"text/ch 1.xhtml": xhtml("<p>one</p>"), "text/ch2.xhtml": xhtml("<p>two</p>")}


def test_reads_metadata_spine_and_ncx_toc(tmp_path):
    p = write_epub(tmp_path / "b.epub", CHAPTERS, title="T", creators=("Ann", "Bo"), language="fr", ncx=NCX)
    with epub.open_epub(p) as b:
        assert (b.title, b.authors, b.language) == ("T", ["Ann", "Bo"], "fr")
        assert b.spine == ["OEBPS/text/ch 1.xhtml", "OEBPS/text/ch2.xhtml"]
        assert b.toc == [("One", 0, "OEBPS/text/ch 1.xhtml", ""), ("One A", 1, "OEBPS/text/ch 1.xhtml", "a"),
                         ("Two", 0, "OEBPS/text/ch2.xhtml", "")]
        assert b.read("OEBPS/text/ch2.xhtml").startswith(b"<?xml")


def test_epub3_nav_toc_wins_and_cover_is_found(tmp_path):
    p = write_epub(tmp_path / "b.epub", CHAPTERS, nav=NAV, ncx=NCX,
                   files={"img/c.jpg": b"\xff\xd8x"}, cover="img/c.jpg")
    with epub.open_epub(p) as b:
        assert [t[0] for t in b.toc] == ["One", "One A", "Two"]
        assert b.cover == "OEBPS/img/c.jpg"
        assert b.media_type("OEBPS/img/c.jpg") == "image/jpeg"


def test_resolve_handles_relative_and_encoded_hrefs(tmp_path):
    p = write_epub(tmp_path / "b.epub", CHAPTERS)
    with epub.open_epub(p) as b:
        assert b.resolve("OEBPS/text/ch2.xhtml", "../img/a%20b.png") == ("OEBPS/img/a b.png", "")
        assert b.resolve("OEBPS/text/ch2.xhtml", "ch%201.xhtml#x") == ("OEBPS/text/ch 1.xhtml", "x")
        assert b.resolve("OEBPS/text/ch2.xhtml", "#y") == ("OEBPS/text/ch2.xhtml", "y")
        assert b.resolve("OEBPS/text/ch2.xhtml", "https://example.com/") is None


def test_drm_is_refused_but_font_obfuscation_is_not(tmp_path):
    drm = ('<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container" '
           'xmlns:enc="http://www.w3.org/2001/04/xmlenc#"><enc:EncryptedData>'
           '<enc:EncryptionMethod Algorithm="http://www.w3.org/2001/04/xmlenc#aes128-cbc"/>'
           '<enc:CipherData><enc:CipherReference URI="OEBPS/text/ch2.xhtml"/></enc:CipherData>'
           '</enc:EncryptedData></encryption>')
    with pytest.raises(IndexerError, match="^DRM-protected EPUB"):
        epub.open_epub(write_epub(tmp_path / "d.epub", CHAPTERS, encryption=drm))
    fonts = drm.replace("http://www.w3.org/2001/04/xmlenc#aes128-cbc", "http://www.idpf.org/2008/embedding")
    with epub.open_epub(write_epub(tmp_path / "f.epub", CHAPTERS, encryption=fonts)) as b:
        assert len(b.spine) == 2


def test_not_an_epub(tmp_path):
    bad = tmp_path / "x.epub"
    bad.write_bytes(b"nope")
    with pytest.raises(IndexerError, match="^not a readable EPUB"):
        epub.open_epub(bad)


def test_start_prefers_guide_then_landmarks_then_first_non_front_matter_toc_entry(tmp_path):
    chapters = {"cover.xhtml": xhtml("<p>c</p>"), "ch1.xhtml": xhtml("<p>one</p>"), "ch2.xhtml": xhtml("<p>2</p>")}
    toc_ncx = ('<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/"><navMap>'
               '<navPoint><navLabel><text>Cover</text></navLabel><content src="cover.xhtml"/></navPoint>'
               '<navPoint><navLabel><text>Title Page</text></navLabel><content src="cover.xhtml"/></navPoint>'
               '<navPoint><navLabel><text>About the Author</text></navLabel><content src="cover.xhtml"/></navPoint>'
               '<navPoint><navLabel><text>Books by Ann</text></navLabel><content src="cover.xhtml"/></navPoint>'
               '<navPoint><navLabel><text>Chapter 1</text></navLabel><content src="ch1.xhtml"/></navPoint>'
               '</navMap></ncx>')
    with epub.open_epub(write_epub(tmp_path / "a.epub", chapters, ncx=toc_ncx)) as b:
        assert b.start == ("OEBPS/ch1.xhtml", "")
    guide = '<reference type="text" href="ch2.xhtml#s"/>'
    with epub.open_epub(write_epub(tmp_path / "b.epub", chapters, ncx=toc_ncx, guide=guide)) as b:
        assert b.start == ("OEBPS/ch2.xhtml", "s")
    nav = xhtml('<nav xmlns:epub="http://www.idpf.org/2007/ops" epub:type="toc"><ol><li><a href="cover.xhtml">Cover</a>'
                '</li></ol></nav><nav epub:type="landmarks"><ol><li><a epub:type="cover" href="cover.xhtml">C</a></li>'
                '<li><a epub:type="bodymatter" href="ch2.xhtml">Start</a></li></ol></nav>')
    with epub.open_epub(write_epub(tmp_path / "c.epub", chapters, nav=nav)) as b:
        assert b.start == ("OEBPS/ch2.xhtml", "")
        assert [t[0] for t in b.toc] == ["Cover"]
    with epub.open_epub(write_epub(tmp_path / "d.epub", chapters)) as b:
        assert b.start == ("OEBPS/cover.xhtml", "")


def test_front_matter_matches_whole_labels_only():
    fm = epub._FRONT_MATTER
    for label in ("Cover", "Title Page", "Copyright", "Contents", "Also by Ann Leckie", "About the Authors",
                  "Books by Chinua Achebe", "Praise for Mercy", "Acknowledgments"):
        assert fm.fullmatch(label.strip()), label
    for label in ("Covered in Ash", "Coverage", "Title Fight", "Praiseworthy", "Chapter 1"):
        assert not fm.fullmatch(label), label


def test_utf16_chapters_decode(tmp_path):
    from kokindle_index import mobi_html
    body = '<?xml version="1.0"?><html><body><p>héllo</p></body></html>'.encode("utf-16")
    with epub.open_epub(write_epub(tmp_path / "u.epub", {"c.xhtml": body})) as b:
        html = mobi_html.flatten(b)[0]
    assert "<p>héllo</p>".encode() in html
