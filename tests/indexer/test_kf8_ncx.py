import random
import struct
import time
import zipfile
from pathlib import Path

import pytest

import kf8_reader
from epub_fixtures import EBOOK_CONVERT, calibre_run, tiny_jpeg, write_epub, xhtml
from test_kf8 import skeleton, two_chapter_book

from kokindle_index import epub, kf8, kf8_html


def nav(items: str) -> str:
    return xhtml(f'<nav xmlns:epub="http://www.idpf.org/2007/ops" epub:type="toc"><ol>{items}</ol></nav>')


def convert(tmp_path, chapters, **kw):
    with epub.open_epub(write_epub(tmp_path / "b.epub", chapters, **kw)) as b:
        book = kf8_html.build(b)
        return book, kf8_reader.read(kf8.build_kf8(book))


def at(r, e) -> bytes:
    return r["text"][kf8_reader.resolve_pos(r, e["pos_fid"], e["offset"]):]


def test_ncx_entries_point_at_chapter_text(tmp_path):
    _, r = convert(tmp_path, {
        "ch1.xhtml": xhtml("<h1>One</h1><p>Alpha</p>"),
        "ch2.xhtml": xhtml('<p>intro</p><h2 id="sec">Two</h2><p>Beta</p>'),
    }, nav=nav('<li><a href="ch1.xhtml">Chapter One</a></li><li><a href="ch2.xhtml#sec">Section Two</a></li>'))
    assert r["header"]["ncx_index"] != kf8_reader.NULL
    ncx = r["ncx"]
    assert [(e["label"], e["depth"], e["parent"]) for e in ncx] == [("Chapter One", 0, -1), ("Section Two", 0, -1)]
    assert at(r, ncx[0]).startswith(b"<h1 ") and at(r, ncx[1]).startswith(b"<h2 ")
    assert r["text"][ncx[0]["pos"]:].startswith(b"<body")
    assert r["text"][ncx[1]["pos"]:].startswith(b"<h2 ")
    assert ncx[0]["length"] == ncx[1]["pos"] - ncx[0]["pos"]
    assert ncx[1]["pos"] + ncx[1]["length"] == len(r["flows"][0])
    assert [name for name, _ in kf8_reader.read_index(r["records"], r["header"]["ncx_index"])[0]] == ["00", "01"]


def test_book_without_toc_gets_one_entry_per_file(tmp_path):
    chapters = {"ch1.xhtml": xhtml('<p>Lead</p><h1><img src="h.jpg"/></h1><h2>Intro <b>Part</b></h2>'),
                "ch2.xhtml": xhtml("<p>No heading</p>")}
    _, r = convert(tmp_path, chapters, files={"c.jpg": tiny_jpeg(), "h.jpg": tiny_jpeg()},
                   cover="c.jpg")
    assert len(r["skeletons"]) == 3
    assert [(e["label"], e["depth"]) for e in r["ncx"]] == [("Intro Part", 0), ("Chapter 2", 0)]
    assert at(r, r["ncx"][0]).startswith(b"<p ") and b"Lead" in at(r, r["ncx"][0])[:40]
    assert b"No heading" in at(r, r["ncx"][1])[:40]


def test_toc_with_every_entry_outside_the_spine_falls_back_to_files(tmp_path):
    _, r = convert(tmp_path, {"ch1.xhtml": xhtml("<h1>Only</h1>")},
                   nav=nav('<li><a href="extra.xhtml">Elsewhere</a></li>'),
                   files={"extra.xhtml": xhtml("<p>x</p>").encode()})
    assert [e["label"] for e in r["ncx"]] == ["Only"]


def test_nested_toc_depths(tmp_path):
    _, r = convert(tmp_path, {
        "p1.xhtml": xhtml('<h1>P1</h1><h2 id="a">A</h2><h3 id="a1">A1</h3><h2 id="b">B</h2>'),
        "p2.xhtml": xhtml("<h1>P2</h1>"),
    }, nav=nav('<li><a href="p1.xhtml">Part I</a><ol><li><a href="p1.xhtml#a">Sec A</a><ol>'
               '<li><a href="p1.xhtml#a1">Sub A1</a></li></ol></li><li><a href="p1.xhtml#b">Sec B</a></li></ol></li>'
               '<li><a href="p2.xhtml">Part II</a></li>'))
    ncx = r["ncx"]
    assert [(e["label"], e["depth"], e["parent"]) for e in ncx] == [
        ("Part I", 0, -1), ("Part II", 0, -1), ("Sec A", 1, 0), ("Sec B", 1, 0), ("Sub A1", 2, 2)]
    tags = [e["tags"] for e in ncx]
    assert (tags[0][22], tags[0][23]) == ([2], [3]) and (tags[2][22], tags[2][23]) == ([4], [4])
    assert all(22 not in t for t in (tags[1], tags[3], tags[4]))
    for e, head in zip(ncx, (b"<h1 ", b"<h1 ", b'<h2 id="a"', b'<h2 id="b"', b'<h3 id="a1"')):
        assert at(r, e).startswith(head)
    end = {e["label"]: e["pos"] + e["length"] for e in ncx}
    pos = {e["label"]: e["pos"] for e in ncx}
    assert end["Part I"] == end["Sec B"] == pos["Part II"]
    assert end["Sec A"] == pos["Sec B"] and end["Sub A1"] == pos["Sec B"]
    assert end["Part II"] == len(r["flows"][0])


