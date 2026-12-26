import re
import zipfile
from pathlib import Path

import pytest

import kf8_reader
from epub_fixtures import EBOOK_CONVERT, calibre_run, tiny_jpeg, write_epub, xhtml

from kokindle_index import epub, kf8, kf8_html

NAV = xhtml('<nav xmlns:epub="http://www.idpf.org/2007/ops" epub:type="toc"><ol>'
            '<li><a href="ch1.xhtml">Chapter One</a></li><li><a href="ch2.xhtml#sec">Section Two</a></li></ol></nav>')
POS = re.compile(rb'href="kindle:pos:fid:([0-9A-V]{4}):off:([0-9A-V]{10})"')


def convert(tmp_path, chapters, **kw):
    """(Kf8Book, reader dict)."""
    with epub.open_epub(write_epub(tmp_path / "b.epub", chapters, **kw)) as b:
        book = kf8_html.build(b)
        data = kf8.build_kf8(book)
    return book, kf8_reader.read(data)


def links(r) -> list[bytes]:
    """Text at each kindle:pos link target, in document order."""
    return [r["text"][kf8_reader.resolve_pos(r, int(f, 32), int(o, 32)):][:60] for f, o in POS.findall(r["text"])]


def file_starts(r) -> list[bytes]:
    return [r["text"][f["insert_pos"]:][:60] for f in r["fragments"] if f["start"] == 0]


def test_links_land_on_their_target(tmp_path):
    book, r = convert(tmp_path, {
        "ch1.xhtml": xhtml('<p><a href="ch2.xhtml#sec">go</a> <a href="#here">back</a></p><p id="here">Here</p>'),
        "ch2.xhtml": xhtml('<p>intro</p><h2 id="sec">Sec</h2>'),
    }, nav=NAV)
    targets = links(r)
    assert len(targets) == 2
    assert re.match(rb'<h2 [^>]*id="sec"[^>]*>Sec</h2>', targets[0])
    assert re.match(rb'<p [^>]*id="here"[^>]*>Here', targets[1])
    assert [(label, file) for label, _, file, _ in book.ncx] == [("Chapter One", 0), ("Section Two", 1)]
    sec = book.ncx[1][3]
    skel, frags = book.files[1]
    assert (skel[:skel.index(b"</body>")] + b"".join(frags))[sec:].startswith(b"<h2 ")


def test_missing_anchor_and_outside_links_go_to_file_start(tmp_path):
    _, r = convert(tmp_path, {
        "ch1.xhtml": xhtml('<p>one <a href="ch2.xhtml#nope">a</a> <a href="extra.xhtml#x">b</a>'
                           ' <a href="ch2.xhtml">c</a> <a href="https://x.org/">web</a></p>'),
        "ch2.xhtml": xhtml("<p>two</p>"),
    }, files={"extra.xhtml": xhtml('<p id="x">not in spine</p>').encode()})
    starts = file_starts(r)
    assert links(r) == [starts[1], starts[0], starts[1]]
    assert starts[0].startswith(b"<p ") and b"one" in starts[0] and starts[1].startswith(b"<p ") and b"two" in starts[1]
    assert not re.search(rb'href="[^"]*\.xhtml', r["text"])
    assert b'href="https://x.org/"' in r["text"]


