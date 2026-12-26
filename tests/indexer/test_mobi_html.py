import re

from epub_fixtures import write_epub, xhtml

from kokindle_index import epub, mobi_html

NAV = xhtml('<nav xmlns:epub="http://www.idpf.org/2007/ops" epub:type="toc"><ol>'
            '<li><a href="ch1.xhtml">Chapter One</a></li><li><a href="ch2.xhtml#sec">Section Two</a></li></ol></nav>')


def flatten(tmp_path, chapters, **kw):
    with epub.open_epub(write_epub(tmp_path / "b.epub", chapters, **kw)) as b:
        html, images, cover = mobi_html.flatten(b)
        return html, [read() for _, read in images], cover


def target(html: bytes, pos_digits: bytes) -> bytes:
    pos = int(pos_digits)
    return html[pos:pos + 40]


def test_chapters_are_joined_with_page_breaks_and_text_escaped(tmp_path):
    html, images, cover = flatten(tmp_path, {
        "ch1.xhtml": xhtml("<h1>One</h1><p>Fish &amp; chips &lt;3</p><script>x()</script>", "<style>p{}</style>"),
        "ch2.xhtml": xhtml("<p>Two</p>"),
    })
    s = html.decode()
    assert s.startswith("<html><head><guide>") and s.endswith("</body></html>")
    assert s.index("<h1>One</h1>") < s.index("<mbp:pagebreak/>") < s.index("<p>Two</p>")
    assert "<p>Fish &amp; chips &lt;3</p>" in s
    assert "x()" not in s and "p{}" not in s
    assert (images, cover) == ([], None)


def test_internal_links_and_guide_point_at_their_targets(tmp_path):
    html, _, _ = flatten(tmp_path, {
        "ch1.xhtml": xhtml('<p><a href="ch2.xhtml#sec">go</a> <a href="https://x.org">web</a></p>'),
        "ch2.xhtml": xhtml('<p>intro</p><h2 id="sec">Sec</h2>'),
    }, nav=NAV)
    links = re.findall(rb"<a filepos=(\d{10})>go</a>", html)
    assert len(links) == 1 and target(html, links[0]).startswith(b'<h2>Sec</h2>')
    assert b"web" in html and b"https://x.org" not in html
    toc_pos = re.search(rb'<reference type="toc" title="Table of Contents" filepos=(\d{10})', html).group(1)
    assert target(html, toc_pos).startswith(b"<h2>Contents</h2>")
    start = re.search(rb'<reference type="text" title="Start" filepos=(\d{10})', html).group(1)
    assert target(html, start).startswith(b"<p>")
    entries = re.findall(rb"<a filepos=(\d{10})>(Chapter One|Section Two)</a>", html)
    assert [e[1] for e in entries] == [b"Chapter One", b"Section Two"]
    assert target(html, entries[1][0]).startswith(b"<h2>Sec</h2>")


def test_images_become_records_once_and_cover_is_added(tmp_path):
    files = {"img/a b.jpg": b"\xff\xd8A", "img/c.png": b"\x89PNGC", "img/cover.jpg": b"\xff\xd8COV"}
    html, images, cover = flatten(tmp_path, {
        "text/ch1.xhtml": xhtml('<p><img src="../img/a%20b.jpg" alt="x"/><img src="../img/missing.jpg"/></p>'
                                '<svg xmlns:xlink="http://www.w3.org/1999/xlink"><image xlink:href="../img/c.png"/></svg>'
                                '<p><img src="../img/a%20b.jpg"/></p>'),
    }, files=files, cover="img/cover.jpg")
    assert html.count(b'<img recindex="00002" />') == 2
    assert b'<img recindex="00003" />' in html and b"missing" not in html
    assert images == [b"\xff\xd8COV", b"\xff\xd8A", b"\x89PNGC"] and cover == 1


def test_cover_page_comes_first_when_the_text_does_not_show_it(tmp_path):
    html, _, cover = flatten(tmp_path, {"ch1.xhtml": xhtml("<p>Once</p>")},
                             files={"cover.jpg": b"\xff\xd8COV"}, cover="cover.jpg")
    body = html.split(b"<body>", 1)[1]
    assert cover == 1 and body.startswith(b'<p align="center"><img recindex="00001" /></p><mbp:pagebreak/><p>Once')


def test_a_book_with_its_own_cover_page_gets_no_second_one(tmp_path):
    html, _, cover = flatten(tmp_path, {"cover.xhtml": xhtml('<div><img src="cover.jpg"/></div>'),
                                        "ch1.xhtml": xhtml("<p>Once</p>")},
                             files={"cover.jpg": b"\xff\xd8COV"}, cover="cover.jpg")
    assert cover == 1 and html.count(b'recindex="00001"') == 1


