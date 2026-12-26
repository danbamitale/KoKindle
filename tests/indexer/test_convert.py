import os
import re
import subprocess
import sys
from pathlib import Path

import kf8_reader
import pytest
from epub_fixtures import write_epub, xhtml
from mobi_reader import read

from kokindle_index import convert, db, edits, kf8
from kokindle_index.config import IndexerError
from kokindle_index.scan import scan


@pytest.fixture
def conn(cfg):
    write_epub(cfg.documents / "S" / "Dune - Frank Herbert.epub",
               {"c1.xhtml": xhtml("<h1>Book One</h1><p>Spice</p>")}, title="Dune", creators=("Frank Herbert",))
    (cfg.documents / "x.pdf").write_bytes(b"pdf")
    c = db.open_db(cfg)
    scan(cfg, c)
    return c


def test_convert_writes_a_cached_mobi_named_by_content_id(cfg, conn, monkeypatch):
    monkeypatch.setenv("KOKINDLE_KF8", "0")
    info = convert.book_info(conn, "S/Dune - Frank Herbert.epub")
    r = convert.convert_book(cfg, info)
    out = cfg.state / "converted" / f"{info['content_id']}.mobi"
    assert r == {"path": "S/Dune - Frank Herbert.epub", "out": str(out), "cached": False}
    m = read(out.read_bytes())
    assert m["full_name"] == "Dune" and m["exth"][100] == [b"Frank Herbert"]
    assert b"<h1>Book One</h1>" in m["text"] and b"Spice" in m["text"]
    assert convert.convert_book(cfg, info)["cached"] is True


def test_a_new_book_opens_at_the_cover_not_a_set_start(cfg, conn):
    r = convert.convert_book(cfg, convert.book_info(conn, "S/Dune - Frank Herbert.epub"))
    assert 116 not in read(open(r["out"], "rb").read())["exth"]


def test_overrides_and_newer_source_are_honoured(cfg, conn):
    edits.set_authors(cfg, conn, "S/Dune - Frank Herbert.epub", ["F. Herbert"])
    info = convert.book_info(conn, "S/Dune - Frank Herbert.epub")
    out = convert.convert_book(cfg, info)["out"]
    assert read(open(out, "rb").read())["exth"][100] == [b"F. Herbert"]
    src = cfg.documents / "S/Dune - Frank Herbert.epub"
    later = os.stat(out).st_mtime + 10
    os.utime(src, (later, later))
    assert convert.convert_book(cfg, info)["cached"] is False


def test_a_new_converter_version_reconverts_in_place_keeping_progress(cfg, conn, monkeypatch):
    monkeypatch.setenv("KOKINDLE_KF8", "0")
    info = convert.book_info(conn, "S/Dune - Frank Herbert.epub")
    out = convert.convert_book(cfg, info)["out"]
    sdr = cfg.state / "converted" / f"{info['content_id']}.sdr"
    sdr.mkdir()
    monkeypatch.setattr(convert, "VERSION", convert.VERSION + 1)
    r = convert.convert_book(cfg, info)
    assert (r["cached"], r["out"]) == (False, out) and sdr.is_dir()
    assert convert.convert_book(cfg, info)["cached"] is True


def test_only_indexed_epubs_convert(cfg, conn):
    with pytest.raises(IndexerError, match="^not an EPUB or CBZ: x.pdf$"):
        convert.book_info(conn, "x.pdf")
    with pytest.raises(IndexerError, match="^not found: nope.epub$"):
        convert.book_info(conn, "nope.epub")