def test_images_and_css_become_resources_and_flows(tmp_path):
    jpeg = tiny_jpeg()
    css = b'@import url("other.css");\n@charset "utf-8";\np { background: url(../img/a.png) } .x { color: red }'
    book, r = convert(tmp_path, {
        "text/ch1.xhtml": xhtml('<p><img src="../img/c.jpg" alt="c"/><img src="../img/missing.jpg"/><img alt="nosrc"/></p>'
                                '<p style="background:url(\'../img/a.png\')">s</p>',
                                '<link rel="stylesheet" type="text/css" href="../css/s.css"/>'
                                '<style>h1 { color: blue }</style>'),
        "text/ch2.xhtml": xhtml('<p><img src="../img/c.jpg"/></p>', '<link rel="stylesheet" href="../css/s.css"/>'),
    }, files={"img/c.jpg": jpeg, "img/a.png": b"\x89PNG\r\n\x1a\nA", "css/s.css": css, "css/other.css": b"i{}"})
    text = r["text"]
    assert text.count(b'src="kindle:embed:0001?mime=image/jpeg"') == 2 and b"missing" not in text and b"nosrc" not in text
    assert r["resources"] == [("image", jpeg), ("image", b"\x89PNG\r\n\x1a\nA")]
    assert b"url(kindle:embed:0002?mime=image/png)" in text
    skel0, skel1 = (s for s, _ in book.files)
    assert b'<link rel="stylesheet" type="text/css" href="kindle:flow:0001?mime=text/css"/>' in skel0
    assert b'href="kindle:flow:0002?mime=text/css"' in skel0
    assert b'href="kindle:flow:0001?mime=text/css"' in skel1 and b"0002" not in skel1
    flows = r["flows"][1:]
    assert len(flows) == 2
    assert b"@import" not in flows[0] and b"@charset" not in flows[0] and b"other.css" not in flows[0]
    assert b"url(kindle:embed:0002?mime=image/png)" in flows[0] and b".x { color: red }" in flows[0]
    assert flows[1] == b"h1 { color: blue }"
    assert b"<style" not in text and b"s.css" not in text


def test_scripts_forms_media_are_dropped(tmp_path):
    _, r = convert(tmp_path, {
        "ch1.xhtml": xhtml('<p onclick="x()">KEEP1</p><script>evil()</script><noscript><p>n</noscript>'
                           '<form action="/x"><input type="text"/><button>Push</button><select><option>o</option>'
                           '</select><textarea>t</textarea></form><video src="v.mp4"><track src="a"/>vid</video>'
                           '<audio src="a.mp3">aud</audio><iframe src="x.html">ifr</iframe>'
                           '<object data="x"><param name="a" value="b"/>obj</object><embed src="x"/><canvas>cv</canvas>'
                           '<p epub:type="footnote" xmlns:epub="http://www.idpf.org/2007/ops">KEEP2</p>'),
    })
    body = r["text"][r["text"].index(b"<body"):]
    for gone in (b"evil", b"<script", b"<noscript", b"<form", b"<input", b"Push", b"<select", b"<textarea",
                 b"<video", b"vid", b"<audio", b"aud", b"<iframe", b"ifr", b"<object", b"obj", b"<embed",
                 b"<canvas", b"cv", b"onclick", b"epub:type"):
        assert gone not in body, gone
    assert b">KEEP1</p>" in body and b">KEEP2</p>" in body


def test_aids_are_unique_and_skeletons_hold_the_head(tmp_path):
    book, r = convert(tmp_path, {
        "ch1.xhtml": xhtml('<section><h1>T &amp; U</h1><p aid="zz">a<br/>b</p><ul><li>x</li></ul></section>',
                           "<title>One</title>"),
        "ch2.xhtml": xhtml('<div><blockquote><p>q</p></blockquote><table><tr><td>c</td></tr></table></div>'),
    })
    text = r["text"].decode()
    aids = re.findall(r'\baid="([0-9A-V]+)"', text)
    assert len(aids) == len(set(aids)) and "zz" not in aids
    for tag in ("body", "section", "h1", "p", "ul", "li", "div", "blockquote", "table", "td"):
        assert re.search(rf'<{tag} [^>]*aid="', text), tag
    assert "<h1 aid=" in text and ">T &amp; U</h1>" in text and "<br/>" in text
    skel, frags = book.files[0]
    assert re.search(rb'<body aid="[0-9A-V]+"></body>', skel) and b"<title>One</title>" in skel
    assert len(frags) == 1 and frags[0].startswith(b"<section ")
    assert [f["selector"] for f in r["fragments"]] == [
        f"P-//*[@aid='{re.search(rb'<body[^>]* aid=.([0-9A-V]+)', s)[1].decode()}']" for s, _ in book.files]


def test_cover_skeleton_comes_first_when_the_text_does_not_show_it(tmp_path):
    jpeg = tiny_jpeg()
    book, r = convert(tmp_path, {"ch1.xhtml": xhtml("<p>Once</p>")}, files={"cover.jpg": jpeg}, cover="cover.jpg")
    assert len(book.files) == 2 and book.cover_index == 1
    assert b'src="kindle:embed:0001?mime=image/jpeg"' in book.files[0][1][0]
    assert b"Once" in book.files[1][1][0]
    assert r["resources"] == [("image", jpeg)] and r["exth"][129] == [b"kindle:embed:0001"]


