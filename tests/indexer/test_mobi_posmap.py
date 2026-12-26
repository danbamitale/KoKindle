import struct

import pytest
from mobi_fixtures import build_native, palmdoc_compress

from kokindle_index import mobi, mobi_posmap, posmap

HEAD = "<html><head><title>T</title></head><body>"
TAIL = "</body></html>"


def doc(body: str) -> bytes:
    return (HEAD + body + TAIL).encode()


P40 = "".join(f"<p>Paragraph {i}</p>\n" for i in range(1, 41))


def write(tmp_path, data: bytes, name="b.mobi"):
    p = tmp_path / name
    p.write_bytes(data)
    return p


def xps(entries):
    return [posmap.xpointer_mobi(p) for _, _, p in entries]


# ---- text records -----------------------------------------------------------------------------------------------

def test_palmdoc_decompress_inverts_the_test_compressor():
    data = ("Chike lived with his mother " * 30 + "é — €\x00\x01\xff").encode() + bytes(range(1, 9))
    assert mobi_posmap.palmdoc_decompress(palmdoc_compress(data)) == data


@pytest.mark.parametrize("bad", [b"\x03ab", b"\x80", b"\x80\x08", b"\x80\x00"])
def test_palmdoc_decompress_rejects_truncated_and_impossible_references(bad):
    with pytest.raises(ValueError):
        mobi_posmap.palmdoc_decompress(bad)


@pytest.mark.parametrize("flags", [0, 1, 3, 5, 7])
@pytest.mark.parametrize("compression", [1, 2])
def test_decode_text_strips_every_trailing_entry_kind(tmp_path, flags, compression):
    html = doc("x" * 4090 + "é" + "y" * 5000 + "€" + "z" * 3000)
    p = write(tmp_path, build_native(html, compression=compression, extra_flags=flags))
    assert mobi_posmap.decode_text(p) == html


def test_decode_text_reads_a_two_byte_entry_size(tmp_path):
    html = doc("a" * 9000)
    p = write(tmp_path, build_native(html, extra_flags=3, tbs=b"q" * 200))
    assert mobi_posmap.decode_text(p) == html


def test_mobi6_written_by_mobi_py_decodes(tmp_path):
    html = doc(P40)
    p = write(tmp_path, mobi.build_mobi(html, [], title="T", authors=["A"]))
    assert mobi_posmap.decode_text(p) == html


@pytest.mark.parametrize("why,kw", [
    ("huff/cdic", {"compression": 17480}),
    ("encrypted", {"encryption": 1}),
    ("kf8 header", {"version": 8}),
    ("joint kf8", {"exth_121": 12}),
])
def test_unsupported_books_raise_unsupported(tmp_path, why, kw):
    p = write(tmp_path, build_native(doc(P40), **kw))
    with pytest.raises(mobi_posmap.Unsupported):
        mobi_posmap.decode_text(p)
    assert mobi_posmap.build(p) is None


def test_a_kf8_boundary_of_none_is_not_a_joint_file(tmp_path):
    p = write(tmp_path, build_native(doc(P40), exth_121=0xFFFFFFFF))
    assert mobi_posmap.build(p) is not None


@pytest.mark.parametrize("cut", [0, 10, 77, 100, 200, "inside the text", "before the last text record"])
def test_a_truncated_book_gives_no_map_and_no_exception(tmp_path, cut):
    data = build_native(doc(P40 * 300))
    offs = [struct.unpack_from(">I", data, 78 + 8 * i)[0] for i in range(4)]
    cut = {"inside the text": offs[2] + 3, "before the last text record": offs[3] - 1}.get(cut, cut)
    assert mobi_posmap.build(write(tmp_path, data[:cut])) is None


def test_a_corrupt_text_record_gives_no_map(tmp_path):
    data = bytearray(build_native(doc(P40 * 3)))
    first = struct.unpack_from(">I", data, 78 + 8)[0]
    data[first:first + 40] = b"\x80\x01" * 20  # a reference before the start of the output
    assert mobi_posmap.build(write(tmp_path, bytes(data))) is None


def test_garbage_gives_no_map(tmp_path):
    assert mobi_posmap.build(write(tmp_path, b"not a book" * 100)) is None
    assert mobi_posmap.build(tmp_path / "missing.mobi") is None


def test_a_record_table_pointing_outside_the_file_gives_no_map(tmp_path):
    data = bytearray(build_native(doc(P40)))
    struct.pack_into(">I", data, 78 + 8, len(data) + 1000)
    assert mobi_posmap.build(write(tmp_path, bytes(data))) is None


# ---- the walk ---------------------------------------------------------------------------------------------------

def test_entry_37_is_p37_at_the_byte_offset_of_its_tag(tmp_path):
    html = doc(P40)
    p = write(tmp_path, mobi.build_mobi(html, [], title="T", authors=["A"]))
    entries = mobi_posmap.build(p)
    assert len(entries) == 40
    off, n, path = entries[36]
    assert (n, path) == (0, "p[37]/text().0")
    assert posmap.xpointer_mobi(path) == "/html/body/body/p[37]/text().0"
    assert off == html.index(b"<p>Paragraph 37<")