def test_cbz_pages_become_one_image_per_page_in_natural_order(cfg):
    import zipfile
    p = cfg.documents / "Comic.cbz"
    with zipfile.ZipFile(p, "w") as z:
        for name in ("p10.jpg", "p2.png", "p1.jpg", "__MACOSX/._p1.jpg", "notes.txt", ".hidden.jpg"):
            z.writestr(name, b"\xff\xd8" + name.encode())
    c = db.open_db(cfg)
    scan(cfg, c)
    out = convert.convert_book(cfg, convert.book_info(c, "Comic.cbz"))["out"]
    m = read(open(out, "rb").read())
    imgs = m["records"][m["first_image"]:m["first_image"] + 3]
    assert imgs == [b"\xff\xd8p1.jpg", b"\xff\xd8p2.png", b"\xff\xd8p10.jpg"]
    assert m["text"].count(b"<img recindex=") == 3 and m["text"].count(b"<mbp:pagebreak/>") == 2
    assert m["exth"][201] == [b"\0\0\0\0"]


def test_failed_write_leaves_no_temp_file(cfg, conn, monkeypatch):
    monkeypatch.setenv("KOKINDLE_KF8", "0")
    info = convert.book_info(conn, "S/Dune - Frank Herbert.epub")

    def boom(*a, **k):
        raise OSError("No space left on device")
    monkeypatch.setattr(convert.mobi, "write_mobi", boom)
    with pytest.raises(OSError):
        convert.convert_book(cfg, info)
    assert [p.name for p in (cfg.state / "converted").glob("*")] == [f"{info['content_id']}.lock"]


DUNE = "S/Dune - Frank Herbert.epub"


def _stamp(r):
    out = Path(r["out"])
    return out.with_suffix(".version" if out.suffix == ".mobi" else ".kf8.version").read_text()


def test_kf8_on_writes_version_8_azw3(cfg, conn, monkeypatch):
    monkeypatch.setenv("KOKINDLE_KF8", "1")
    info = convert.book_info(conn, DUNE)
    r = convert.convert_book(cfg, info)
    assert r["out"] == str(cfg.state / "converted" / f"{info['content_id']}.azw3") and r["cached"] is False
    k = kf8_reader.read(open(r["out"], "rb").read())
    assert k["version"] == 8 and b"Spice" in k["text"]
    assert _stamp(r) == "8-kf8"
    assert convert.convert_book(cfg, info)["cached"] is True


def test_kf8_is_default(cfg, conn, monkeypatch):
    monkeypatch.delenv("KOKINDLE_KF8", raising=False)
    r = convert.convert_book(cfg, convert.book_info(conn, DUNE))
    assert r["out"].endswith(".azw3") and _stamp(r) == "8-kf8"


def test_kf8_off_writes_mobi6(cfg, conn, monkeypatch):
    monkeypatch.setenv("KOKINDLE_KF8", "0")
    r = convert.convert_book(cfg, convert.book_info(conn, DUNE))
    assert r["out"].endswith(".mobi") and read(open(r["out"], "rb").read())["full_name"] == "Dune"
    assert _stamp(r) == "6"


def test_kf8_failure_falls_back_to_mobi6_and_leaves_no_temp(cfg, conn, monkeypatch, capsys):
    monkeypatch.setenv("KOKINDLE_KF8", "1")

    def boom(f, book):
        f.write(b"partial kf8 bytes")
        raise RuntimeError("boom")

    monkeypatch.setattr(kf8, "write_kf8", boom)
    info = convert.book_info(conn, DUNE)
    r = convert.convert_book(cfg, info)
    assert r["out"] == str(cfg.state / "converted" / f"{info['content_id']}.mobi") and r["cached"] is False
    assert read(open(r["out"], "rb").read())["full_name"] == "Dune"
    assert sorted(p.name for p in (cfg.state / "converted").iterdir()) == [
        f"{info['content_id']}.kf8.version", f"{info['content_id']}.lock", f"{info['content_id']}.mobi",
        f"{info['content_id']}.version"]
    cap = capsys.readouterr()
    assert cap.out == "" and "RuntimeError: boom" in cap.err and cap.err.count("\n") == 1


def _failing_kf8(monkeypatch):
    def boom(f, book):
        raise RuntimeError("boom")
    monkeypatch.setattr(kf8, "write_kf8", boom)