def test_depth_gaps_are_closed():
    r = kf8_reader.read(kf8.build_kf8(two_chapter_book(ncx=[("A", 0, 0, 0), ("B", 2, 0, 0), ("C", 1, 1, 0)])))
    assert [(e["label"], e["depth"], e["parent"]) for e in r["ncx"]] == [("A", 0, -1), ("B", 1, 0), ("C", 1, 0)]


@pytest.mark.parametrize("n, width", [(16, 2), (256, 2), (257, 3)])
def test_ncx_name_width_follows_the_largest_index(n, width):
    r = kf8_reader.read(kf8.build_kf8(two_chapter_book(ncx=[(f"L{i}", 0, i % 2, 0) for i in range(n)])))
    names = [name for name, _ in kf8_reader.read_index(r["records"], r["header"]["ncx_index"])[0]]
    assert names == [f"{i:0{width}X}" for i in range(n)]
    assert [e["label"] for e in r["ncx"]] == [f"L{i}" for i in range(n)]


def test_large_ncx_splits_index_and_cncx_records():
    n = 5000
    files = [(skeleton(str(i)), [f"<h1>H{i}</h1>".encode()]) for i in range(n)]
    labels = [f"A long chapter label to fill the CNCX records {i}" for i in range(n)]
    r = kf8_reader.read(kf8.build_kf8(two_chapter_book(files=files, ncx=[(s, 0, i, 0) for i, s in enumerate(labels)])))
    recs, first = r["records"], r["header"]["ncx_index"]
    n_data, n_cncx = (struct.unpack(">I", recs[first][o:o + 4])[0] for o in (24, 52))
    assert n_data >= 2 and n_cncx >= 2
    assert all(len(rec) <= 64512 for rec in recs[first:first + 1 + n_data + n_cncx])
    assert [e["label"] for e in r["ncx"]] == labels
    for i in (0, 2000, n - 1):
        assert at(r, r["ncx"][i]).startswith(f"<h1>H{i}<".encode())


def test_ncx_lengths_end_at_the_next_later_entry_of_same_or_lower_depth():
    rng = random.Random(7)
    for _ in range(200):
        n = rng.randint(0, 40)
        # Ties and out-of-order positions included: TOCs are not always in text order.
        entries = [(rng.randint(0, 30), rng.randint(0, 4)) for _ in range(n)]
        end = 31
        expected = [min((p for p, d in entries[i + 1:] if d <= depth and p > pos), default=end) - pos
                    for i, (pos, depth) in enumerate(entries)]
        assert kf8._ncx_lengths(entries, end) == expected, entries


def test_a_huge_toc_builds_quickly():
    n_files, per_file = 2000, 5
    files, ncx = [], []
    for k in range(n_files):
        sk = skeleton(f"F{k}")
        body = b"".join(f'<h2 aid="S{k}x{j}">Section {k}.{j}</h2><p>text</p>'.encode() for j in range(per_file))
        files.append((sk, [body]))
        insert = sk.rindex(b"</body>")
        for j in range(per_file):
            ncx.append((f"Section {k}.{j}", (0, 1, 2, 1, 2)[j], k, insert + body.index(f'"S{k}x{j}"'.encode()) - 8))
    book = two_chapter_book(files=files, ncx=ncx)
    t = time.perf_counter()
    kf8.build_kf8(book)
    assert time.perf_counter() - t < 2.0
    assert len(ncx) == 10000


def test_ncx_entry_outside_the_book_is_rejected():
    with pytest.raises(ValueError):
        kf8.build_kf8(two_chapter_book(ncx=[("X", 0, 2, 0)]))


