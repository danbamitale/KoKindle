import fcntl
import json
import os
import time

import pytest

from kokindle_index import cache, convert, db
from kokindle_index.__main__ import main
from kokindle_index.config import IndexerError

MB = 1024 * 1024
NOW = 1_800_000_000
DAY = 86400
OLD = 1_500_000_000


@pytest.fixture
def conn(cfg):
    c = db.open_db(cfg)
    yield c
    c.close()


@pytest.fixture
def out(cfg):
    d = cfg.state / "converted"
    d.mkdir()
    return d


def index(conn, cid, last_opened=None, path=None):
    path = path or f"{cid}.epub"
    conn.execute("insert into books(path, content_id, dir, filename, ext, last_opened) values (?, ?, '', ?, 'epub', ?)",
                 (path, cid, path, last_opened))
    conn.commit()


def kf8_book(out, cid, size=MB, mobi=False, state=None):
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{cid}.azw3").write_bytes(b"k" * size)
    (out / f"{cid}.kf8.version").write_text(convert.KF8_STAMP)
    if mobi:
        (out / f"{cid}.mobi").write_bytes(b"m" * size)
        (out / f"{cid}.version").write_text(str(convert.VERSION))
    for p in out.glob(f"{cid}.*"):
        os.utime(p, (OLD, OLD))
    sdr = out / f"{cid}.sdr"
    sdr.mkdir()
    for i, suffix in enumerate(state or ()):
        p = sdr / f"{cid}{suffix}"
        p.write_bytes(b"s")
        os.utime(p, (1000 + i, 1000 + i))
    return sdr


def run_gc(cfg, conn, **kw):
    kw.setdefault("now", NOW)
    return cache.gc(cfg, cache.read_index(conn), **kw)


def names(out):
    return sorted(p.name for p in out.iterdir())


def test_orphans_lose_every_converted_file_including_sdr_lock_and_tmp(cfg, conn, out):
    index(conn, "keep")
    kf8_book(out, "keep", size=10)
    kf8_book(out, "gone", size=10, mobi=True, state=[".azw3f"])
    (out / "gone.lock").touch()
    (out / "gone.azw3.123.tmp").write_bytes(b"t")
    r = run_gc(cfg, conn)
    assert names(out) == ["keep.azw3", "keep.kf8.version", "keep.lock", "keep.sdr"]
    assert r["orphans_removed"] == 1 and r["bytes_freed"] == 10 + 10 + 1 + 1 + len(convert.KF8_STAMP) + 1


def test_the_position_map_goes_with_its_book(cfg, conn, out):
    index(conn, "keep")
    kf8_book(out, "keep", size=10)
    (out / "keep.posmap").write_text("m")
    kf8_book(out, "gone", size=10)
    (out / "gone.posmap").write_text("m")
    (out / "gone.posmap.123.tmp").write_text("m")
    run_gc(cfg, conn)
    assert names(out) == ["keep.azw3", "keep.kf8.version", "keep.lock", "keep.posmap", "keep.sdr"]


def test_unknown_files_are_left_alone(cfg, conn, out):
    index(conn, "keep")
    (out / "notes.txt").write_text("x")
    run_gc(cfg, conn)
    assert "notes.txt" in names(out)


def test_an_empty_index_never_removes_orphans(cfg, conn, out):
    kf8_book(out, "gone", size=10)
    r = run_gc(cfg, conn)
    assert "gone.azw3" in names(out) and r["orphans_removed"] == 0 and r["orphans_skipped"] is True


def test_orphans_are_kept_when_the_caller_says_the_index_is_not_fresh(cfg, conn, out):
    index(conn, "keep")
    kf8_book(out, "gone", size=10)
    r = run_gc(cfg, conn, orphans=False)
    assert "gone.azw3" in names(out) and r["orphans_skipped"] is True