def test_after_a_kf8_failure_the_mobi_is_served_from_cache_without_retry(cfg, conn, monkeypatch, capsys):
    monkeypatch.setenv("KOKINDLE_KF8", "1")
    _failing_kf8(monkeypatch)
    info = convert.book_info(conn, DUNE)
    first = convert.convert_book(cfg, info)
    st = os.stat(first["out"])
    assert "boom" in capsys.readouterr().err
    calls = []
    monkeypatch.setattr(convert, "_write_kf8", lambda *a: calls.append(a))
    second = convert.convert_book(cfg, info)
    assert second == {**first, "cached": True} and calls == []
    st2 = os.stat(second["out"])
    assert (st2.st_ino, st2.st_mtime_ns) == (st.st_ino, st.st_mtime_ns)
    assert capsys.readouterr().err == ""


def test_a_fresh_mobi6_is_reused_when_kf8_first_fails(cfg, conn, monkeypatch):
    monkeypatch.setenv("KOKINDLE_KF8", "0")
    info = convert.book_info(conn, DUNE)
    first = convert.convert_book(cfg, info)
    st = os.stat(first["out"])
    monkeypatch.setenv("KOKINDLE_KF8", "1")
    _failing_kf8(monkeypatch)
    r = convert.convert_book(cfg, info)
    assert r == {**first, "cached": True} and os.stat(r["out"]).st_ino == st.st_ino
    assert os.stat(r["out"]).st_mtime_ns == st.st_mtime_ns


def test_a_newer_source_retries_kf8_after_a_failure(cfg, conn, monkeypatch):
    monkeypatch.setenv("KOKINDLE_KF8", "1")
    real = kf8.write_kf8
    _failing_kf8(monkeypatch)
    info = convert.book_info(conn, DUNE)
    convert.convert_book(cfg, info)
    monkeypatch.setattr(kf8, "write_kf8", real)
    src = cfg.documents / DUNE
    later = os.stat(cfg.state / "converted" / f"{info['content_id']}.kf8.version").st_mtime + 10
    os.utime(src, (later, later))
    r = convert.convert_book(cfg, info)
    assert r["out"].endswith(".azw3") and r["cached"] is False and _stamp(r) == "8-kf8"


@pytest.mark.parametrize("kill", [SystemExit, KeyboardInterrupt])
def test_a_killed_kf8_attempt_falls_back_to_mobi6_next_time(cfg, conn, monkeypatch, kill):
    """A timed-out convert is killed, so no except branch runs: the marker must already be there."""
    monkeypatch.setenv("KOKINDLE_KF8", "1")

    def killed(f, book):
        f.write(b"partial")
        raise kill()
    monkeypatch.setattr(kf8, "write_kf8", killed)
    info = convert.book_info(conn, DUNE)
    with pytest.raises(kill):
        convert.convert_book(cfg, info)
    calls = []
    monkeypatch.setattr(convert, "_write_kf8", lambda *a: calls.append(a))
    r = convert.convert_book(cfg, info)
    assert r["out"].endswith(".mobi") and calls == []
    assert read(open(r["out"], "rb").read())["full_name"] == "Dune"


def test_a_successful_kf8_build_replaces_the_pre_attempt_marker(cfg, conn, monkeypatch):
    monkeypatch.setenv("KOKINDLE_KF8", "1")
    seen = []
    real = convert._write_kf8

    def spy(f, src, info, *rest):
        seen.append((cfg.state / "converted" / f"{info['content_id']}.kf8.version").read_text())
        real(f, src, info, *rest)
    monkeypatch.setattr(convert, "_write_kf8", spy)
    r = convert.convert_book(cfg, convert.book_info(conn, DUNE))
    assert seen == ["fail-8-kf8"] and _stamp(r) == "8-kf8" and r["out"].endswith(".azw3")


def _dead_pid() -> int:
    p = subprocess.Popen([sys.executable, "-c", ""])
    p.wait()
    return p.pid