def test_a_book_with_its_own_cover_page_gets_no_second_one(tmp_path):
    jpeg = tiny_jpeg()
    book, r = convert(tmp_path, {"cover.xhtml": xhtml('<div><img src="cover.jpg"/></div>'),
                                 "ch1.xhtml": xhtml("<p>Once</p>")},
                      files={"cover.jpg": jpeg}, cover="cover.jpg")
    assert len(book.files) == 2 and book.cover_index == 1
    assert r["text"].count(b"kindle:embed:0001") == 1


def test_svg_case_and_xlink_survive(tmp_path):
    _, r = convert(tmp_path, {"ch1.xhtml": xhtml(
        '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 10 10" '
        'preserveAspectRatio="xMidYMid meet"><rect width="5" height="5"/><image width="10" height="10" '
        'xlink:href="c.jpg"/></svg>')},
        files={"c.jpg": tiny_jpeg()})
    assert b'viewBox="0 0 10 10"' in r["text"] and b'preserveAspectRatio="xMidYMid meet"' in r["text"]
    assert b'xlink:href="kindle:embed:0001?mime=image/jpeg"' in r["text"]


def test_an_svg_that_only_wraps_an_image_becomes_an_img(tmp_path):
    # The KF8 reader skips such pages (emulator: an SVG cover page never showed).
    jpeg = tiny_jpeg()
    book, r = convert(tmp_path, {
        "cover.xhtml": xhtml('<div><svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
                             'width="100%" height="100%" viewBox="0 0 1400 2050">\n <image width="1400" height="2050" '
                             'xlink:href="cover.jpg"/>\n</svg></div>'),
        "ch1.xhtml": xhtml("<p>Once</p>")}, files={"cover.jpg": jpeg}, cover="cover.jpg")
    assert len(book.files) == 2
    assert b"<svg" not in r["text"]
    assert re.search(rb'<div aid="[0-9A-V]+"><img src="kindle:embed:0001\?mime=image/jpeg"[^>]*/></div>', r["text"])


@pytest.mark.skipif(not Path(EBOOK_CONVERT).exists(), reason="calibre not installed")
def test_calibre_reads_a_converted_book(tmp_path):
    with epub.open_epub(write_epub(tmp_path / "b.epub", {
        "ch1.xhtml": xhtml('<h1>One</h1><p>Alpha <a href="ch2.xhtml#b">go</a><img src="c.jpg"/></p>',
                           '<link rel="stylesheet" href="s.css"/>'),
        "ch2.xhtml": xhtml('<h1>Two</h1><p id="b">Beta</p>')},
            files={"c.jpg": tiny_jpeg(), "s.css": b"p { color: red }"}, cover="c.jpg")) as b:
        book = kf8_html.build(b)
        out = tmp_path / "out.azw3"
        with open(out, "wb") as f:
            kf8.write_kf8(f, book)
    back = tmp_path / "back.epub"
    calibre_run(out, back)
    with zipfile.ZipFile(back) as z:
        html = b"".join(z.read(n) for n in z.namelist() if n.endswith((".html", ".xhtml")))
    for word in (b"Alpha", b"Beta", b"One", b"Two"):
        assert word in html


@pytest.mark.parametrize("tag", ['<script src="x.js"/>', '<video src="v.mp4"/>', '<iframe src="x.html"/>',
                                 '<style type="text/css"/>', "<noscript/>"])
def test_self_closed_dropped_tags_do_not_swallow_the_file(tmp_path, tag):
    book, r = convert(tmp_path, {"ch1.xhtml": xhtml(f"<p>A</p>{tag}<p>AFTER</p>", f"<title>T</title>{tag}")})
    assert b">A</p>" in r["text"] and b">AFTER</p>" in r["text"]
    assert b"<title>T</title>" in book.files[0][0]


def test_self_closed_title_leaves_the_body_alone(tmp_path):
    book, r = convert(tmp_path, {"ch1.xhtml": xhtml("<p>BODY</p>", "<title/>")}, title="Book Title")
    assert b">BODY</p>" in r["text"] and b"<title>Book Title</title>" in book.files[0][0]


