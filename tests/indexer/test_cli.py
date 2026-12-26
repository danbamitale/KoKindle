import fcntl
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from kokindle_index.__main__ import main

INDEXER = Path(__file__).resolve().parents[2] / "extension/kokindle/indexer"


def run(capsys, *argv):
    code = main(list(argv))
    out = capsys.readouterr().out
    lines = out.splitlines()
    assert len(lines) == 1, out
    return code, json.loads(lines[0])


def test_cli_scan_prints_single_json_line(cfg, capsys):
    (cfg.documents / "a.pdf").write_bytes(b"a")
    code, res = run(capsys, "scan")
    assert code == 0 and res["ok"] is True
    assert {"added", "updated", "moved", "removed", "total", "ms"} <= res.keys() and res["added"] == 1


def test_cli_error_shape_and_exit_code(cfg, capsys):
    code, res = run(capsys, "move", "missing.pdf", "")
    assert code == 1 and res["ok"] is False and res["error"] == "not found: missing.pdf"


def test_cli_usage_error_is_json(cfg, capsys):
    code, res = run(capsys, "no-such-command")
    assert code == 1 and res["ok"] is False and res["error"]


def test_cli_roundtrip_awkward_name(cfg, capsys):
    (cfg.documents / "plain.epub").write_bytes(b"p")
    run(capsys, "scan")
    stem = "Algebraist, The - Iain M. Banks & Co #2 'é'"
    code, res = run(capsys, "rename", "plain.epub", stem)
    assert code == 0 and res["path"] == stem + ".epub"
    assert (cfg.documents / (stem + ".epub")).is_file()


def test_cli_edits(cfg, capsys):
    (cfg.documents / "F").mkdir()
    (cfg.documents / "a.pdf").write_bytes(b"a")
    run(capsys, "scan")
    assert run(capsys, "set-series", "a.pdf", "Saga", "3")[1]["ok"]
    assert run(capsys, "set-authors", "a.pdf", '["X", "Y"]')[1]["ok"]
    assert run(capsys, "set-series", "a.pdf", "-")[1]["ok"]
    assert run(capsys, "set-series", "a.pdf", "=")[1]["ok"]
    assert run(capsys, "set-authors", "a.pdf", "-")[1]["ok"]
    assert run(capsys, "set-view", "F", "list")[1]["ok"]
    assert run(capsys, "touch", "a.pdf")[1]["ok"]
    assert run(capsys, "set-sort", "F", "added")[1]["ok"]
    assert run(capsys, "mkdir", "", "New")[1] == {"ok": True, "path": "New"}
    assert run(capsys, "move-folder", "New", "F")[1] == {"ok": True, "path": "F/New"}
    assert run(capsys, "rename-folder", "F/New", "Newer")[1] == {"ok": True, "path": "F/Newer"}
    assert run(capsys, "move", "a.pdf", "F")[1] == {"ok": True, "path": "F/a.pdf"}
    code, res = run(capsys, "set-authors", "F/a.pdf", "not json")
    assert code == 1 and res["error"].startswith("authors must be a JSON array")
    code, res = run(capsys, "set-series", "F/a.pdf", "S", "abc")
    assert code == 1 and res["error"] == "invalid series index: abc"


def test_cli_busy_lock(cfg, capsys, monkeypatch):
    monkeypatch.setenv("KOKINDLE_LOCK_TIMEOUT", "0.2")
    fd = os.open(cfg.state / ".lock", os.O_CREAT | os.O_RDWR)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        code, res = run(capsys, "scan")
    finally:
        os.close(fd)
    assert code == 1 and res == {"ok": False, "error": "busy, try again"}


def test_cli_module_invocation_utf8_under_c_locale(cfg):
    (cfg.documents / "Ève.pdf").write_bytes(b"e")
    env = {**os.environ, "PYTHONPATH": str(INDEXER), "LC_ALL": "C", "LANG": "C", "PYTHONUTF8": "0"}
    p = subprocess.run([sys.executable, "-m", "kokindle_index", "scan"], env=env, capture_output=True)
    assert p.returncode == 0, p.stderr
    p = subprocess.run([sys.executable, "-m", "kokindle_index", "rename", "Ève.pdf", "Été"], env=env, capture_output=True)
    assert json.loads(p.stdout.decode("utf-8")) == {"ok": True, "path": "Été.pdf"}


def test_cli_reports_sqlite_operational_error(cfg, capsys, monkeypatch):
    import sqlite3
    from kokindle_index import db
    monkeypatch.setattr(db, "open_db", lambda c: (_ for _ in ()).throw(sqlite3.OperationalError("disk I/O error")))
    code, res = run(capsys, "scan")
    assert code == 1 and res == {"ok": False, "error": "database error: disk I/O error"}


def test_cli_convert(cfg, capsys):
    from epub_fixtures import write_epub, xhtml
    write_epub(cfg.documents / "a b.epub", {"c.xhtml": xhtml("<p>x</p>")}, title="AB")
    run(capsys, "scan")
    code, res = run(capsys, "convert", "a b.epub")
    assert code == 0 and res["ok"] and res["out"].endswith(".azw3") and Path(res["out"]).is_file()


def test_cli_check_name_answers_without_the_lock(cfg, capsys, monkeypatch):
    from kokindle_index import db
    (cfg.documents / "a.pdf").write_bytes(b"a")
    monkeypatch.setenv("KOKINDLE_LOCK_TIMEOUT", "0")
    with db.lock(cfg):
        # A scan holds the lock; validation while typing must not wait for it.
        assert run(capsys, "check-name", "rename", "a.pdf", "b") == (0, {"ok": True})
        assert run(capsys, "check-name", "mkdir", "", "a:b") == (1, {"ok": False, "error": "Names can't contain :"})
    assert not cfg.db_path.exists()


def test_cli_set_series_dash_clears_and_equals_reverts(cfg, capsys):
    from kokindle_index import db

    (cfg.documents / "a.pdf").write_bytes(b"a")
    run(capsys, "scan")
    conn = db.open_db(cfg)
    run(capsys, "set-series", "a.pdf", "Saga", "3")
    assert tuple(conn.execute("select series, series_index from v_books").fetchone()) == ("Saga", 3.0)
    run(capsys, "set-series", "a.pdf", "-")
    assert conn.execute("select series from overrides").fetchone()[0] == ""
    assert tuple(conn.execute("select series, series_index from v_books").fetchone()) == (None, None)
    run(capsys, "set-series", "a.pdf", "=")
    assert conn.execute("select count(*) from overrides").fetchone()[0] == 0