def test_temp_files_of_dead_conversions_are_removed(cfg, conn, monkeypatch):
    """Under the book lock no other writer of this book is alive, so a live pid is a reused one."""
    monkeypatch.setenv("KOKINDLE_KF8", "1")
    info = convert.book_info(conn, DUNE)
    d = cfg.state / "converted"
    d.mkdir(parents=True)
    cid, dead, reused = info["content_id"], _dead_pid(), os.getppid()
    stale = [d / f"{cid}.azw3.{dead}.tmp", d / f"{cid}.mobi.{dead}.tmp", d / f"{cid}.azw3.{reused}.tmp"]
    kept = [d / f"other.azw3.{dead}.tmp"]
    for p in stale + kept:
        p.write_bytes(b"x" * 10)
    convert.convert_book(cfg, info)
    assert [p.exists() for p in stale] == [False, False, False] and all(p.exists() for p in kept)


def test_toggling_kf8_reconverts_and_never_serves_the_other_format(cfg, conn, monkeypatch):
    info = convert.book_info(conn, DUNE)
    monkeypatch.setenv("KOKINDLE_KF8", "0")
    mobi_r = convert.convert_book(cfg, info)
    monkeypatch.setenv("KOKINDLE_KF8", "1")
    kf8_r = convert.convert_book(cfg, info)
    assert kf8_r["cached"] is False and kf8_r["out"] != mobi_r["out"] and _stamp(kf8_r) == "8-kf8"
    assert kf8_reader.read(open(kf8_r["out"], "rb").read())["version"] == 8
    monkeypatch.setenv("KOKINDLE_KF8", "0")
    again = convert.convert_book(cfg, info)
    assert again == {**mobi_r, "cached": True} and _stamp(again) == "6"


def test_a_stale_stamp_of_the_other_format_does_not_make_a_file_cached(cfg, conn, monkeypatch):
    monkeypatch.setenv("KOKINDLE_KF8", "1")
    info = convert.book_info(conn, DUNE)
    r = convert.convert_book(cfg, info)
    Path(r["out"]).with_suffix(".kf8.version").write_text("6")
    assert convert.convert_book(cfg, info)["cached"] is False


def test_cbz_is_always_mobi6(cfg, monkeypatch):
    import zipfile
    monkeypatch.setenv("KOKINDLE_KF8", "1")
    with zipfile.ZipFile(cfg.documents / "C.cbz", "w") as z:
        z.writestr("p1.jpg", b"\xff\xd8x")
    c = db.open_db(cfg)
    scan(cfg, c)
    r = convert.convert_book(cfg, convert.book_info(c, "C.cbz"))
    assert r["out"].endswith(".mobi") and _stamp(r) == "6"


def _mobi6_then_kf8_default(cfg, conn, monkeypatch, sdr):
    info = convert.book_info(conn, DUNE)
    monkeypatch.setenv("KOKINDLE_KF8", "0")
    first = convert.convert_book(cfg, info)
    if sdr:
        Path(first["out"]).with_suffix(".sdr").mkdir()
    monkeypatch.delenv("KOKINDLE_KF8", raising=False)
    return info, first


def test_a_book_with_a_saved_position_keeps_its_mobi6(cfg, conn, monkeypatch):
    info, first = _mobi6_then_kf8_default(cfg, conn, monkeypatch, sdr=True)
    st = os.stat(first["out"])
    r = convert.convert_book(cfg, info)
    assert r == {**first, "cached": True} and r["out"].endswith(".mobi")
    assert os.stat(r["out"]).st_ino == st.st_ino and not list((cfg.state / "converted").glob("*.azw3"))


def test_a_mobi6_without_a_saved_position_converts_to_kf8(cfg, conn, monkeypatch):
    info, first = _mobi6_then_kf8_default(cfg, conn, monkeypatch, sdr=False)
    r = convert.convert_book(cfg, info)
    assert r["out"].endswith(".azw3") and r["cached"] is False and _stamp(r) == "8-kf8"