def test_link_offsets_survive_multibyte_text_subdirs_and_encoding(tmp_path):
    _, r = convert(tmp_path, {
        "text/a.xhtml": xhtml('<p>é漢 &amp; &#x263A; <a href="#x">self</a> <a href="../notes/b%20c.xhtml#n">enc</a></p>'
                              '<p>ü€</p><p id="x">X target</p>'),
        "notes/b c.xhtml": xhtml('<p>ö漢</p><p id="n">N target <a href="../text/a.xhtml#x">back</a></p>')})
    assert [re.sub(rb"^<p [^>]*>", b"", t)[:8] for t in links(r)] == [b"X target", b"N target", b"X target"]


def test_a_form_keeps_its_content_but_not_its_controls(tmp_path):
    _, r = convert(tmp_path, {"ch1.xhtml": xhtml('<form action="/x"><p>Whole chapter</p><button>Push</button>'
                                                 "<select><option>o</option></select><textarea>t</textarea></form>"
                                                 "<p>AFTER</p>")})
    body = r["text"][r["text"].index(b"<body"):]
    assert b">Whole chapter</p>" in body and b">AFTER</p>" in body
    for gone in (b"<form", b"</form", b"Push", b"<select", b"<textarea"):
        assert gone not in body, gone


def test_a_self_closed_skip_tag_inside_its_own_kind_does_not_swallow_the_file(tmp_path):
    _, r = convert(tmp_path, {"ch1.xhtml": xhtml("<p>A</p><iframe><iframe/></iframe><p>After</p>")})
    assert b">A</p>" in r["text"] and b">After</p>" in r["text"]


def test_an_empty_spine_file_still_gets_a_non_empty_fragment(tmp_path):
    book, r = convert(tmp_path, {"ch1.xhtml": xhtml("<p>One</p>"), "ch2.xhtml": xhtml(""),
                                 "ch3.xhtml": xhtml("<script>x()</script>")})
    assert all(frags and all(frags) for _, frags in book.files)
    assert all(f["length"] > 0 for f in r["fragments"])
    assert re.fullmatch(rb'<div aid="[0-9A-V]+"></div>', book.files[1][1][0])


PLACEHOLDER = b"kindle:pos:fid:0000:off:0000000000"
SVG = 'xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"'
FONT = b"\x00\x01\x00\x00" + bytes(range(256)) * 8
PNG = b"\x89PNG\r\n\x1a\n" + bytes(20)


def css_flow(tmp_path, css: bytes, **files):
    _, r = convert(tmp_path, {"c.xhtml": xhtml("<p>x</p>", '<link rel="stylesheet" href="s.css"/>')},
                   files={"s.css": css, **files})
    return b"".join(r["flows"][1:]), r


def test_a_repeated_href_keeps_the_first_and_leaves_no_placeholder(tmp_path):
    _, r = convert(tmp_path, {
        "ch1.xhtml": xhtml('<p><a href="ch2.xhtml#b" href="ch2.xhtml#c" class="x" class="y">go</a></p>'),
        "ch2.xhtml": xhtml('<p id="b">Bee</p><p id="c">Sea</p>')})
    assert PLACEHOLDER not in r["text"] and r["text"].count(b"kindle:pos") == 1
    assert [t[t.index(b">") + 1:][:3] for t in links(r)] == [b"Bee"]
    assert r["text"].count(b'class="') == 1


def test_an_svg_anchor_xlink_href_is_resolved_like_href(tmp_path):
    _, r = convert(tmp_path, {
        "ch1.xhtml": xhtml(f'<svg {SVG} viewBox="0 0 9 9"><a xlink:href="ch2.xhtml#b"><text>go</text></a>'
                           '<a xlink:href="https://x.org/"><text>web</text></a>'
                           '<a xlink:href="gone.xhtml"><text>gone</text></a></svg>'),
        "ch2.xhtml": xhtml('<p>one</p><p id="b">Bee</p>')})
    assert not re.search(rb"\.xhtml", r["text"])
    assert b'xlink:href="https://x.org/"' in r["text"]
    ts = links(r)
    assert len(ts) == 2 and ts[0].startswith(b'<p id="b"') and ts[1].startswith(b"<svg ")


