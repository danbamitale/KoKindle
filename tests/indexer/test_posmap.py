import re
import zipfile

import kf8_reader
import pytest
from conftest import make_epub
from epub_fixtures import tiny_jpeg, write_epub, xhtml

from kokindle_index import convert, db, epub, kf8, kf8_html, posmap
from kokindle_index.scan import scan

PS = "".join(f"<p>p{i}</p>" for i in range(1, 41))
CH2 = xhtml(f"<section><h2>T</h2>{PS}</section>")


def build(tmp_path, chapters, **kw):
    """(posmap entries, reader dict of the written KF8)."""
    with epub.open_epub(write_epub(tmp_path / "b.epub", chapters, **kw)) as b:
        book = kf8_html.build(b)
        return book.posmap, kf8_reader.read(kf8.build_kf8(book))


def xps(entries):
    return [posmap.xpointer(n, p) for _, n, p in entries]


def test_paragraph_and_heading_xpointers_follow_cre_sibling_rules(tmp_path):
    entries, _ = build(tmp_path, {"c1.xhtml": xhtml("<p>one</p>"), "c2.xhtml": CH2})
    got = xps(entries)
    assert "/body/DocFragment[1]/body/p/text().0" in got  # a lone p has no index
    assert "/body/DocFragment[2]/body/section/h2/text().0" in got
    assert "/body/DocFragment[2]/body/section/p[35]/text().0" in got
    assert "/body/DocFragment[2]/body/section" not in got  # a container of blocks leaves it to its children


def test_heading_without_direct_text_points_at_its_first_child(tmp_path):
    entries, _ = build(tmp_path, {"c1.xhtml": xhtml("<section><h2><span>XIV</span></h2><p>x</p></section>")})
    assert "/body/DocFragment[1]/body/section/h2/span" in xps(entries)


def test_several_direct_text_nodes_and_inline_only_blocks(tmp_path):
    entries, _ = build(tmp_path, {"c1.xhtml": xhtml(
        "<p>one <b>two</b> three</p><p><em>only inline</em></p><div><p>in</p></div><p>x</p><p>y</p>")})
    assert xps(entries) == [
        "/body/DocFragment[1]/body/p[1]/text()[1].0", "/body/DocFragment[1]/body/p[2]/em",
        "/body/DocFragment[1]/body/div/p/text().0", "/body/DocFragment[1]/body/p[3]/text().0",
        "/body/DocFragment[1]/body/p[4]/text().0"]


def test_dropped_and_unwrapped_elements_stay_in_the_path(tmp_path):
    entries, _ = build(tmp_path, {"c1.xhtml": xhtml(
        "<form><p>a</p><script>var p = '<p>no</p>';</script><p>b</p></form>")})
    assert xps(entries) == ["/body/DocFragment[1]/body/form/p[1]/text().0",
                            "/body/DocFragment[1]/body/form/p[2]/text().0"]


def test_fragment_number_is_the_opf_position_of_every_itemref(tmp_path):
    src = write_epub(tmp_path / "b.epub", {"c1.xhtml": xhtml("<p>one</p>"), "c2.xhtml": xhtml("<p>two</p>"),
                                           "c3.xhtml": xhtml("<p>three</p>")})
    out = tmp_path / "nl.epub"
    with zipfile.ZipFile(src) as zi, zipfile.ZipFile(out, "w") as zo:
        for i in zi.infolist():
            data = zi.read(i)
            if i.filename.endswith(".opf"):  # c1 (c2.xhtml) moves after c2; a ghost itemref still takes a number
                data = data.replace(b'<itemref idref="c0"/>', b'<itemref idref="c0"/><itemref idref="ghost"/>') \
                    .replace(b'<itemref idref="c1"/>', b'<itemref idref="c1" linear="no"/>')
            zo.writestr(i, data)
    with epub.open_epub(out) as b:
        assert b.spine[-1].endswith("c2.xhtml")
        got = xps(kf8_html.build(b).posmap)
    assert [x[:24] for x in got] == ["/body/DocFragment[1]/bod", "/body/DocFragment[4]/bod",
                                     "/body/DocFragment[3]/bod"]


def test_offsets_are_monotonic_and_are_start_tags_in_the_kf8_text(tmp_path):
    cover = {"cover.jpg": tiny_jpeg()}
    entries, r = build(tmp_path, {"c1.xhtml": xhtml("<h1>A</h1><p>one</p>"), "c2.xhtml": CH2},
                       files=cover, cover="cover.jpg")
    offs = [e[0] for e in entries]
    assert offs == sorted(offs) and len(entries) == 2 + 41
    text = r["text"]
    for off, n, path in entries:
        assert re.match(rb"<(h1|h2|p)\b", text[off:off + 4]), (path, text[off:off + 20])
    p35 = next(e for e in entries if e[2] == "section/p[35]/text().0")
    assert re.match(rb"<p [^>]*>p35</p>", text[p35[0]:])
    h2 = next(e for e in entries if e[2] == "section/h2/text().0")
    assert re.match(rb"<h2 [^>]*>T</h2>", text[h2[0]:])