def test_an_evicted_mobi6_with_mobi6_state_is_rebuilt_as_mobi6(cfg, conn, monkeypatch):
    """The cache limit removes the .mobi but keeps the .sdr: its .mbs position must stay usable."""
    info, first = _mobi6_then_kf8_default(cfg, conn, monkeypatch, sdr=True)
    (Path(first["out"]).with_suffix(".sdr") / f"{info['content_id']}x.mbs").write_bytes(b"mobi6 state")
    Path(first["out"]).unlink()
    Path(first["out"]).with_suffix(".version").unlink()
    r = convert.convert_book(cfg, info)
    assert r["out"] == first["out"] and r["cached"] is False
    assert not list((cfg.state / "converted").glob("*.azw3"))


def test_a_saved_position_survives_a_converter_version_bump_on_mobi6(cfg, conn, monkeypatch):
    info, first = _mobi6_then_kf8_default(cfg, conn, monkeypatch, sdr=True)
    monkeypatch.setattr(convert, "VERSION", convert.VERSION + 1)
    r = convert.convert_book(cfg, info)
    assert r["out"] == first["out"] and r["cached"] is False and Path(r["out"]).with_suffix(".sdr").is_dir()


def test_an_existing_kf8_copy_is_served_even_if_an_old_mobi6_has_a_saved_position(cfg, conn, monkeypatch):
    info, first = _mobi6_then_kf8_default(cfg, conn, monkeypatch, sdr=False)
    kf8_r = convert.convert_book(cfg, info)
    Path(first["out"]).with_suffix(".sdr").mkdir()
    assert convert.convert_book(cfg, info) == {**kf8_r, "cached": True}


def test_a_stale_kf8_copy_is_rebuilt_not_downgraded_to_a_leftover_mobi6(cfg, conn, monkeypatch):
    info, first = _mobi6_then_kf8_default(cfg, conn, monkeypatch, sdr=False)
    kf8_r = convert.convert_book(cfg, info)
    Path(first["out"]).with_suffix(".sdr").mkdir()
    src = cfg.documents / DUNE
    later = os.stat(kf8_r["out"]).st_mtime + 10
    os.utime(src, (later, later))
    r = convert.convert_book(cfg, info)
    assert r["out"] == kf8_r["out"] and r["cached"] is False and _stamp(r) == "8-kf8"
    assert kf8_reader.read(open(r["out"], "rb").read())["version"] == 8


def test_a_second_convert_waits_for_the_live_build_and_serves_its_copy(cfg, conn, monkeypatch):
    """A second tap runs a second process: without the per-book lock it sees the pre-attempt marker and
    builds a parallel MOBI6."""
    import threading
    monkeypatch.setenv("KOKINDLE_KF8", "1")
    info = convert.book_info(conn, DUNE)
    real, second, calls = convert._write_kf8, {}, []

    def spy(f, src, info, *rest):
        calls.append(1)
        if len(calls) == 1:
            t = threading.Thread(target=lambda: second.update(convert.convert_book(cfg, info)), daemon=True)
            t.start()
            t.join(0.5)
            second["waited"] = t.is_alive()
            second["thread"] = t
        real(f, src, info, *rest)
    monkeypatch.setattr(convert, "_write_kf8", spy)
    first = convert.convert_book(cfg, info)
    second["thread"].join(10)
    assert second.pop("waited") is True and calls == [1]
    second.pop("thread")
    assert first["out"].endswith(".azw3") and second == {**first, "cached": True}
    assert not list((cfg.state / "converted").glob("*.mobi"))


def test_a_transient_os_error_while_publishing_kf8_is_raised_and_does_not_pin_mobi6(cfg, conn, monkeypatch):
    monkeypatch.setenv("KOKINDLE_KF8", "1")
    info = convert.book_info(conn, DUNE)
    real = os.replace

    def flaky(a, b):
        if str(b).endswith(".azw3"):
            raise OSError("I/O error")
        real(a, b)
    monkeypatch.setattr(convert.os, "replace", flaky)
    with pytest.raises(OSError, match="I/O error"):
        convert.convert_book(cfg, info)
    d = cfg.state / "converted"
    assert not list(d.glob("*.tmp")) and not list(d.glob("*.mobi")) and not list(d.glob("*.kf8.version"))
    monkeypatch.setattr(convert.os, "replace", real)
    r = convert.convert_book(cfg, info)
    assert r["out"].endswith(".azw3") and r["cached"] is False and _stamp(r) == "8-kf8"


