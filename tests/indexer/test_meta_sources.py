import pytest
from conftest import credits, make_ccdb, make_epub, make_koreader_sdr

from kokindle_index.meta_sources import CcIndex, extract_cover, parse_lua, read_koreader, read_opf


def test_parse_lua_handles_escapes_nesting_and_comments():
    src = '-- header\nreturn {\n ["a"] = "x\\"y\\\\z\\n\\065",\n ["n"] = -1.5e2,\n ["t"] = true,\n' \
          ' ["f"] = false,\n bare = { [1] = 1, [2] = "two", },\n ["nil"] = nil,\n}\n'
    assert parse_lua(src) == {"a": 'x"y\\z\nA', "n": -150.0, "t": True, "f": False,
                              "bare": {1: 1, 2: "two"}, "nil": None}


def test_koreader_reads_props_and_progress(tmp_path):
    book = tmp_path / "Player of Games - Iain M. Banks.epub"
    book.write_bytes(b"x")
    make_koreader_sdr(book, {"title": "The Player of Games", "authors": "Iain M. Banks\nSomeone Else",
                             "series": "Culture #1"}, percent=0.3798, status="complete")
    got = read_koreader(book)
    assert got["title"] == "The Player of Games"
    assert got["authors"] == ["Iain M. Banks", "Someone Else"]
    assert got["series"] == "Culture #1"
    assert got["progress"] == pytest.approx(0.3798)
    assert got["read_state"] == "finished"


@pytest.mark.parametrize("status,percent,expected", [
    ("reading", None, "reading"), ("on hold", None, "reading"), ("abandoned", None, "reading"),
    (None, 0.2, "reading"), (None, None, None)])
def test_koreader_status_map(tmp_path, status, percent, expected):
    book = tmp_path / "b.pdf"
    book.write_bytes(b"x")
    make_koreader_sdr(book, {"title": "B"}, percent=percent, status=status)
    assert read_koreader(book).get("read_state") == expected


def test_koreader_missing_or_broken_sidecar(tmp_path):
    book = tmp_path / "c.pdf"
    book.write_bytes(b"x")
    assert read_koreader(book) == {}
    sdr = tmp_path / "c.sdr"
    sdr.mkdir()
    (sdr / "metadata.pdf.lua").write_text("return { [\"doc_props\"] = { ")
    assert read_koreader(book) == {}


def test_opf_epub2_calibre_series_and_cover(tmp_path):
    p = make_epub(tmp_path / "a.epub", title="Use of Weapons", creators=["Iain M. Banks"],
                  calibre_series="Culture", series_index="3", cover_bytes=b"\xff\xd8jpg")
    got = read_opf(p)
    assert got["title"] == "Use of Weapons"
    assert got["authors"] == ["Iain M. Banks"]
    assert got["series"] == "Culture" and got["series_index"] == "3"
    assert got["cover_member"].endswith(".jpg") and got["cover_ext"] == "jpg"


def test_opf_epub3_cover_image_and_collection(tmp_path):
    p = make_epub(tmp_path / "b.epub", title="T", creators=["A", "B"], collection="Discworld",
                  series_index="2", cover_bytes=b"img", epub3=True)
    got = read_opf(p)
    assert got["series"] == "Discworld" and got["series_index"] == "2"
    assert got["authors"] == ["A", "B"]
    assert got["cover_member"] == "OEBPS/images/cover.jpg"


def test_opf_bad_zip_returns_empty(tmp_path):
    p = tmp_path / "bad.epub"
    p.write_bytes(b"not a zip at all")
    assert read_opf(p) == {}


def test_opf_missing_container_returns_empty(tmp_path):
    import zipfile
    p = tmp_path / "nocontainer.epub"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
    assert read_opf(p) == {}


def test_extract_cover_writes_file(tmp_path):
    p = make_epub(tmp_path / "a.epub", title="T", creators=[], cover_bytes=b"abc")
    dest = tmp_path / "covers" / "x.jpg"
    assert extract_cover(p, read_opf(p)["cover_member"], dest) is True
    assert dest.read_bytes() == b"abc"


def test_extract_cover_skips_over_2mib(tmp_path):
    p = make_epub(tmp_path / "a.epub", title="T", creators=[], cover_bytes=b"\0" * 2097153)
    dest = tmp_path / "covers" / "x.jpg"
    assert extract_cover(p, read_opf(p)["cover_member"], dest) is False
    assert not dest.exists()


def test_ccindex_maps_columns(tmp_path):
    cc = tmp_path / "cc.db"
    make_ccdb(cc, [
        {"p_uuid": "u1", "p_location": "/docs/a.pdf", "p_titles_0_nominal": "A",
         "j_credits": credits("X Y", "Z"), "p_percentFinished": 53.6, "p_lastAccess": 123,
         "p_thumbnail": "/thumb.jpg"},
        {"p_uuid": "u2", "p_location": "/elsewhere/b.pdf"},
    ])
    idx = CcIndex(cc, "/docs")
    got = idx.get("/docs/a.pdf")
    assert got == {"cc_uuid": "u1", "title": "A", "authors": ["X Y", "Z"], "progress": pytest.approx(0.536),
                   "last_access": 123, "thumbnail": "/thumb.jpg"}
    assert idx.get("/docs/unknown.pdf") is None
    assert idx.get("/elsewhere/b.pdf") is None
    assert CcIndex(tmp_path / "missing.db", "/docs").get("/docs/a.pdf") is None


