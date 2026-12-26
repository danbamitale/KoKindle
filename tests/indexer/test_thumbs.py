import shutil
import subprocess

import pytest
from conftest import make_epub

from kokindle_index import db, thumbs
from kokindle_index.scan import scan

needs_jpeg = pytest.mark.skipif(not (shutil.which("djpeg") and shutil.which("cjpeg")), reason="djpeg/cjpeg not installed")


def make_jpeg(path, w, h):
    ppm = b"P6 %d %d 255\n" % (w, h) + bytes((x * 7 + y) % 256 for y in range(h) for x in range(w) for _ in range(3))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(subprocess.run(["cjpeg", "-quality", "95"], input=ppm, capture_output=True, check=True).stdout)
    return path


def test_reduction_keeps_at_least_the_target_height():
    assert thumbs.reduction(2200) == 4     # 550 >= 480
    assert thumbs.reduction(1200) == 2     # 600; /4 would be 300
    assert thumbs.reduction(4000) == 8     # 500
    assert thumbs.reduction(900) == 1      # /2 would be 450 < 480
    assert thumbs.reduction(None) == 1


def test_jpeg_size_reads_the_frame_header(tmp_path):
    if not shutil.which("cjpeg"):
        pytest.skip("cjpeg not installed")
    assert thumbs.jpeg_size(make_jpeg(tmp_path / "a.jpg", 40, 64)) == (40, 64)
    (tmp_path / "b.png").write_bytes(b"\x89PNG\r\n\x1a\nxxxx")
    assert thumbs.jpeg_size(tmp_path / "b.png") is None


@needs_jpeg
def test_shrink_reduces_a_large_cover_in_place(tmp_path):
    p = make_jpeg(tmp_path / "c.jpg", 400, 2000)
    assert thumbs.shrink(p) is True
    assert thumbs.jpeg_size(p) == (100, 500)
    assert not list(tmp_path.glob("*.tmp"))


@needs_jpeg
def test_shrink_leaves_small_covers_alone(tmp_path):
    p = make_jpeg(tmp_path / "c.jpg", 300, 600)
    before = p.read_bytes()
    assert thumbs.shrink(p) is False
    assert p.read_bytes() == before


def test_shrink_keeps_the_original_when_the_tools_are_missing(tmp_path, monkeypatch):
    p = tmp_path / "c.jpg"
    p.write_bytes(b"not really")
    monkeypatch.setattr(thumbs, "jpeg_size", lambda path: (1400, 2200))
    monkeypatch.setattr(thumbs, "DJPEG", "/nonexistent/djpeg")
    assert thumbs.shrink(p) is False
    assert p.read_bytes() == b"not really"


@needs_jpeg
def test_scan_stores_extracted_epub_covers_reduced(cfg):
    big = make_jpeg(cfg.state / "src.jpg", 400, 2000).read_bytes()
    make_epub(cfg.documents / "A.epub", title="A", creators=["X"], cover_bytes=big)
    conn = db.open_db(cfg)
    scan(cfg, conn)
    cover = conn.execute("select cover from books").fetchone()[0]
    assert thumbs.jpeg_size(cover) == (100, 500)


@needs_jpeg
def test_scan_reduces_covers_extracted_before_this_change(cfg):
    big = make_jpeg(cfg.state / "src.jpg", 400, 2000).read_bytes()
    make_epub(cfg.documents / "A.epub", title="A", creators=["X"], cover_bytes=big)
    conn = db.open_db(cfg)
    import kokindle_index.scan as scan_mod
    real = thumbs.shrink
    thumbs.shrink = lambda p: False
    try:
        scan(cfg, conn)
    finally:
        thumbs.shrink = real
    cover = conn.execute("select cover from books").fetchone()[0]
    assert thumbs.jpeg_size(cover) == (400, 2000)
    scan(cfg, conn)
    assert thumbs.jpeg_size(cover) == (100, 500)


def test_scan_removes_covers_of_deleted_books_only(cfg):
    make_epub(cfg.documents / "A.epub", title="A", creators=["X"], cover_bytes=b"jpgA")
    make_epub(cfg.documents / "B.epub", title="B", creators=["Y"], cover_bytes=b"jpgB")
    conn = db.open_db(cfg)
    scan(cfg, conn)
    covers = {r[0]: r[1] for r in conn.execute("select path, cover from books")}
    stray_tmp = cfg.covers / "x.jpg.tmp"
    stray_tmp.write_bytes(b"in progress")
    (cfg.documents / "B.epub").unlink()
    scan(cfg, conn)
    from pathlib import Path
    assert Path(covers["A.epub"]).is_file()
    assert not Path(covers["B.epub"]).exists()
    assert stray_tmp.exists()


def test_cover_cleanup_keeps_files_named_for_a_book_without_a_cover_row(cfg):
    make_epub(cfg.documents / "A.epub", title="A", creators=["X"], cover_bytes=b"jpgA")
    conn = db.open_db(cfg)
    scan(cfg, conn)
    path = conn.execute("select cover from books").fetchone()[0]
    conn.execute("update books set cover = null")
    conn.commit()
    thumbs.remove_orphans(cfg.covers, conn)
    from pathlib import Path
    assert Path(path).is_file()


def fake_jpeg(w, h):
    """A JPEG start-of-image plus a frame header: enough for jpeg_size, no decoder needed."""
    return b"\xff\xd8\xff\xc0\x00\x0b\x08" + h.to_bytes(2, "big") + w.to_bytes(2, "big") + b"\x01\x01\x11\x00" + b"\0" * 32


def fake_png(w, h):
    return b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + w.to_bytes(4, "big") + h.to_bytes(4, "big") + b"\x08\x02\0\0\0" + b"\0" * 8


def test_image_size_reads_jpeg_and_png(tmp_path):
    (tmp_path / "a.jpg").write_bytes(fake_jpeg(300, 450))
    (tmp_path / "b.png").write_bytes(fake_png(60, 40))
    (tmp_path / "c.bin").write_bytes(b"nope")
    assert thumbs.image_size(tmp_path / "a.jpg") == (300, 450)
    assert thumbs.image_size(tmp_path / "b.png") == (60, 40)
    assert thumbs.image_size(tmp_path / "c.bin") is None
    assert thumbs.image_size(tmp_path / "missing.jpg") is None


def test_plausible_cover_rejects_stock_placeholders(tmp_path):
    cases = {"ok.jpg": (fake_jpeg(300, 450), True),
             "tiny.jpg": (fake_jpeg(60, 40), False),        # the stock 60 x 40 placeholder
             "short.jpg": (fake_jpeg(60, 99), False),
             "edge.jpg": (fake_jpeg(60, 100), True),
             "landscape.jpg": (fake_jpeg(600, 400), True),  # real landscape PDF, comic and deck covers show
             "square.jpg": (fake_jpeg(300, 300), True),
             "wide.png": (fake_png(500, 300), True),
             "tiny.png": (fake_png(60, 40), False),
             "ok.png": (fake_png(300, 450), True),
             "unknown.jpg": (b"not an image", True)}        # size unknown: keep it, as before
    for name, (data, want) in cases.items():
        (tmp_path / name).write_bytes(data)
        assert thumbs.plausible_cover(tmp_path / name) is want, name