def test_an_id_on_a_form_anchors_at_its_first_child(tmp_path):
    _, r = convert(tmp_path, {
        "ch1.xhtml": xhtml('<p>one <a href="ch2.xhtml#t">go</a></p>'),
        "ch2.xhtml": xhtml('<p>first</p><form id="t"><p>In form</p></form>')})
    assert [t[t.index(b">") + 1:][:7] for t in links(r)] == [b"In form"]


@pytest.mark.parametrize("dropped", ['<form id="t"></form>', '<input id="t" type="text"/>',
                                     '<script id="t">x()</script>', '<iframe id="t">i</iframe>',
                                     '<svg:rect xmlns:svg="http://www.w3.org/2000/svg" id="t"/>'])
def test_an_id_on_a_dropped_element_still_anchors_where_it_stood(tmp_path, dropped):
    _, r = convert(tmp_path, {
        "ch1.xhtml": xhtml('<p>one <a href="ch2.xhtml#t">go</a></p>'),
        "ch2.xhtml": xhtml(f"<p>first</p>{dropped}<p>TARGET</p>")})
    assert [t[t.index(b">") + 1:][:6] for t in links(r)] == [b"TARGET"]


def test_a_body_style_url_points_at_the_image_resource(tmp_path):
    jpeg = tiny_jpeg()
    book, r = convert(tmp_path, {"ch1.xhtml": (
        '<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml"><head/>'
        '<body style="background:url(img/c.jpg)"><p>x</p></body></html>')}, files={"img/c.jpg": jpeg})
    assert b"c.jpg" not in book.files[0][0]
    assert b'style="background:url(kindle:embed:0001?mime=image/jpeg)"' in book.files[0][0]
    assert r["resources"] == [("image", jpeg)]


def test_a_font_face_in_a_style_attribute_leaves_no_placeholder_or_font(tmp_path):
    _, r = convert(tmp_path, {"ch1.xhtml": xhtml(
        '<p style="@font-face { font-family: X; src: url(f.ttf) } color: red">x</p>')}, files={"f.ttf": FONT})
    assert b"\0" not in r["text"] and b"font:" not in r["text"] and b"@font-face" not in r["text"]
    assert b"color: red" in r["text"] and r["resources"] == []


def test_media_blocks_lose_nested_imports_and_font_faces(tmp_path):
    flow, r = css_flow(tmp_path, b"@media screen { @import url(x.css); @font-face { font-family: F; src: url(f.ttf); }"
                                 b" p { color: red } }\n@media print { @font-face { font-family: G; src: url(f.ttf) } }",
                       **{"f.ttf": FONT})
    assert b"@import" not in flow and b"@font-face" not in flow and b"\0" not in flow
    assert b"p { color: red }" in flow and r["resources"] == []


def test_a_font_face_src_pointing_at_an_image_leaves_no_resource(tmp_path):
    flow, r = css_flow(tmp_path, b"@font-face { font-family: I; src: url(a.png); } p { background: url(a.png) }"
                                 b" .q { background: url(b.png) }",
                       **{"a.png": PNG, "b.png": PNG})
    assert b"@font-face" not in flow
    assert [k for k, _ in r["resources"]] == ["image", "image"] and flow.count(b"kindle:embed:") == 2
    flow, r = css_flow(tmp_path / "2", b"@font-face { font-family: I; src: url(a.png); } p { color: red }",
                       **{"a.png": PNG})
    assert b"@font-face" not in flow and r["resources"] == []


def test_a_woff_only_font_face_is_dropped_without_an_orphan_resource(tmp_path):
    flow, r = css_flow(tmp_path, b"@font-face { font-family: W; src: url(w.woff) format('woff'); } p { color: red }",
                       **{"w.woff": b"wOFF" + bytes(50)})
    assert b"@font-face" not in flow and b"color: red" in flow and r["resources"] == []
    assert r["header"]["exth_flags"] == 0x50


def test_link_offsets_after_entities_and_a_bare_hash(tmp_path):
    _, r = convert(tmp_path, {
        "a.xhtml": xhtml('<p>&lt;&gt;&amp;&#xE9;&#x6F22;&nbsp;&#x1F600; <a href="#">top</a> <a href="#w">w</a></p>'
                         '<p id="w">W target</p>')})
    assert [re.sub(rb"^<p [^>]*>", b"", t)[:8] for t in links(r)] == [b"&lt;&gt;", b"W target"]
