"""open-prep: one process per book open (conversion, KOSync pull and link lookup)."""
import json
import os
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from test_kosync import (OTHER, XP, Fake, awake, book, chike, doc, fake, login, make_mobi, mbook, moff, mremote,  # noqa: F401
                         run, state_row)
from test_reader_state import azw3

from kokindle_index import convert, db, kosync, posmap, power

NEW = 500  # a block offset that only the new .posmap knows


def remote(fake, did, *, pct=0.5, device_id="kpw", ts=1_800_000_000):
    fake.records[did] = {"document": did, "progress": XP[NEW], "percentage": pct, "device": "KOReader",
                         "device_id": device_id, "timestamp": ts}


def prep(capsys, path, *flags):
    return run(capsys, "open-prep", *flags, "--", path)


def fake_convert(book, monkeypatch, *, delay=0.0, seen=None, fake=None):
    """Replaces the conversion: it (re)writes the served file and map, like a first conversion would."""
    calls = []
    base = len(fake.requests) if fake is not None else 0

    def convert_book(cfg, info):
        calls.append(info["path"])
        if fake is not None and seen is not None:
            deadline = time.monotonic() + 3
            while len(fake.requests) <= base and time.monotonic() < deadline:
                time.sleep(0.01)
            seen.append(len(fake.requests))
        time.sleep(delay)
        (book.out / f"{book.cid}.azw3").write_bytes(azw3(1000))
        (book.out / f"{book.cid}.kf8.version").write_text("8-kf8")
        posmap.write(book.out / f"{book.cid}.posmap", [(0, 1, "p[1]"), (100, 1, "p[2]"), (500, 2, "section/p[3]"), (900, 3, "div")])
        book.set_lpr(600)
        return {"path": info["path"], "out": str(book.out / f"{book.cid}.azw3"), "cached": False}

    monkeypatch.setattr(convert, "convert_book", convert_book)
    return calls


@pytest.fixture
def unconverted(book):
    for name in (".azw3", ".posmap", ".kf8.version"):
        (book.out / f"{book.cid}{name}").unlink()
    return book


def test_a_first_conversion_is_mapped_through_the_new_posmap_and_the_fetch_starts_before_it(
        cfg, capsys, fake, unconverted, monkeypatch):
    login(cfg, capsys, fake)
    remote(fake, unconverted.did)
    seen = []
    n = len(fake.requests)
    fake_convert(unconverted, monkeypatch, seen=seen, fake=fake)
    code, res, _ = prep(capsys, unconverted.path, "--convert", "--sync")
    assert code == 0 and res["convert"]["cached"] is False and res["convert"]["out"].endswith(".azw3")
    assert seen == [n + 1], "the server was asked while the conversion was still running"
    assert res["pull"]["remote"]["offset"] == NEW and res["pull"]["remote"]["approx"] is False
    assert res["pull"]["local"]["offset"] is not None
    assert res["candidates"] is None
    assert len(fake.requests) == n + 1