def test_a_busy_orphan_is_skipped(cfg, conn, out):
    index(conn, "keep")
    kf8_book(out, "gone", size=10)
    with open(out / "gone.lock", "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        r = run_gc(cfg, conn)
    assert {"gone.azw3", "gone.lock", "gone.sdr"} <= set(names(out)) and r["orphans_removed"] == 0


def test_leftover_mobi6_goes_when_kf8_is_current_and_the_state_is_not_mobi6(cfg, conn, out):
    for cid in ("none", "kf8", "both_kf8_newer"):
        index(conn, cid)
    kf8_book(out, "none", size=10, mobi=True)
    kf8_book(out, "kf8", size=10, mobi=True, state=[".azw3f"])
    kf8_book(out, "both_kf8_newer", size=10, mobi=True, state=[".mbs", ".azw3f"])
    r = run_gc(cfg, conn)
    assert not any(n.endswith((".mobi", ".version")) and not n.endswith(".kf8.version") for n in names(out))
    assert r["bytes_freed"] == 3 * (10 + len(str(convert.VERSION)))


def test_mobi6_is_kept_when_its_state_is_newest_or_kf8_is_not_current(cfg, conn, out):
    for cid in ("mbs", "mbs_newer", "failed", "no_azw3"):
        index(conn, cid)
    kf8_book(out, "mbs", size=10, mobi=True, state=[".mbs"])
    kf8_book(out, "mbs_newer", size=10, mobi=True, state=[".azw3f", ".mbs"])
    kf8_book(out, "failed", size=10, mobi=True)
    (out / "failed.kf8.version").write_text(f"fail-{convert.KF8_STAMP}")
    kf8_book(out, "no_azw3", size=10, mobi=True)
    (out / "no_azw3.azw3").unlink()
    run_gc(cfg, conn)
    assert all((out / f"{cid}.mobi").is_file() for cid in ("mbs", "mbs_newer", "failed", "no_azw3"))


def test_mobi6_is_kept_when_kf8_is_off(cfg, conn, out, monkeypatch):
    monkeypatch.setenv("KOKINDLE_KF8", "0")
    index(conn, "a")
    kf8_book(out, "a", size=10, mobi=True)
    run_gc(cfg, conn)
    assert (out / "a.mobi").is_file()


def test_eviction_is_least_recently_opened_first_with_never_opened_oldest(cfg, conn, out, monkeypatch):
    monkeypatch.setenv("KOKINDLE_CACHE_MAX_MB", "2")
    index(conn, "old", NOW - 10 * DAY)
    index(conn, "never")
    index(conn, "older", NOW - 20 * DAY)
    index(conn, "new", NOW - 2 * DAY)
    for cid in ("old", "never", "older", "new"):
        kf8_book(out, cid, size=700_000)
    r = run_gc(cfg, conn)
    assert r["evicted_ids"] == ["never", "older"] and r["evicted"] == 2
    assert (out / "old.azw3").is_file() and (out / "new.azw3").is_file()
    assert r["size"] <= 2 * MB and r["over_cap"] is False


def test_the_newest_open_of_a_duplicated_book_counts(cfg, conn, out, monkeypatch):
    monkeypatch.setenv("KOKINDLE_CACHE_MAX_MB", "1")
    index(conn, "dup", None, path="a/dup.epub")
    index(conn, "dup", NOW - 5 * DAY, path="b/dup.epub")
    index(conn, "other", NOW - 9 * DAY)
    kf8_book(out, "dup", size=600_000)
    kf8_book(out, "other", size=600_000)
    assert run_gc(cfg, conn)["evicted_ids"] == ["other"]


def test_eviction_keeps_the_sdr_lock_and_a_kf8_fail_marker(cfg, conn, out, monkeypatch):
    monkeypatch.setenv("KOKINDLE_CACHE_MAX_MB", "0")
    index(conn, "a", NOW - 9 * DAY)
    index(conn, "b", NOW - 9 * DAY)
    kf8_book(out, "a", mobi=True, state=[".mbs"])
    (out / "a.lock").touch()
    (out / "a.mobi.55.tmp").write_bytes(b"t")
    kf8_book(out, "b", mobi=True, state=[".mbs"])
    (out / "b.kf8.version").write_text(f"fail-{convert.KF8_STAMP}")
    run_gc(cfg, conn)
    assert names(out) == ["a.lock", "a.sdr", "b.kf8.version", "b.lock", "b.sdr"]
    assert (out / "a.sdr" / "a.mbs").is_file()


def test_a_kf8_read_book_pinned_by_a_fail_marker_is_never_evicted(cfg, conn, out, monkeypatch):
    """convert would not rebuild its KF8 copy (the marker suppresses it), so its .azw3f position needs this one."""
    monkeypatch.setenv("KOKINDLE_CACHE_MAX_MB", "0")
    index(conn, "kf8", NOW - 9 * DAY)
    index(conn, "mbs", NOW - 9 * DAY)
    for cid, state in (("kf8", ".azw3f"), ("mbs", ".mbs")):
        kf8_book(out, cid, mobi=True, state=[state])
        (out / f"{cid}.kf8.version").write_text(f"fail-{convert.KF8_STAMP}")
    r = run_gc(cfg, conn)
    assert r["evicted_ids"] == ["mbs"] and r["kept_unrebuildable"] == 1
    assert (out / "kf8.azw3").is_file() and (out / "kf8.mobi").is_file()


def test_a_book_whose_sdr_cannot_be_read_is_kept(cfg, conn, out, monkeypatch):
    if os.geteuid() == 0:
        pytest.skip("root reads any directory")
    monkeypatch.setenv("KOKINDLE_CACHE_MAX_MB", "0")
    index(conn, "a", NOW - 9 * DAY)
    sdr = kf8_book(out, "a", mobi=True, state=[".azw3f"])
    sdr.chmod(0)
    try:
        r = run_gc(cfg, conn)
    finally:
        sdr.chmod(0o755)
    assert r["evicted_ids"] == [] and r["kept_unrebuildable"] == 1
    assert (out / "a.mobi").is_file() and (out / "a.azw3").is_file()


def test_a_copy_written_in_the_last_day_is_not_evicted(cfg, conn, out, monkeypatch):
    """A book opened from the stock Library has no last_opened until the next scan; its fresh copy shows the open."""
    monkeypatch.setenv("KOKINDLE_CACHE_MAX_MB", "0")
    index(conn, "fresh", NOW - 9 * DAY)
    index(conn, "fresh_mobi")
    index(conn, "stale", NOW - 9 * DAY)
    for cid in ("fresh", "fresh_mobi", "stale"):
        kf8_book(out, cid, mobi=True, state=[".mbs"])
    os.utime(out / "fresh.azw3", (NOW - 60, NOW - 60))
    os.utime(out / "fresh_mobi.mobi", (NOW - 60, NOW - 60))
    assert run_gc(cfg, conn)["evicted_ids"] == ["stale"]


def test_an_os_error_on_one_book_does_not_stop_the_run(cfg, conn, out, monkeypatch):
    monkeypatch.setenv("KOKINDLE_CACHE_MAX_MB", "0")
    index(conn, "bad", NOW - 9 * DAY)
    index(conn, "good", NOW - 8 * DAY)
    kf8_book(out, "bad", size=10)
    kf8_book(out, "good", size=10)
    real = cache._remove

    def flaky(p):
        if p.name.startswith("bad"):
            raise PermissionError(13, "denied", str(p))
        return real(p)
    monkeypatch.setattr(cache, "_remove", flaky)
    r = run_gc(cfg, conn)
    assert r["errors"] == 1 and r["evicted_ids"] == ["good"] and r["bytes_freed"] == 10 + len(convert.KF8_STAMP)
    assert (out / "bad.azw3").is_file()


def test_the_current_book_and_books_opened_in_the_last_day_are_never_evicted(cfg, conn, out, monkeypatch):
    monkeypatch.setenv("KOKINDLE_CACHE_MAX_MB", "0")
    index(conn, "current")
    index(conn, "recent", NOW - DAY + 60)
    index(conn, "stale", NOW - DAY - 60)
    for cid in ("current", "recent", "stale"):
        kf8_book(out, cid)
    r = run_gc(cfg, conn, protect="current")
    assert r["evicted_ids"] == ["stale"]
    assert r["over_cap"] is True and r["size"] > 0


def test_a_busy_book_is_not_evicted(cfg, conn, out, monkeypatch):
    monkeypatch.setenv("KOKINDLE_CACHE_MAX_MB", "1")
    index(conn, "busy", NOW - 9 * DAY)
    index(conn, "next", NOW - 8 * DAY)
    kf8_book(out, "busy")
    kf8_book(out, "next")
    with open(out / "busy.lock", "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        r = run_gc(cfg, conn)
    assert r["evicted_ids"] == ["next"] and (out / "busy.azw3").is_file()


def test_size_counts_every_regular_file_including_sdr_contents(cfg, conn, out):
    index(conn, "a")
    sdr = kf8_book(out, "a", size=100)
    (sdr / "big.azw3f").write_bytes(b"x" * 50)
    (out / "a.lock").touch()
    assert run_gc(cfg, conn)["size"] == 100 + len(convert.KF8_STAMP) + 50


def test_tmp_files_go_only_when_their_book_lock_is_free(cfg, conn, out):
    index(conn, "free")
    index(conn, "busy")
    (out / "free.azw3.1.tmp").write_bytes(b"t")
    (out / "free.mobi.2.tmp").write_bytes(b"t")
    (out / "busy.azw3.3.tmp").write_bytes(b"t")
    with open(out / "busy.lock", "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        r = run_gc(cfg, conn)
    assert names(out) == ["busy.azw3.3.tmp", "busy.lock", "free.lock"] and r["bytes_freed"] == 2


def test_cap_defaults_to_2_gib_and_rejects_garbage(monkeypatch):
    monkeypatch.delenv("KOKINDLE_CACHE_MAX_MB", raising=False)
    assert cache.cap_bytes() == 2 * 1024 * MB
    monkeypatch.setenv("KOKINDLE_CACHE_MAX_MB", "300")
    assert cache.cap_bytes() == 300 * MB
    for bad in ("lots", "-1", "1.5"):
        monkeypatch.setenv("KOKINDLE_CACHE_MAX_MB", bad)
        with pytest.raises(IndexerError, match="KOKINDLE_CACHE_MAX_MB"):
            cache.cap_bytes()


def test_no_converted_dir_is_an_empty_cache(cfg, conn):
    index(conn, "a")
    r = run_gc(cfg, conn)
    assert (r["size"], r["bytes_freed"], r["evicted"]) == (0, 0, 0) and not (cfg.state / "converted").exists()


# CLI wiring

def cli(capsys, *argv):
    code = main(list(argv))
    captured = capsys.readouterr()
    lines = captured.out.splitlines()
    assert len(lines) == 1, captured.out
    return code, json.loads(lines[0]), captured.err


def test_cli_gc_reports_json(cfg, capsys):
    (cfg.documents / "a.pdf").write_bytes(b"a")
    cli(capsys, "scan")
    out = cfg.state / "converted"
    kf8_book(out, "gone", size=10)
    code, res, _ = cli(capsys, "gc")
    assert code == 0 and res["ok"] is True and res["orphans_removed"] == 1
    assert {"bytes_freed", "evicted", "evicted_ids", "orphans_removed", "size", "cap", "over_cap"} <= res.keys()


def test_cli_gc_on_an_empty_index_keeps_orphans(cfg, capsys):
    kf8_book(cfg.state / "converted", "gone", size=10)
    code, res, _ = cli(capsys, "gc")
    assert code == 0 and res["orphans_skipped"] is True and (cfg.state / "converted" / "gone.azw3").is_file()


def test_scan_runs_gc(cfg, capsys):
    (cfg.documents / "a.pdf").write_bytes(b"a")
    kf8_book(cfg.state / "converted", "gone", size=10)
    code, res, _ = cli(capsys, "scan")
    assert code == 0 and res["added"] == 1 and not (cfg.state / "converted" / "gone.azw3").exists()


def test_convert_runs_gc_protecting_its_book_and_keeping_orphans(cfg, capsys, monkeypatch):
    from epub_fixtures import write_epub, xhtml
    write_epub(cfg.documents / "a.epub", {"c.xhtml": xhtml("<p>x</p>")}, title="A")
    (cfg.documents / "b.epub").write_bytes(b"not read")
    cli(capsys, "scan")
    conn = db.open_db(cfg)
    rows = {r["path"]: r["content_id"] for r in conn.execute("select path, content_id from books")}
    conn.execute("update books set last_opened = ? where path = 'b.epub'", (int(time.time()) - 9 * DAY,))
    conn.commit()
    conn.close()
    out = cfg.state / "converted"
    kf8_book(out, rows["b.epub"])
    kf8_book(out, "gone", size=10)
    monkeypatch.setenv("KOKINDLE_CACHE_MAX_MB", "0")
    code, res, _ = cli(capsys, "convert", "a.epub")
    assert code == 0 and res["ok"] and os.path.isfile(res["out"])
    assert not (out / f"{rows['b.epub']}.azw3").exists() and (out / "gone.azw3").is_file()


def test_a_gc_failure_does_not_fail_scan_or_convert(cfg, capsys, monkeypatch):
    from epub_fixtures import write_epub, xhtml
    write_epub(cfg.documents / "a.epub", {"c.xhtml": xhtml("<p>x</p>")}, title="A")
    monkeypatch.setenv("KOKINDLE_CACHE_MAX_MB", "garbage")
    code, res, err = cli(capsys, "scan")
    assert code == 0 and res["ok"] and res["added"] == 1 and "KOKINDLE_CACHE_MAX_MB" in err

    def boom(*a, **k):
        raise RuntimeError("disk on fire")
    monkeypatch.setattr(cache, "gc", boom)
    code, res, err = cli(capsys, "convert", "a.epub")
    assert code == 0 and res["ok"] and "disk on fire" in err


def test_only_a_convert_that_built_a_copy_runs_gc(cfg, capsys, monkeypatch):
    from epub_fixtures import write_epub, xhtml
    write_epub(cfg.documents / "a.epub", {"c.xhtml": xhtml("<p>x</p>")}, title="A")
    cli(capsys, "scan")
    calls = []
    monkeypatch.setattr(cache, "gc", lambda *a, **k: calls.append(1))
    code, res, _ = cli(capsys, "convert", "a.epub")
    assert code == 0 and res["cached"] is False and calls == [1]
    code, res, _ = cli(capsys, "convert", "a.epub")
    assert code == 0 and res["cached"] is True and calls == [1]


def test_a_cached_open_refreshes_the_lock_not_the_copy(cfg, capsys):
    from epub_fixtures import write_epub, xhtml
    write_epub(cfg.documents / "a.epub", {"c.xhtml": xhtml("<p>x</p>")}, title="A")
    cli(capsys, "scan")
    _, res, _ = cli(capsys, "convert", "a.epub")
    copy = res["out"]
    lock = copy.rsplit(".", 1)[0] + ".lock"
    copy_mtime = os.stat(copy).st_mtime_ns
    os.utime(lock, (OLD, OLD))
    _, res, _ = cli(capsys, "convert", "a.epub")
    assert res["cached"] is True
    assert os.stat(copy).st_mtime_ns == copy_mtime and os.stat(lock).st_mtime > time.time() - 60


def test_a_book_whose_lock_was_touched_in_the_last_day_is_not_evicted(cfg, conn, out, monkeypatch):
    """A cached open touches only the lock; the UI's touch of last_opened comes after the reader opens."""
    monkeypatch.setenv("KOKINDLE_CACHE_MAX_MB", "0")
    index(conn, "opened", NOW - 9 * DAY)
    index(conn, "stale", NOW - 9 * DAY)
    for cid in ("opened", "stale"):
        kf8_book(out, cid)
        (out / f"{cid}.lock").touch()
        os.utime(out / f"{cid}.lock", (OLD, OLD))
    os.utime(out / "opened.lock", (NOW - 60, NOW - 60))
    assert run_gc(cfg, conn)["evicted_ids"] == ["stale"]


def test_a_lock_created_by_gc_does_not_make_the_book_fresh(cfg, conn, out, monkeypatch):
    monkeypatch.setenv("KOKINDLE_CACHE_MAX_MB", "0")
    index(conn, "a", int(time.time()) - 9 * DAY)
    kf8_book(out, "a")
    r = cache.gc(cfg, cache.read_index(conn))
    assert r["evicted_ids"] == ["a"] and (out / "a.lock").is_file()