@pytest.mark.parametrize("failure", [KeyboardInterrupt, ValueError])
def test_a_failed_rebuild_of_a_kf8_read_book_serves_the_stale_azw3(cfg, conn, monkeypatch, capsys, failure):
    """Its .sdr holds KF8 state: a MOBI6 copy would open with the wrong position."""
    monkeypatch.setenv("KOKINDLE_KF8", "1")
    info = convert.book_info(conn, DUNE)
    built = convert.convert_book(cfg, info)
    old = Path(built["out"]).read_bytes()
    sdr = Path(built["out"]).with_suffix(".sdr")
    sdr.mkdir()
    (sdr / f"{info['content_id']}abc.azw3f").write_bytes(b"kf8 state")
    import time
    now = time.time()
    os.utime(built["out"], (now - 100, now - 100))
    os.utime(cfg.documents / DUNE, (now - 50, now - 50))  # newer than the copy, older than a new marker

    def broken(f, book):
        f.write(b"partial")
        raise failure("rebuild")
    monkeypatch.setattr(kf8, "write_kf8", broken)
    if failure is KeyboardInterrupt:
        with pytest.raises(KeyboardInterrupt):
            convert.convert_book(cfg, info)
    for _ in range(2):  # the failed attempt, then the marker
        r = convert.convert_book(cfg, info)
        assert r == {**built, "cached": True} and Path(r["out"]).read_bytes() == old
    assert not list((cfg.state / "converted").glob("*.mobi"))
    assert "using the previous KF8 copy" in capsys.readouterr().err or failure is KeyboardInterrupt


@pytest.mark.parametrize("kf8_on", ["1", "0"])
@pytest.mark.parametrize("member,kw", [("OEBPS/c1.xhtml", {"encrypted": True}), ("OEBPS/c1.xhtml", {"method": 9}),
                                       ("OEBPS/s.css", {"encrypted": True})])
def test_an_unreadable_member_is_one_indexer_error_without_kf8_noise(cfg, monkeypatch, capsys, kf8_on, member, kw):
    from epub_fixtures import unreadable_member
    monkeypatch.setenv("KOKINDLE_KF8", kf8_on)
    p = write_epub(cfg.documents / "U.epub", {"c1.xhtml": xhtml("<p>x</p>", '<link rel="stylesheet" href="s.css"/>')},
                   files={"s.css": "p { color: red }"})
    unreadable_member(p, member, **kw)
    c = db.open_db(cfg)
    scan(cfg, c)
    with pytest.raises(IndexerError, match=f"^not a readable book file: {re.escape(member)}"):
        convert.convert_book(cfg, convert.book_info(c, "U.epub"))
    assert capsys.readouterr().err == ""


def test_a_kf8_indexer_error_that_mobi6_survives_still_logs_the_kf8_failure(cfg, conn, monkeypatch, capsys):
    monkeypatch.setenv("KOKINDLE_KF8", "1")

    def kf8_only(book):
        raise IndexerError("kf8 only")
    monkeypatch.setattr(convert.kf8_html, "build", kf8_only)
    r = convert.convert_book(cfg, convert.book_info(conn, DUNE))
    assert r["out"].endswith(".mobi")
    err = capsys.readouterr().err
    assert "KF8 conversion failed, using MOBI6: IndexerError: kf8 only" in err and err.count("\n") == 1


def test_a_build_failure_before_any_bytes_falls_back_and_leaves_no_temp(cfg, conn, monkeypatch):
    monkeypatch.setenv("KOKINDLE_KF8", "1")

    def early(book):
        raise ValueError("early")
    monkeypatch.setattr(convert.kf8_html, "build", early)
    info = convert.book_info(conn, DUNE)
    r = convert.convert_book(cfg, info)
    d = cfg.state / "converted"
    assert r["out"].endswith(".mobi") and not list(d.glob("*.tmp")) and not list(d.glob("*.azw3"))
    assert (d / f"{info['content_id']}.kf8.version").read_text() == "fail-8-kf8"


