import dataclasses
import json
import time
from types import SimpleNamespace

import pytest
from test_kosync import Fake as KosyncFake, book, login  # noqa: F401  (fixture)
from test_readest import FakeReadest, awake, run, sign_in  # noqa: F401  (fixtures)

from kokindle_index import db, kosync, power, readest, readest_close
from kokindle_index.refresh import refresh

NOW = 1_800_000_000
SESSIONS = "/api/crosspoint/sessions"


@pytest.fixture
def kfake():
    f = KosyncFake()
    yield f
    f.server.shutdown()
    f.server.server_close()


@pytest.fixture
def rfake(monkeypatch):
    f = FakeReadest()
    monkeypatch.setenv("KOKINDLE_READEST_URL", f.url)
    yield f
    f.server.shutdown()
    f.server.server_close()


@pytest.fixture
def ctx(cfg, book, kfake, rfake, capsys, monkeypatch):  # noqa: F811
    login(cfg, capsys, kfake)
    sign_in(cfg, rfake)
    up = cfg.state / "uptime"
    c = dataclasses.replace(cfg, uptime_path=up)
    monkeypatch.setenv("KOKINDLE_UPTIME", str(up))
    monkeypatch.setattr(readest_close, "_now", lambda: NOW)

    def set_up(v):
        up.write_text(f"{v} 99999.0\n")

    set_up(700.0)
    return SimpleNamespace(cfg=c, up=set_up, book=book, k=kfake, r=rfake)


def close(ctx, opened_at=NOW - 600, opened_uptime=100.0, **kw):
    return readest_close.close(ctx.cfg, ctx.book.path, opened_at, opened_uptime, **kw)


def posts(ctx):
    return ctx.r.calls("POST", SESSIONS)


def pending(cfg):
    conn = db.open_db(cfg)
    try:
        return [tuple(r) for r in conn.execute("select path, start_time, duration, start_bp, end_bp from "
                                               "readest_sessions_pending order by id")]
    finally:
        conn.close()


def test_close_runs_push_highlights_and_session(ctx):
    res = close(ctx)
    assert res["push"]["pushed"] is True and res["highlights"]["ok"] is True
    assert res["session"] == {"ok": True, "pages": 1}
    (req,) = posts(ctx)
    assert req["body"] == {"document": ctx.book.did, "start_time": NOW - 600, "duration": 600,
                           "start_bp": 6000, "end_bp": 6000}
    assert req["headers"]["authorization"].startswith("Bearer ")