def test_a_paragraph_crossing_records_in_a_compressed_book_keeps_its_offset(tmp_path):
    filler = "".join(f"<p>filler {i} é</p>" for i in range(1, 500))
    html = doc(filler + "<p>" + "w " * 3000 + "the end</p><p>last</p>")
    p = write(tmp_path, build_native(html, extra_flags=3))
    entries = mobi_posmap.build(p)
    assert len(html) > 3 * 4096
    assert entries[-1][0] == html.index(b"<p>last<") and entries[-2][0] == html.index(b"<p>w w w")
    assert [e[0] for e in entries] == [i for i in sorted(e[0] for e in entries)]
    for off, _, _ in entries:
        assert html[off:off + 2] == b"<p"


def test_sibling_index_rules_follow_cre(tmp_path):
    entries = mobi_posmap.build(write(tmp_path, build_native(doc(
        "<h1>Title</h1><p>one</p><div><p>in</p></div><p>two</p><p>three</p>"))))
    assert xps(entries) == [
        "/html/body/body/h1/text().0", "/html/body/body/p[1]/text().0", "/html/body/body/div/p/text().0",
        "/html/body/body/p[2]/text().0", "/html/body/body/p[3]/text().0"]


def test_head_scripts_styles_and_comments_are_not_text(tmp_path):
    body = ("<!-- c --><script>var s = '<p>no</p>';</script><style>p { color: red }</style>"
            "<p>a<!-- mid -->b</p><p><b>bold</b> then text</p><p><i>only inline</i></p>")
    entries = mobi_posmap.build(write(tmp_path, build_native(doc(body))))
    assert xps(entries) == ["/html/body/body/p[1]/text().0", "/html/body/body/p[2]/text().0",
                            "/html/body/body/p[3]/i"]


def test_several_direct_text_nodes_use_the_indexed_form(tmp_path):
    entries = mobi_posmap.build(write(tmp_path, build_native(doc("<p>one <b>two</b> three</p><p>x</p>"))))
    assert xps(entries) == ["/html/body/body/p[1]/text()[1].0", "/html/body/body/p[2]/text().0"]


def test_pagebreak_elements_and_void_tags_do_not_swallow_the_book(tmp_path):
    body = "<p>a<br>b</p><mbp:pagebreak/><img src='x'><hr><p>c</p><mbp:pagebreak/><p>d</p>"
    entries = mobi_posmap.build(write(tmp_path, build_native(doc(body))))
    assert xps(entries) == ["/html/body/body/p[1]/text()[1].0", "/html/body/body/p[2]/text().0",
                            "/html/body/body/p[3]/text().0"]


def test_an_unclosed_paragraph_ends_at_the_next_block(tmp_path):
    entries = mobi_posmap.build(write(tmp_path, build_native(doc("<p>one<p>two<p>three<h2>head</h2>"))))
    assert xps(entries) == ["/html/body/body/p[1]/text().0", "/html/body/body/p[2]/text().0",
                            "/html/body/body/p[3]/text().0", "/html/body/body/h2/text().0"]


def test_a_book_without_a_body_tag_is_still_mapped(tmp_path):
    entries = mobi_posmap.build(write(tmp_path, build_native(b"<p>one</p><p>two</p>")))
    assert xps(entries) == ["/html/body/body/p[1]/text().0", "/html/body/body/p[2]/text().0"]


def test_a_quoted_gt_in_an_attribute_does_not_end_the_tag(tmp_path):
    entries = mobi_posmap.build(write(tmp_path, build_native(doc('<p title="a>b">x</p><p>y</p>'))))
    assert len(entries) == 2


# ---- the map ----------------------------------------------------------------------------------------------------

def mapped(tmp_path, html: bytes):
    p = write(tmp_path, build_native(html))
    out = tmp_path / "m.posmap"
    posmap.write(out, mobi_posmap.build(p), form="mobi")
    return posmap.load(out), p


def test_the_file_round_trips_with_form_mobi(tmp_path):
    pm, _ = mapped(tmp_path, doc(P40))
    first = (tmp_path / "m.posmap").read_text().splitlines()[0]
    assert "form=mobi" in first
    assert len(pm) == 40
    assert pm.xpointers[36] == "/html/body/body/p[37]/text().0"


def test_epub_maps_still_load_without_a_form_field(tmp_path):
    out = tmp_path / "e.posmap"
    posmap.write(out, [(0, 1, "p[1]"), (50, 2, "p")])
    assert out.read_text().splitlines()[0] == "kokindle-posmap 1"
    assert posmap.load(out).xpointers == ["/body/DocFragment[1]/body/p[1]", "/body/DocFragment[2]/body/p"]