def test_a_new_kf8_stamp_retries_kf8_after_a_failure(cfg, conn, monkeypatch):
    monkeypatch.setenv("KOKINDLE_KF8", "1")
    real = kf8.write_kf8
    _failing_kf8(monkeypatch)
    info = convert.book_info(conn, DUNE)
    assert convert.convert_book(cfg, info)["out"].endswith(".mobi")
    monkeypatch.setattr(kf8, "write_kf8", real)
    monkeypatch.setattr(convert, "KF8_STAMP", "9-kf8")
    r = convert.convert_book(cfg, info)
    assert r["out"].endswith(".azw3") and r["cached"] is False and _stamp(r) == "9-kf8"


def test_a_mobi6_read_after_a_failed_kf8_rebuild_stays_mobi6(cfg, conn, monkeypatch):
    """The .sdr holds MOBI6 state (.mbs): the stale, never-read KF8 copy must not take over."""
    import time
    monkeypatch.setenv("KOKINDLE_KF8", "1")
    info = convert.book_info(conn, DUNE)
    built = convert.convert_book(cfg, info)
    now = time.time()
    os.utime(built["out"], (now - 100, now - 100))
    os.utime(cfg.documents / DUNE, (now - 50, now - 50))
    _failing_kf8(monkeypatch)
    first = convert.convert_book(cfg, info)
    assert first["out"].endswith(".mobi")
    sdr = Path(first["out"]).with_suffix(".sdr")
    sdr.mkdir()
    (sdr / f"{info['content_id']}abc.mbs").write_bytes(b"mobi6 state")
    assert convert.convert_book(cfg, info) == {**first, "cached": True}


@pytest.mark.parametrize("kw", [{"encrypted": True}, {"method": 9}])
def test_an_unreadable_cbz_page_is_an_indexer_error(cfg, kw):
    import zipfile
    from epub_fixtures import unreadable_member
    p = cfg.documents / "C.cbz"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("p1.jpg", b"\xff\xd8x")
        z.writestr("p2.jpg", b"\xff\xd8y")
    unreadable_member(p, "p2.jpg", **kw)
    c = db.open_db(cfg)
    scan(cfg, c)
    with pytest.raises(IndexerError, match="^not a readable book file: p2.jpg "):
        convert.convert_book(cfg, convert.book_info(c, "C.cbz"))


def test_kf8_state_with_only_a_mobi6_copy_rebuilds_kf8(cfg, conn, monkeypatch):
    """The .sdr holds a KF8 position: the MOBI6 copy would open at the start and then pin the book to MOBI6."""
    info, first = _mobi6_then_kf8_default(cfg, conn, monkeypatch, sdr=True)
    (Path(first["out"]).with_suffix(".sdr") / f"{info['content_id']}x.azw3f").write_bytes(b"kf8 state")
    r = convert.convert_book(cfg, info)
    assert r["out"] == str(Path(first["out"]).with_suffix(".azw3")) and r["cached"] is False
    assert _stamp(r) == "8-kf8"


def test_gc_keeps_what_convert_serves_for_kf8_state_with_a_mobi6_copy(cfg, conn, monkeypatch):
    from kokindle_index import cache
    info, first = _mobi6_then_kf8_default(cfg, conn, monkeypatch, sdr=True)
    (Path(first["out"]).with_suffix(".sdr") / f"{info['content_id']}x.azw3f").write_bytes(b"kf8 state")
    cache.gc(cfg, cache.read_index(conn))
    assert Path(first["out"]).is_file()
    r = convert.convert_book(cfg, info)
    cache.gc(cfg, cache.read_index(conn))
    assert Path(r["out"]).is_file() and r["out"].endswith(".azw3") and not Path(first["out"]).exists()


def _uid(path) -> int:
    import struct
    data = Path(path).read_bytes()
    rec0 = struct.unpack(">I", data[78:82])[0]
    return struct.unpack(">I", data[rec0 + 32:rec0 + 36])[0]