def test_offset_maps_to_the_last_entry_at_or_before_it(tmp_path):
    entries, _ = build(tmp_path, {"c1.xhtml": CH2})
    pm = posmap.PosMap(entries)
    off = {p: o for o, _, p in entries}
    assert pm.offset_to_xpointer(off["section/p[7]/text().0"]) == "/body/DocFragment[1]/body/section/p[7]/text().0"
    assert pm.offset_to_xpointer(off["section/p[7]/text().0"] + 3) == "/body/DocFragment[1]/body/section/p[7]/text().0"
    assert pm.offset_to_xpointer(off["section/p[8]/text().0"] - 1) == "/body/DocFragment[1]/body/section/p[7]/text().0"
    assert pm.offset_to_xpointer(10 ** 9) == "/body/DocFragment[1]/body/section/p[40]/text().0"
    assert pm.offset_to_xpointer(0) is None


def test_xpointer_maps_to_the_entry_exact_or_nearest_ancestor_or_none(tmp_path):
    entries, _ = build(tmp_path, {"c1.xhtml": xhtml('<p>x</p><p>one <i>two</i> three</p><div><p>y</p><p>z</p></div>'),
                                  "c2.xhtml": CH2})
    pm = posmap.PosMap(entries)
    off = {(n, p): o for o, n, p in entries}
    h2 = off[(2, "section/h2/text().0")]
    p35 = off[(2, "section/p[35]/text().0")]
    base = "/body/DocFragment[2]/body/section"
    assert pm.xpointer_to_offset(f"{base}/p[35]/text().0") == p35
    assert pm.xpointer_to_offset(f"{base}/p[35]/text().57") == p35  # KOReader sends the character offset
    assert pm.xpointer_to_offset(f"{base}/h2") == h2
    assert pm.xpointer_to_offset(f"{base}/p[35]/em/text().3") == p35  # inside an inline element
    assert pm.xpointer_to_offset(f"{base}/p[35]/text()[2].4") == p35
    p2 = off[(1, "p[2]/text()[1].0")]
    assert pm.xpointer_to_offset("/body/DocFragment[1]/body/p[2]/text()[2].3") == p2
    assert pm.xpointer_to_offset("/body/DocFragment[1]/body/div/p[2]/text().1") == off[(1, "div/p[2]/text().0")]
    assert pm.xpointer_to_offset("/body/DocFragment[2]") is None
    assert pm.xpointer_to_offset("/body/DocFragment[9]/body/p/text().0") is None
    assert pm.xpointer_to_offset("/body/DocFragment[2]/body/nav/ol/li/text().0") is None
    assert pm.xpointer_to_offset("garbage") is None


def test_write_load_round_trip_and_bad_files(tmp_path):
    entries, _ = build(tmp_path, {"c1.xhtml": CH2})
    path = tmp_path / "x.posmap"
    posmap.write(path, entries)
    pm = posmap.load(path)
    assert len(pm) == len(entries) and pm.offsets == [e[0] for e in entries]
    assert not list(tmp_path.glob("*.tmp"))
    path.write_text("nope\n")
    with pytest.raises(ValueError):
        posmap.load(path)
    path.write_text(posmap.HEADER + "\nx\ty\n")
    with pytest.raises(ValueError):
        posmap.load(path)


@pytest.fixture
def conn(cfg):
    make_epub(cfg.documents / "a.epub", title="A", creators=["X"])
    write_epub(cfg.documents / "S" / "Dune.epub", {"c1.xhtml": xhtml("<h1>One</h1><p>Spice</p>"), "c2.xhtml": CH2},
               title="Dune")
    c = db.open_db(cfg)
    scan(cfg, c)
    return c


def test_convert_writes_the_same_posmap_every_time(cfg, conn):
    info = convert.book_info(conn, "S/Dune.epub")
    r = convert.convert_book(cfg, info)
    path = cfg.state / "converted" / f"{info['content_id']}.posmap"
    first = path.read_bytes()
    assert posmap.load(path).xpointer_to_offset("/body/DocFragment[2]/body/section/p[35]/text().9") > 0
    path.unlink()
    (cfg.state / "converted" / f"{info['content_id']}.kf8.version").unlink()
    assert convert.convert_book(cfg, info)["cached"] is False
    assert path.read_bytes() == first
    # The map's offsets are positions in the azw3 that was written beside it.
    k = kf8_reader.read(open(r["out"], "rb").read())
    pm = posmap.load(path)
    assert k["text"][pm.xpointer_to_offset("/body/DocFragment[2]/body/section/p[35]/text().0"):][:3] == b"<p "


def test_a_failed_posmap_write_removes_the_map_and_still_converts(cfg, conn, monkeypatch):
    info = convert.book_info(conn, "S/Dune.epub")
    path = cfg.state / "converted" / f"{info['content_id']}.posmap"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("old")

    def boom(*a):
        raise OSError("disk full")
    monkeypatch.setattr(posmap, "write", boom)
    r = convert.convert_book(cfg, info)
    assert r["out"].endswith(".azw3") and not path.exists()