def test_close_steps_are_independent(ctx, monkeypatch):
    # the annotations root is missing, so highlights find nothing; the others still run
    assert not ctx.cfg.annotations_root.exists()
    res = close(ctx)
    assert res["push"]["pushed"] is True and res["session"]["ok"] is True

    def boom(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(readest, "send_highlights", boom)
    res = close(ctx, opened_at=NOW - 700)
    assert res["highlights"] == {"error": "boom"}
    assert res["session"]["ok"] is True and len(posts(ctx)) == 2
    monkeypatch.setattr(kosync, "push", boom)
    res = close(ctx)
    assert res["push"] == {"error": "boom"} and res["session"]["ok"] is True and len(posts(ctx)) == 3


def test_close_honours_switches(ctx, capsys, monkeypatch):
    calls = []
    monkeypatch.setattr(readest, "send_highlights", lambda cfg, path: calls.append(path) or {"ok": True})
    for name in ("highlights", "sessions"):
        run(capsys, "readest-option", name, "off")
    run(capsys, "kosync-auto", "off")
    res = close(ctx)
    assert res == {"push": None, "highlights": None, "session": None}
    assert calls == [] and posts(ctx) == [] and ctx.k.calls("PUT") == []
    run(capsys, "kosync-auto", "on")
    run(capsys, "readest-option", "highlights", "on")
    res = close(ctx)
    assert res["push"]["pushed"] is True and calls == [ctx.book.path] and res["session"] is None
    run(capsys, "kosync-enable", "off")
    assert close(ctx)["push"] is None


def test_close_no_push_still_sends_the_rest(ctx, capsys, monkeypatch):
    calls = []
    monkeypatch.setattr(readest, "send_highlights", lambda cfg, path: calls.append(path) or {"ok": True})
    res = close(ctx, push_progress=False)
    assert res["push"] is None and ctx.k.calls("PUT") == []
    assert calls == [ctx.book.path] and res["session"]["ok"] is True
    now = int(time.time())
    monkeypatch.setattr(readest_close, "_now", lambda: now)
    code, res, _ = run(capsys, "readest-close", ctx.book.path, f"--opened-at={now - 500}", "--opened-uptime=100", "--no-push")
    assert code == 0 and res["push"] is None and ctx.k.calls("PUT") == []


def test_close_not_signed_in_pushes_only(ctx, monkeypatch):
    ctx.cfg.readest_path.unlink()
    monkeypatch.setattr(readest, "send_highlights", lambda *a: pytest.fail("no highlights"))
    res = close(ctx)
    assert res["push"]["pushed"] is True and res["highlights"] is None and res["session"] is None
    assert posts(ctx) == []


def test_highlights_only_for_epub(ctx, monkeypatch):
    calls = []
    monkeypatch.setattr(readest, "send_highlights", lambda cfg, path: calls.append(path) or {"ok": True})
    readest_close.close(ctx.cfg, "Shelf/Book.mobi", NOW - 600, 100.0)
    assert calls == []


@pytest.mark.parametrize("wall,up_delta,expect", [(59, 59, None), (60, 60, 60), (100_000, 100_000, 43200),
                                                  (8 * 3600, 1200, 1200), (300, 900, 300)])
def test_session_duration(ctx, wall, up_delta, expect):
    ctx.up(100.0 + up_delta)
    res = close(ctx, opened_at=NOW - wall)
    if expect is None:
        assert posts(ctx) == [] and res["session"] == {"skipped": "short"}
    else:
        assert posts(ctx)[0]["body"]["duration"] == expect


def test_session_skipped_after_reboot_or_without_uptime(ctx):
    ctx.up(50.0)  # smaller than the uptime at open
    assert close(ctx)["session"] == {"skipped": "reboot"}
    assert close(ctx, opened_uptime=None)["session"] == {"skipped": "no-uptime"}
    ctx.cfg.uptime_path.unlink()
    assert close(ctx)["session"] == {"skipped": "no-uptime"}
    assert posts(ctx) == []


def test_session_skipped_without_a_position(ctx):
    for p in (ctx.book.out / f"{ctx.book.cid}.sdr").glob("*.azw3f"):
        p.unlink()
    assert close(ctx)["session"] == {"skipped": "no-position"}
    assert posts(ctx) == []


def test_session_start_bp_from_last_mark(ctx):
    close(ctx)
    ctx.book.set_lpr(800)
    close(ctx)
    bodies = [r["body"] for r in posts(ctx)]
    assert (bodies[0]["start_bp"], bodies[0]["end_bp"]) == (6000, 6000)
    assert (bodies[1]["start_bp"], bodies[1]["end_bp"]) == (6000, 8000)
    conn = db.open_db(ctx.cfg)
    assert tuple(conn.execute("select bp, at from reading_marks where path = ?", (ctx.book.path,)).fetchone()) == (8000, NOW)
    conn.close()


def test_short_session_still_moves_the_mark(ctx):
    ctx.up(130.0)
    assert close(ctx)["session"] == {"skipped": "short"}
    ctx.up(700.0)
    ctx.book.set_lpr(800)
    close(ctx)
    assert posts(ctx)[0]["body"]["start_bp"] == 6000


def point_at_dead_server(cfg):
    s = json.loads(cfg.readest_path.read_text())
    cfg.readest_path.write_text(json.dumps({**s, "base_url": "http://127.0.0.1:1"}))
    return s


def test_session_queued_offline_and_retried_by_refresh_once(ctx):
    good = point_at_dead_server(ctx.cfg)
    res = close(ctx)
    assert res["session"] == {"ok": True, "queued": True}
    assert pending(ctx.cfg) == [(ctx.book.path, NOW - 600, 600, 6000, 6000)]
    ctx.cfg.readest_path.write_text(json.dumps(good))

    def do_refresh():
        conn = db.open_db(ctx.cfg)
        try:
            return refresh(ctx.cfg, conn)
        finally:
            conn.close()

    r = do_refresh()
    assert r["readest_sessions"] == {"pending": 1, "sent": 1, "dropped": 0}
    assert len(posts(ctx)) == 1 and posts(ctx)[0]["body"]["document"] == ctx.book.did and pending(ctx.cfg) == []
    assert "readest_sessions" not in do_refresh() and len(posts(ctx)) == 1


def test_refresh_keeps_a_session_while_the_server_is_down_and_stops_at_the_first_failure(ctx):
    point_at_dead_server(ctx.cfg)
    close(ctx)
    close(ctx, opened_at=NOW - 900)
    conn = db.open_db(ctx.cfg)
    r = refresh(ctx.cfg, conn)
    conn.close()
    assert r["readest_sessions"] == {"pending": 2, "sent": 0, "dropped": 0} and len(pending(ctx.cfg)) == 2


def test_no_network_while_asleep_queues_the_session(ctx, monkeypatch):
    monkeypatch.setattr(power, "state", lambda: "screenSaver")
    res = close(ctx)
    assert res["session"] == {"ok": True, "queued": True} and ctx.r.requests == []
    assert len(pending(ctx.cfg)) == 1
    conn = db.open_db(ctx.cfg)
    assert refresh(ctx.cfg, conn)["mode"] == "asleep" and ctx.r.requests == []
    conn.close()


def test_pending_sessions_older_than_7_days_dropped(ctx):
    now = int(time.time())
    conn = db.open_db(ctx.cfg)
    conn.executemany("insert into readest_sessions_pending(path, start_time, duration, start_bp, end_bp, queued_at) "
                     "values (?,?,?,?,?,?)", [(ctx.book.path, 1, 100, 1, 2, now - 8 * 86400),
                                              (ctx.book.path, 2, 100, 1, 2, now - 6 * 86400)])
    conn.commit()
    r = refresh(ctx.cfg, conn)
    conn.close()
    assert r["readest_sessions"] == {"pending": 1, "sent": 1, "dropped": 1}
    assert [p["body"]["start_time"] for p in posts(ctx)] == [2] and pending(ctx.cfg) == []


def test_refresh_without_pending_sessions_never_loads_readest_code(ctx, monkeypatch):
    monkeypatch.setattr(readest, "retry_sessions", lambda *a: pytest.fail("called"))
    conn = db.open_db(ctx.cfg)
    refresh(ctx.cfg, conn)
    conn.close()


def test_rejected_session_is_not_queued_and_a_revoked_key_signs_out(ctx):
    ctx.r.sessions = (400, {"error": "bad"})
    res = close(ctx)
    assert res["session"]["ok"] is False and pending(ctx.cfg) == []
    ctx.r.sessions = (500, {})
    assert close(ctx)["session"] == {"ok": True, "queued": True}
    ctx.r.key = "other"
    res = close(ctx)
    assert res["session"]["signed_out"] is True and not ctx.cfg.readest_path.exists()


def test_cli_prints_one_json_line(ctx, capsys, monkeypatch):
    now = int(time.time())
    monkeypatch.setattr(readest_close, "_now", lambda: now)
    code, res, out = run(capsys, "readest-close", ctx.book.path, f"--opened-at={now - 500}",
                         "--opened-uptime=100", "--force", "--jumped-to=5")
    assert code == 0 and res["ok"] is True and out.count("\n") == 1
    assert set(res) == {"ok", "push", "highlights", "session"}
    assert res["session"]["ok"] is True and 500 <= posts(ctx)[0]["body"]["duration"] <= 510


# ---- fix round 1 ----------------------------------------------------------------------------------------------

def add_pending(cfg, path, n=1, queued_at=None, first=1):
    conn = db.open_db(cfg)
    conn.executemany("insert into readest_sessions_pending(path, start_time, duration, start_bp, end_bp, queued_at) "
                     "values (?,?,?,?,?,?)", [(path, first + i, 100, 1, 2, queued_at or int(time.time()))
                                              for i in range(n)])
    conn.commit()
    conn.close()


def test_revoked_key_during_the_refresh_retry_does_not_deadlock(ctx, monkeypatch):
    monkeypatch.setenv("KOKINDLE_LOCK_TIMEOUT", "0.3")
    cur = json.loads(ctx.cfg.kosync_path.read_text())
    ctx.cfg.kosync_custom_path.write_text(json.dumps(cur))
    ctx.cfg.kosync_path.write_text(json.dumps({**cur, "source": "readest"}))
    add_pending(ctx.cfg, ctx.book.path)
    ctx.r.key = "other"  # Readest answers 401
    with db.lock(ctx.cfg):
        conn = db.open_db(ctx.cfg)
        try:
            r = refresh(ctx.cfg, conn)
        finally:
            conn.close()
    assert r["readest_sessions"]["sent"] == 0
    assert kosync.current_source(ctx.cfg) == "custom" and not ctx.cfg.readest_path.exists()


def test_retry_pass_is_bounded_to_ten_rows(ctx):
    add_pending(ctx.cfg, ctx.book.path, 12)
    conn = db.open_db(ctx.cfg)
    r = refresh(ctx.cfg, conn)
    conn.close()
    assert r["readest_sessions"] == {"pending": 12, "sent": 10, "dropped": 0} and len(pending(ctx.cfg)) == 2
    conn = db.open_db(ctx.cfg)
    assert refresh(ctx.cfg, conn)["readest_sessions"]["sent"] == 2
    conn.close()
    assert pending(ctx.cfg) == []


def test_retry_pass_is_bounded_in_time(ctx, monkeypatch):
    monkeypatch.setattr(readest, "RETRY_BUDGET_S", -1)
    add_pending(ctx.cfg, ctx.book.path, 3)
    conn = db.open_db(ctx.cfg)
    r = refresh(ctx.cfg, conn)
    conn.close()
    assert r["readest_sessions"]["sent"] == 0 and len(pending(ctx.cfg)) == 3 and posts(ctx) == []


@pytest.mark.parametrize("status", [408, 425, 429])
def test_transient_client_errors_are_queued(ctx, status):
    ctx.r.sessions = (status, {})
    assert close(ctx)["session"] == {"ok": True, "queued": True} and len(pending(ctx.cfg)) == 1


@pytest.mark.parametrize("why", ["reboot", "no-uptime"])
def test_the_mark_moves_when_the_session_is_skipped_for_uptime(ctx, why):
    if why == "reboot":
        ctx.up(50.0)
        assert close(ctx)["session"] == {"skipped": "reboot"}
    else:
        assert close(ctx, opened_uptime=None)["session"] == {"skipped": "no-uptime"}
    ctx.up(700.0)
    ctx.book.set_lpr(800)
    close(ctx)
    assert posts(ctx)[0]["body"]["start_bp"] == 6000


def marks(cfg):
    conn = db.open_db(cfg)
    try:
        return [r[0] for r in conn.execute("select path from reading_marks order by path")]
    finally:
        conn.close()


def test_a_move_carries_the_mark_and_the_queued_session(ctx):
    from kokindle_index import fsops
    point_at_dead_server(ctx.cfg)
    close(ctx)
    (ctx.cfg.documents / "Other").mkdir()
    conn = db.open_db(ctx.cfg)
    fsops.move_book(ctx.cfg, conn, ctx.book.path, "Other")
    conn.close()
    assert marks(ctx.cfg) == ["Other/Red.epub"]
    assert [p[0] for p in pending(ctx.cfg)] == ["Other/Red.epub"]
    conn = db.open_db(ctx.cfg)
    fsops.rename_folder(ctx.cfg, conn, "Other", "Moved")
    conn.close()
    assert marks(ctx.cfg) == ["Moved/Red.epub"] and [p[0] for p in pending(ctx.cfg)] == ["Moved/Red.epub"]


def test_a_scan_detected_move_carries_them_and_a_removed_book_purges_them(ctx):
    from kokindle_index.scan import scan
    point_at_dead_server(ctx.cfg)
    close(ctx)
    (ctx.cfg.documents / "Other").mkdir()
    (ctx.cfg.documents / ctx.book.path).rename(ctx.cfg.documents / "Other" / "Red.epub")
    conn = db.open_db(ctx.cfg)
    scan(ctx.cfg, conn)
    assert marks(ctx.cfg) == ["Other/Red.epub"] and [p[0] for p in pending(ctx.cfg)] == ["Other/Red.epub"]
    (ctx.cfg.documents / "Other" / "Red.epub").unlink()
    scan(ctx.cfg, conn)
    conn.close()
    assert marks(ctx.cfg) == [] and pending(ctx.cfg) == []


def test_close_clocks_replace_now_and_the_uptime_file(ctx, capsys, monkeypatch):
    # the pause was at NOW-100 and uptime 400 then; the processing ran later (now NOW, uptime 700)
    res = close(ctx, opened_at=NOW - 600, opened_uptime=100.0, closed_at=NOW - 100, closed_uptime=400.0)
    assert res["session"]["ok"] is True
    body = posts(ctx)[-1]["body"]
    assert body["duration"] == 300  # min(500 wall, 300 awake)
    assert body["start_time"] == NOW - 600


def test_close_at_without_close_uptime_uses_the_indexer_clocks_for_both(ctx):
    # a pause wall time paired with the later /proc/uptime would mix two moments
    res = close(ctx, opened_at=NOW - 600, opened_uptime=100.0, closed_at=NOW - 100)
    assert res["session"]["ok"] is True
    assert posts(ctx)[-1]["body"]["duration"] == 600  # min(NOW - opened_at, 700 - 100), not min(500, 600)


def test_close_uptime_without_close_at_uses_the_indexer_clocks_for_both(ctx):
    res = close(ctx, opened_at=NOW - 600, opened_uptime=100.0, closed_uptime=400.0)
    assert res["session"]["ok"] is True
    assert posts(ctx)[-1]["body"]["duration"] == 600  # min(NOW - opened_at, 700 - 100), not min(600, 300)


def test_close_of_a_book_gone_from_the_index_skips_the_session(ctx):
    res = readest_close.close(ctx.cfg, "Gone/Away.epub", NOW - 600, 100.0, push_progress=False)
    assert res["session"] == {"skipped": "no-position"} and posts(ctx) == []


def test_close_without_clocks_uses_now_and_proc_uptime(ctx):
    close(ctx)
    assert posts(ctx)[-1]["body"]["duration"] == 600  # min(NOW - opened_at, 700 - 100)


def test_close_clocks_from_the_command_line(ctx, capsys, monkeypatch):
    now = int(time.time())
    monkeypatch.setattr(readest_close, "_now", lambda: now)
    code, res, _ = run(capsys, "readest-close", ctx.book.path, f"--opened-at={now - 900}", "--opened-uptime=100",
                       f"--closed-at={now - 300}", "--closed-uptime=400", "--no-push")
    assert code == 0 and res["session"]["ok"] is True
    assert posts(ctx)[-1]["body"]["duration"] == 300