def test_the_two_forms_are_not_mixed_up(tmp_path):
    pm, _ = mapped(tmp_path, doc(P40))
    assert pm.xpointer_to_offset("/body/DocFragment[1]/body/p[37]") is None


def test_xpointer_to_offset_resolves_the_k5_form_to_the_paragraph(tmp_path):
    html = doc(P40)
    pm, _ = mapped(tmp_path, html)
    start = html.index(b"<p>Paragraph 37<")
    assert pm.xpointer_to_offset("/html/body/body/p[37]/text().95") == start
    assert pm.xpointer_to_offset("/html/body/body/p[37]/text().0") == start
    assert pm.xpointer_to_offset("/html/body/body/p[37]") == start
    assert pm.xpointer_to_offset("/html/body/body/p[99]/text().0") is None
    assert pm.xpointer_to_offset("/html/body/body") is None


def test_the_character_offset_becomes_a_utf8_byte_offset_in_the_text_node(tmp_path):
    para = "é€ " + "word " * 40
    html = doc("<p>first</p><p>" + para + "</p><p>after</p>")
    pm, _ = mapped(tmp_path, html)
    start = html.index(b"<p>\xc3\xa9")
    xp = "/html/body/body/p[2]/text()."
    assert pm.xpointer_to_offset(xp + "0", html) == start
    # chars: é (2 bytes), € (3 bytes), then ASCII
    assert pm.xpointer_to_offset(xp + "1", html) == start + 3 + 2
    assert pm.xpointer_to_offset(xp + "2", html) == start + 3 + 5
    assert pm.xpointer_to_offset(xp + "10", html) == start + 3 + 5 + 8
    # clamped inside the text node, never into the next paragraph
    end = html.index(b"</p>", start)
    assert pm.xpointer_to_offset(xp + "5000", html) == end - 1


def test_entities_count_as_one_character_and_a_loader_is_called_only_when_needed(tmp_path):
    html = doc("<p>a&amp;b&#233;c&nbsp;d</p><p>z</p>")
    pm, _ = mapped(tmp_path, html)
    start = html.index(b"<p>a&amp;")
    calls = []

    def loader():
        calls.append(1)
        return html

    xp = "/html/body/body/p[1]/text()."
    assert pm.xpointer_to_offset(xp + "0", loader) == start and not calls
    assert pm.xpointer_to_offset(xp + "3", loader) == start + 3 + len(b"a&amp;b")
    assert pm.xpointer_to_offset(xp + "4", loader) == start + 3 + len(b"a&amp;b&#233;")


def test_the_text_node_may_follow_an_inline_element(tmp_path):
    html = doc("<p><b>Bold</b> then plain text</p><p>x</p>")
    pm, _ = mapped(tmp_path, html)
    assert pm.xpointer_to_offset("/html/body/body/p[1]/text().5", html) == html.index(b" then") + 5


def test_offset_to_xpointer_to_offset_stays_in_the_same_paragraph(tmp_path):
    html = doc(P40)
    pm, _ = mapped(tmp_path, html)
    for probe in (html.index(b"<p>Paragraph 12<") + 7, html.index(b"<p>Paragraph 40<") + 3, len(html) - 5):
        xp = pm.offset_to_xpointer(probe)
        back = pm.xpointer_to_offset(xp, html)
        assert back <= probe < back + 40
        assert html[back:back + 2] == b"<p"
    assert pm.offset_to_xpointer(1) is None  # before the first block


# ---- lazy builder -----------------------------------------------------------------------------------------------

def test_ensure_builds_once_and_reuses_the_file(cfg, tmp_path, monkeypatch):
    book = write(tmp_path, build_native(doc(P40)))
    pm = mobi_posmap.ensure(cfg, "cid-1", book)
    f = cfg.state / "posmaps" / "cid-1.posmap"
    assert f.is_file() and len(pm) == 40
    monkeypatch.setattr(mobi_posmap, "_decode", lambda p: pytest.fail("decoded again"))
    assert len(mobi_posmap.ensure(cfg, "cid-1", book)) == 40


def test_ensure_rebuilds_a_corrupt_or_old_rules_file(cfg, tmp_path):
    book = write(tmp_path, build_native(doc(P40)))
    f = cfg.state / "posmaps" / "cid-1.posmap"
    f.parent.mkdir()
    f.write_text("garbage")
    assert len(mobi_posmap.ensure(cfg, "cid-1", book)) == 40
    f.write_text(f.read_text().replace("rules=", "rules=0"))
    assert len(mobi_posmap.ensure(cfg, "cid-1", book)) == 40
    assert f"rules={mobi_posmap.RULES}" in f.read_text()


def test_ensure_returns_none_and_remembers_an_unsupported_book(cfg, tmp_path):
    book = write(tmp_path, build_native(doc(P40), compression=17480))
    assert mobi_posmap.ensure(cfg, "cid-2", book) is None
    assert "nomap=1" in (cfg.state / "posmaps" / "cid-2.posmap").read_text()
    assert mobi_posmap.ensure(cfg, "cid-2", book) is None  # from the marker