@pytest.mark.parametrize("kf8_on", ["0", "1"])
def test_a_rebuild_writes_the_same_unique_id_derived_from_the_content_id(cfg, conn, monkeypatch, kf8_on):
    from kokindle_index import mobi
    monkeypatch.setenv("KOKINDLE_KF8", kf8_on)
    info = convert.book_info(conn, DUNE)
    first = convert.convert_book(cfg, info)
    uid = _uid(first["out"])
    assert uid == mobi.uid_for(info["content_id"])
    Path(first["out"]).unlink()
    again = convert.convert_book(cfg, info)
    assert again["cached"] is False and _uid(again["out"]) == uid
    other = convert.convert_book(cfg, {**info, "content_id": "other-1"})
    assert _uid(other["out"]) != uid


def _age_copy(cfg, out):
    """Makes the copy older than its source, so the next open rebuilds it."""
    import time
    now = time.time()
    os.utime(out, (now - 100, now - 100))
    os.utime(cfg.documents / DUNE, (now - 50, now - 50))


@pytest.mark.parametrize("state", [True, False])
def test_an_os_error_during_a_rebuild_serves_the_old_kf8_copy_and_the_next_open_retries(cfg, conn, monkeypatch, capsys, state):
    monkeypatch.setenv("KOKINDLE_KF8", "1")
    info = convert.book_info(conn, DUNE)
    built = convert.convert_book(cfg, info)
    old = Path(built["out"]).read_bytes()
    if state:
        sdr = Path(built["out"]).with_suffix(".sdr")
        sdr.mkdir()
        (sdr / f"{info['content_id']}abc.azw3f").write_bytes(b"kf8 state")
    _age_copy(cfg, built["out"])

    def full(f, book):
        f.write(b"partial")
        raise OSError(28, "No space left on device")
    with monkeypatch.context() as m:
        m.setattr(kf8, "write_kf8", full)
        r = convert.convert_book(cfg, info)
    assert r == {**built, "cached": True} and Path(r["out"]).read_bytes() == old
    assert Path(built["out"]).with_suffix(".posmap").is_file()
    d = cfg.state / "converted"
    assert not list(d.glob("*.tmp")) and not list(d.glob("*.mobi"))
    assert "No space left on device" in capsys.readouterr().err
    assert convert.convert_book(cfg, info)["cached"] is False


def test_an_old_kf8_copy_is_not_left_with_the_map_of_a_build_that_was_not_published(cfg, conn, monkeypatch):
    monkeypatch.setenv("KOKINDLE_KF8", "1")
    info = convert.book_info(conn, DUNE)
    built = convert.convert_book(cfg, info)
    _age_copy(cfg, built["out"])
    os.utime(Path(built["out"]).with_suffix(".posmap"), (1, 1))
    real = os.replace

    def flaky(a, b):
        if str(b).endswith(".azw3"):
            raise OSError("I/O error")
        real(a, b)
    monkeypatch.setattr(convert.os, "replace", flaky)
    assert convert.convert_book(cfg, info)["cached"] is True
    assert not Path(built["out"]).with_suffix(".posmap").exists()


def test_an_os_error_during_a_rebuild_serves_the_old_mobi6_copy_and_the_next_open_retries(cfg, conn, monkeypatch, capsys):
    monkeypatch.setenv("KOKINDLE_KF8", "0")
    info = convert.book_info(conn, DUNE)
    built = convert.convert_book(cfg, info)
    old = Path(built["out"]).read_bytes()
    _age_copy(cfg, built["out"])

    def full(*a, **k):
        raise OSError(28, "No space left on device")
    with monkeypatch.context() as m:
        m.setattr(convert.mobi, "write_mobi", full)
        r = convert.convert_book(cfg, info)
    assert r == {**built, "cached": True} and Path(r["out"]).read_bytes() == old
    assert "No space left on device" in capsys.readouterr().err
    assert convert.convert_book(cfg, info)["cached"] is False