def test_the_pull_is_exactly_what_kosync_pull_returns(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    remote(fake, book.did)
    _, plain, _ = run(capsys, "kosync-pull", "--", book.path)
    _, res, _ = prep(capsys, book.path, "--sync")
    assert res["pull"] == {k: v for k, v in plain.items() if k != "ok"}
    assert res["convert"] is None


def test_without_flags_nothing_runs_and_every_part_is_null(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    n = len(fake.requests)
    assert prep(capsys, book.path)[1] == {"ok": True, "convert": None, "pull": None, "candidates": None}
    assert len(fake.requests) == n


def test_convert_alone_is_what_convert_returns(cfg, capsys, book, monkeypatch):
    calls = fake_convert(book, monkeypatch)
    _, res, _ = prep(capsys, book.path, "--convert")
    assert calls == [book.path] and res["pull"] is None and res["convert"]["cached"] is False


def test_a_failed_conversion_fails_the_command(cfg, capsys, fake, book, monkeypatch):
    login(cfg, capsys, fake)
    from kokindle_index.config import IndexerError

    def boom(cfg, info):
        raise IndexerError("not a valid EPUB")

    monkeypatch.setattr(convert, "convert_book", boom)
    code, res, _ = prep(capsys, book.path, "--convert", "--sync")
    assert code == 1 and res == {"ok": False, "error": "not a valid EPUB"}


# ---- the network budget -----------------------------------------------------------------------------------------

def test_a_server_slower_than_the_budget_costs_the_budget_and_the_open_goes_on(
        cfg, capsys, fake, unconverted, monkeypatch):
    login(cfg, capsys, fake)
    fake.delay = 2.0
    monkeypatch.setattr(kosync, "NET_BUDGET_S", 0.3)
    fake_convert(unconverted, monkeypatch)
    t0 = time.monotonic()
    code, res, _ = prep(capsys, unconverted.path, "--convert", "--sync", "--lookup")
    assert time.monotonic() - t0 < 1.5
    assert code == 0 and res["pull"] is None and res["candidates"] is None
    assert res["convert"]["out"].endswith(".azw3") and "pull_error" not in res
    assert state_row(cfg) is None, "nothing is recorded for a pull that did not finish"


def test_conversion_time_is_not_charged_to_the_budget(cfg, capsys, fake, unconverted, monkeypatch):
    login(cfg, capsys, fake)
    remote(fake, unconverted.did)
    monkeypatch.setattr(kosync, "NET_BUDGET_S", 0.3)
    fake_convert(unconverted, monkeypatch, delay=0.6)
    _, res, _ = prep(capsys, unconverted.path, "--convert", "--sync")
    assert res["pull"]["remote"]["offset"] == NEW


def test_a_lookup_that_overruns_the_budget_keeps_the_pull(cfg, capsys, fake, chike, monkeypatch):
    login(cfg, capsys, fake)
    fake.docs = {"documents": [doc(OTHER, "Chike and the River")]}
    monkeypatch.setattr(kosync, "NET_BUDGET_S", 0.5)
    orig = kosync._request
    calls = []

    def slow(s, method, path, *a, **k):
        calls.append(path)
        if path == "/api/v1/documents":
            time.sleep(2)
        return orig(s, method, path, *a, **k)

    monkeypatch.setattr(kosync, "_request", slow)
    t0 = time.monotonic()
    _, res, _ = prep(capsys, chike.path, "--sync", "--lookup")
    assert time.monotonic() - t0 < 1.5
    assert res["pull"]["remote"] is None and res["candidates"] is None
    assert state_row(cfg) is not None, "the pull finished and is recorded"
    assert calls[0].startswith("/syncs/progress/")


# ---- asleep, off, errors ------------------------------------------------------------------------------------------

def test_asleep_makes_no_http_call_and_the_book_still_converts(cfg, capsys, fake, unconverted, monkeypatch):
    login(cfg, capsys, fake)
    n = len(fake.requests)
    monkeypatch.setattr(power, "state", lambda: "screenSaver")
    fake_convert(unconverted, monkeypatch)
    _, res, _ = prep(capsys, unconverted.path, "--convert", "--sync", "--lookup")
    assert res["pull"] == {"mode": "asleep"} and res["candidates"] is None and res["convert"]["cached"] is False
    assert len(fake.requests) == n and state_row(cfg) is None


def test_sync_off_is_enabled_false(cfg, capsys, fake, book):
    _, res, _ = prep(capsys, book.path, "--sync", "--lookup")
    assert res["pull"] == {"enabled": False} and res["candidates"] is None and not fake.requests
    login(cfg, capsys, fake)
    run(capsys, "kosync-enable", "off")
    n = len(fake.requests)
    assert prep(capsys, book.path, "--sync")[1]["pull"] == {"enabled": False} and len(fake.requests) == n


def test_a_rejected_login_or_an_unreachable_server_is_a_null_pull_with_the_reason(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    s = json.loads(cfg.kosync_path.read_text())
    cfg.kosync_path.write_text(json.dumps({**s, "key": "0" * 32}))
    code, res, _ = prep(capsys, book.path, "--sync")
    assert code == 0 and res["pull"] is None and res["pull_error"] == "Wrong username or password"
    cfg.kosync_path.write_text(json.dumps({**s, "url": "http://127.0.0.1:1"}))
    code, res, _ = prep(capsys, book.path, "--sync")
    assert code == 0 and res["pull"] is None and res["pull_error"] == "Could not reach the sync server"


def test_an_unknown_book_is_a_null_pull_not_a_failed_command(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    code, res, _ = prep(capsys, "Nope/Missing.epub", "--sync")
    assert code == 0 and res["pull"] is None and "not found" in res["pull_error"]


def test_manual_pulls_only_and_never_converts_or_looks_up(cfg, capsys, fake, book, monkeypatch):
    login(cfg, capsys, fake)
    remote(fake, book.did)
    n = len(fake.requests)
    calls = fake_convert(book, monkeypatch)
    _, res, _ = prep(capsys, book.path, "--convert", "--sync", "--lookup", "--manual")
    assert calls == [] and res["convert"] is None and res["candidates"] is None
    assert res["pull"]["remote"]["offset"] == NEW
    assert [r["path"].split("/")[1] for r in fake.requests[n:]] == ["syncs"]


# ---- the lookup ---------------------------------------------------------------------------------------------------

def match(fake):
    fake.docs = {"documents": [doc(OTHER, "Chike and the River")]}


def test_the_lookup_runs_when_the_server_has_nothing_and_the_book_is_undecided(cfg, capsys, fake, chike):
    login(cfg, capsys, fake)
    match(fake)
    _, res, _ = prep(capsys, chike.path, "--sync", "--lookup")
    assert res["pull"]["remote"] is None and res["pull"]["linked"] is None and res["pull"]["declined"] is False
    assert [c["document"] for c in res["candidates"]["candidates"]] == [OTHER]
    _, plain, _ = run(capsys, "kosync-candidates", "--", chike.path)
    assert res["candidates"] == {k: v for k, v in plain.items() if k != "ok"}


def test_no_lookup_without_the_flag_or_when_the_server_has_a_position(cfg, capsys, fake, chike):
    login(cfg, capsys, fake)
    match(fake)
    assert prep(capsys, chike.path, "--sync")[1]["candidates"] is None
    mremote(fake, chike)
    assert prep(capsys, chike.path, "--sync", "--lookup")[1]["candidates"] is None
    assert [r for r in fake.requests if r["path"] == "/api/v1/documents"] == []


def test_no_lookup_for_a_declined_or_linked_book(cfg, capsys, fake, chike):
    login(cfg, capsys, fake)
    match(fake)
    run(capsys, "kosync-link", "--", chike.path, "-")
    res = prep(capsys, chike.path, "--sync", "--lookup")[1]
    assert res["pull"]["declined"] is True and res["candidates"] is None
    run(capsys, "kosync-link", "--", chike.path, OTHER)
    res = prep(capsys, chike.path, "--sync", "--lookup")[1]
    assert res["pull"]["linked"] == OTHER and res["candidates"] is None
    assert not [r for r in fake.requests if r["path"] == "/api/v1/documents"]


def test_a_failing_lookup_keeps_the_pull(cfg, capsys, fake, chike):
    login(cfg, capsys, fake)  # no fake.docs: the server answers 404, which reads as unsupported
    res = prep(capsys, chike.path, "--sync", "--lookup")[1]
    assert res["pull"]["remote"] is None and res["candidates"]["unsupported"] is True


def test_a_mobi_syncs_without_converting(cfg, capsys, fake, mbook):
    login(cfg, capsys, fake)
    mremote(fake, mbook)
    code, res, _ = prep(capsys, mbook.path, "--sync")
    assert code == 0 and res["convert"] is None and res["pull"]["remote"]["offset"] is not None
    conn = db.open_db(cfg)
    try:
        assert conn.execute("select synced_kind from kosync_state").fetchone()[0] == "pull"
    finally:
        conn.close()


# ---- a pull that breaks for a reason other than the server -----------------------------------------------------------

@pytest.mark.parametrize("name", ["_resolve_pull", "_pull_target"])
def test_a_broken_sync_state_degrades_the_pull_and_the_conversion_still_runs(
        cfg, capsys, fake, unconverted, monkeypatch, name):
    login(cfg, capsys, fake)
    remote(fake, unconverted.did)
    calls = fake_convert(unconverted, monkeypatch)

    def boom(*a, **k):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(kosync, name, boom)
    code, res, _ = prep(capsys, unconverted.path, "--convert", "--sync")
    assert code == 0 and calls == [unconverted.path]
    assert res["convert"]["out"].endswith(".azw3")
    assert res["pull"] is None and res["pull_error"] == "Could not read sync state"


# ---- the budget holds in a real process --------------------------------------------------------------------------------

INDEXER = Path(__file__).resolve().parents[2] / "extension/kokindle/indexer"


def test_a_server_that_never_answers_costs_the_budget_in_a_real_process(cfg, capsys, fake, book):
    login(cfg, capsys, fake)
    settings = json.loads(cfg.kosync_path.read_text())
    mute = socket.socket()
    mute.bind(("127.0.0.1", 0))
    mute.listen(8)
    held = []
    stop = threading.Event()

    def accept():
        mute.settimeout(0.1)
        while not stop.is_set():
            try:
                held.append(mute.accept()[0])
            except OSError:
                pass

    threading.Thread(target=accept, daemon=True).start()
    url_key = next(k for k, v in settings.items() if isinstance(v, str) and v.startswith("http"))
    settings[url_key] = f"http://127.0.0.1:{mute.getsockname()[1]}"
    cfg.kosync_path.write_text(json.dumps(settings))
    budget = 1.0
    env = {**os.environ, "PYTHONPATH": str(INDEXER), "KOKINDLE_NET_BUDGET_S": str(budget)}
    t0 = time.monotonic()
    try:
        p = subprocess.run([sys.executable, "-m", "kokindle_index", "open-prep", "--sync", "--", book.path],
                           env=env, capture_output=True, text=True, timeout=30)
    finally:
        stop.set()
        mute.close()
    elapsed = time.monotonic() - t0
    assert p.returncode == 0, p.stderr
    lines = p.stdout.splitlines()
    assert len(lines) == 1, p.stdout
    res = json.loads(lines[0])
    assert res["ok"] is True and res["pull"] is None
    assert elapsed < budget + 3