def test_ccindex_falls_back_to_p_cover(tmp_path):
    cc = tmp_path / "cc.db"
    make_ccdb(cc, [{"p_uuid": "u", "p_location": "/docs/a.pdf", "p_thumbnail": "", "p_cover": "/c.jpg"}])
    assert CcIndex(cc, "/docs").get("/docs/a.pdf")["thumbnail"] == "/c.jpg"


# --- embedded MOBI covers -----------------------------------------------------------

def _img(w, h):
    return (b"\xff\xd8\xff\xc0\x00\x0b\x08" + h.to_bytes(2, "big") + w.to_bytes(2, "big")
            + b"\x01\x01\x11\x00" + b"\0" * 32)


def _mobi(tmp_path, images, cover_index, name="b.mobi"):
    from kokindle_index.mobi import build_mobi
    p = tmp_path / name
    p.write_bytes(build_mobi(b"<html><body>hi</body></html>", images, title="T", authors=["A"],
                             cover_index=cover_index))
    return p


def test_extract_mobi_cover_uses_exth_201_offset(tmp_path):
    from kokindle_index.meta_sources import extract_mobi_cover
    cover = _img(300, 450)
    book = _mobi(tmp_path, [_img(10, 10), cover, _img(20, 20)], cover_index=2)
    dest = extract_mobi_cover(book, tmp_path / "covers" / "cid")
    assert dest == tmp_path / "covers" / "cid.jpg" and dest.read_bytes() == cover
    assert not list((tmp_path / "covers").glob("*.tmp"))


def test_extract_mobi_cover_falls_back_to_thumbnail_offset_202(tmp_path):
    import struct

    from kokindle_index.meta_sources import extract_mobi_cover
    book = _mobi(tmp_path, [_img(10, 10), _img(300, 450)], cover_index=2)
    data = bytearray(book.read_bytes())
    pos = data.index(struct.pack(">II", 201, 12))  # an EXTH record: type, length
    data[pos:pos + 4] = struct.pack(">I", 999)     # 201 is now unknown; 202 still points at the cover
    book.write_bytes(bytes(data))
    assert extract_mobi_cover(book, tmp_path / "cid").read_bytes() == _img(300, 450)


def test_extract_mobi_cover_none_without_cover_or_with_drm_or_junk(tmp_path):
    from kokindle_index.meta_sources import extract_mobi_cover
    assert extract_mobi_cover(_mobi(tmp_path, [_img(300, 450)], cover_index=None, name="a.mobi"), tmp_path / "a") is None
    # offset points at a record that is not an image
    book = _mobi(tmp_path, [b"not an image at all" * 3], cover_index=1, name="b.mobi")
    assert extract_mobi_cover(book, tmp_path / "b") is None
    drm = bytearray(_mobi(tmp_path, [_img(300, 450)], cover_index=1, name="c.mobi").read_bytes())
    rec0 = int.from_bytes(drm[78:82], "big")
    drm[rec0 + 12:rec0 + 14] = (2).to_bytes(2, "big")  # PalmDOC encryption type
    (tmp_path / "c.mobi").write_bytes(bytes(drm))
    assert extract_mobi_cover(tmp_path / "c.mobi", tmp_path / "c") is None
    (tmp_path / "d.mobi").write_bytes(b"short")
    assert extract_mobi_cover(tmp_path / "d.mobi", tmp_path / "d") is None
    assert extract_mobi_cover(tmp_path / "missing.mobi", tmp_path / "e") is None
    assert not list(tmp_path.glob("[a-e].jp*"))


def test_extract_mobi_cover_skips_oversize_image(tmp_path, monkeypatch):
    from kokindle_index import meta_sources
    book = _mobi(tmp_path, [_img(300, 450)], cover_index=1)
    monkeypatch.setattr(meta_sources, "COVER_MAX_BYTES", 10)
    assert meta_sources.extract_mobi_cover(book, tmp_path / "cid") is None


def test_extract_mobi_cover_reads_only_the_needed_records(tmp_path, monkeypatch):
    from kokindle_index import meta_sources
    big = [b"\xff\xd8" + b"x" * 400_000 for _ in range(5)]
    book = _mobi(tmp_path, big + [_img(300, 450)], cover_index=6)
    read = []
    real = open

    def spy(*a, **k):
        f = real(*a, **k)
        orig = f.read
        f.read = lambda n=-1: (read.append(n), orig(n))[1]
        return f
    monkeypatch.setattr("builtins.open", spy)
    assert meta_sources.extract_mobi_cover(book, tmp_path / "cid") is not None
    assert -1 not in read and sum(read) < 100_000