def test_css_bold_italic_and_alignment_survive(tmp_path):
    css = ".b { font-weight: bold } .i{font-style:italic} p.c { text-align: center; } .r{text-align:right}"
    html, _, _ = flatten(tmp_path, {
        "ch1.xhtml": xhtml('<p class="c">Mid <span class="b">strong</span></p><div class="r i">Right</div>'
                           '<p><span style="font-style: italic">inline</span><em>em</em><strong>st</strong></p>',
                           '<link rel="stylesheet" href="s.css"/>'),
    }, files={"s.css": css.encode()})
    s = html.decode()
    assert '<p align="center">Mid <b>strong</b></p>' in s
    assert '<div align="right"><i>Right</i></div>' in s
    assert "<p><i>inline</i><i>em</i><b>st</b></p>" in s


def test_messy_markup_keeps_text_and_balances_tags(tmp_path):
    html, _, _ = flatten(tmp_path, {
        "ch1.xhtml": "<html><body><section><p>a <b>b <i>c</b> d</p><weird>e</weird><table><tbody><tr>"
                     "<td>f</td></tr></tbody></table></section></body></html>",
    })
    s = html.decode()
    for t in "abcdef":
        assert t in s
    assert "weird" not in s and "tbody" not in s and "<table><tr><td>f</td></tr></table>" in s
    for tag in ("p", "b", "i", "div", "table"):
        assert s.count(f"<{tag}>") + s.count(f"<{tag} ") == s.count(f"</{tag}>"), tag


def test_unclosed_tags_inside_skipped_or_svg_regions_do_not_swallow_the_chapter(tmp_path):
    for bad in ("<noscript><p>x</noscript>", "<video><track src=a></video>", "<object><param name=a value=b></object>",
                "<script>if (a</b) {}</script>", "<svg><g><text>t</text></svg>", "<embed src=x><style>p{}</style>"):
        html, _, _ = flatten(tmp_path, {"ch1.xhtml": xhtml(f"{bad}<p>KEEP</p>")})
        assert b"<p>KEEP</p>" in html, bad


def test_non_linear_spine_items_are_kept_after_the_main_text(tmp_path):
    from kokindle_index import epub as ep
    chapters = {"ch1.xhtml": xhtml('<p><a href="notes.xhtml#n1">1</a></p>'), "notes.xhtml": xhtml('<p id="n1">Note one</p>')}
    p = write_epub(tmp_path / "n.epub", chapters)
    import zipfile, shutil
    q = tmp_path / "n2.epub"
    with zipfile.ZipFile(p) as zin, zipfile.ZipFile(q, "w") as zout:
        for i in zin.infolist():
            data = zin.read(i)
            if i.filename.endswith(".opf"):
                data = data.replace(b'<itemref idref="c1"/>', b'<itemref idref="c1" linear="no"/>')
            zout.writestr(i, data)
    with ep.open_epub(q) as b:
        assert b.spine == ["OEBPS/ch1.xhtml", "OEBPS/notes.xhtml"]
        html = mobi_html.flatten(b)[0]
    pos = int(re.search(rb"<a filepos=(\d{10})>1</a>", html).group(1))
    assert html[pos:pos + 30].startswith(b"<p>Note one")


def test_media_blocks_are_ignored_and_rule_order_is_kept(tmp_path):
    css = ("@media print { .k { font-weight: bold } } .k { font-style: italic } "
           "p { text-align: right } p.c { text-align: center }")
    html, _, _ = flatten(tmp_path, {
        "ch1.xhtml": xhtml('<p class="c"><span class="k">x</span></p>', '<link rel="stylesheet" href="s.css"/>'),
    }, files={"s.css": css.encode()})
    assert '<p align="center"><i>x</i></p>' in html.decode()


def test_big_stylesheets_stay_fast(tmp_path):
    import time
    css = "".join(f".c{i} {{ font-weight: bold }}\n" for i in range(3000))
    body = "".join(f'<p class="c{i % 3000} x y"><span class="z">t{i}</span></p>' for i in range(4000))
    chapters = {f"ch{n}.xhtml": xhtml(body, '<link rel="stylesheet" href="s.css"/>') for n in range(5)}
    t = time.time()
    html, _, _ = flatten(tmp_path, chapters, files={"s.css": css.encode()})
    assert time.time() - t < 3 and html.count(b"<b>") == 20000