@pytest.mark.skipif(not Path(EBOOK_CONVERT).exists(), reason="calibre not installed")
def test_calibre_reads_our_ncx(tmp_path):
    with epub.open_epub(write_epub(tmp_path / "b.epub", {
        "p1.xhtml": xhtml('<h1>P1</h1><h2 id="a">A</h2>'), "p2.xhtml": xhtml("<h1>P2</h1>")},
            nav=nav('<li><a href="p1.xhtml">Part I</a><ol><li><a href="p1.xhtml#a">Sec A</a></li></ol></li>'
                    '<li><a href="p2.xhtml">Part II</a></li>'))) as b:
        out = tmp_path / "out.azw3"
        with open(out, "wb") as f:
            kf8.write_kf8(f, kf8_html.build(b))
    back = tmp_path / "back.epub"
    calibre_run(out, back)
    with zipfile.ZipFile(back) as z:
        toc = z.read(next(n for n in z.namelist() if n.endswith(".ncx"))).decode()
    assert toc.index("Part I") < toc.index("Sec A") < toc.index("Part II")


def test_duplicate_same_depth_targets_overlap_with_equal_full_length():
    """calibre's behaviour (checked with its binary): both duplicates run to the next different position."""
    r = kf8_reader.read(kf8.build_kf8(two_chapter_book(ncx=[("A", 0, 0, 0), ("B", 0, 0, 0), ("C", 0, 1, 0)])))
    a, b, c = r["ncx"]
    assert a["pos"] == b["pos"] and a["length"] == b["length"] > 0
    assert a["pos"] + a["length"] == c["pos"] and c["pos"] + c["length"] == len(r["flows"][0])


def test_out_of_order_toc_keeps_positive_lengths_that_may_overlap():
    """Documented: a length runs to the next *later* entry at a greater position, so an out-of-order TOC
    (a real-book quirk) still gets positive lengths, and an entry can then cover an earlier-listed one."""
    r = kf8_reader.read(kf8.build_kf8(two_chapter_book(ncx=[("Late", 0, 1, 0), ("Early", 0, 0, 0)])))
    late, early = r["ncx"]
    assert early["pos"] < late["pos"]
    for e in (late, early):
        assert e["length"] > 0 and e["pos"] + e["length"] == len(r["flows"][0])


def test_oversized_cncx_string_is_rejected():
    with pytest.raises(ValueError, match="CNCX"):
        kf8._cncx(["x" * 70000])


def test_toc_labels_keep_multibyte_text_and_decode_entities(tmp_path):
    label = "Café & 漢字 \U0001f600 <b>"
    _, r = convert(tmp_path, {"c1.xhtml": xhtml("<h1>Tom &amp; Jerry é</h1>"), "c2.xhtml": xhtml("<p>x</p>")},
                   nav=nav('<li><a href="c1.xhtml">Caf&eacute; &amp; 漢字 \U0001f600 &lt;b&gt;</a></li>'
                           '<li><a href="c2.xhtml">Plain</a></li>'))
    assert [e["label"] for e in r["ncx"]] == [label, "Plain"]
    _, r = convert(tmp_path, {"c1.xhtml": xhtml("<h1>Tom &amp; Jerry é</h1>"), "c2.xhtml": xhtml("<p>x</p>")})
    assert [e["label"] for e in r["ncx"]] == ["Tom & Jerry é", "Chapter 2"]


def test_long_labels_are_capped(tmp_path):
    long = "wé " * 30000
    _, r = convert(tmp_path, {"c1.xhtml": xhtml(f"<h1>{long}</h1>"), "c2.xhtml": xhtml("<p>x</p>")})
    assert 0 < len(r["ncx"][0]["label"]) <= 255
    _, r = convert(tmp_path, {"c1.xhtml": xhtml("<h1>One</h1>"), "c2.xhtml": xhtml("<p>x</p>")},
                   nav=nav(f'<li><a href="c1.xhtml">{long}</a></li><li><a href="c2.xhtml">Two</a></li>'))
    assert 0 < len(r["ncx"][0]["label"]) <= 255 and r["ncx"][1]["label"] == "Two"


def test_children_of_a_toc_entry_outside_the_spine_do_not_join_an_earlier_entry(tmp_path):
    chapters = {f"c{i}.xhtml": xhtml(f"<h1>H{i}</h1>") for i in range(1, 5)}
    _, r = convert(tmp_path, chapters, files={"extra.xhtml": xhtml("<p>x</p>").encode()}, nav=nav(
        '<li><a href="c1.xhtml">Intro</a></li>'
        '<li><a href="extra.xhtml">Part</a><ol><li><a href="c2.xhtml">A</a></li><li><a href="c3.xhtml">B</a>'
        '<ol><li><a href="extra.xhtml#x">Gone</a><ol><li><a href="c4.xhtml">Deep</a></li></ol></li></ol></li></ol></li>'))
    assert [(e["label"], e["depth"], e["parent"]) for e in r["ncx"]] == [
        ("Intro", 0, -1), ("A", 0, -1), ("B", 0, -1), ("Deep", 1, 2)]
