import json
import time

import pytest
from conftest import make_epub

from kokindle_index import backup, db, edits
from kokindle_index.__main__ import main
from kokindle_index.config import Config, IndexerError
from kokindle_index.scan import scan


@pytest.fixture
def conn(cfg):
    make_epub(cfg.documents / "A" / "x.epub", title="X", creators=["Orig Author"], calibre_series="Orig", series_index=1)
    (cfg.documents / "B").mkdir()
    (cfg.documents / "solo.pdf").write_bytes(b"solo")
    c = db.open_db(cfg)
    scan(cfg, c)
    return c


def one(conn, sql, *args):
    r = conn.execute(sql, args).fetchone()
    return None if r is None else tuple(r)


def at(monkeypatch, stamp):
    monkeypatch.setattr(edits, "_localtime", lambda: time.strptime(stamp, "%Y%m%d%H%M%S"))
    monkeypatch.setattr(backup, "_localtime", lambda: time.strptime(stamp, "%Y%m%d%H%M%S"))


def daily(cfg):
    return sorted(p.name for p in (cfg.state / "backup").glob("overrides-????????.json"))


def test_settings_path_from_env_and_default(cfg, tmp_path, monkeypatch):
    assert cfg.settings == tmp_path / "settings" / "kokindle.json"
    monkeypatch.delenv("KOKINDLE_SETTINGS")
    assert str(Config.from_env().settings) == "/mnt/us/.eink-sdk/var/lib/kppmods/data/kokindle.json"


def test_export_writes_one_dated_copy_per_day(cfg, conn, monkeypatch):
    at(monkeypatch, "20261124090000")
    edits.set_series(cfg, conn, "solo.pdf", "One", 1)
    first = (cfg.state / "backup" / "overrides-20261124.json").read_text()
    assert json.loads(first)[0]["series"] == "One"
    edits.set_series(cfg, conn, "solo.pdf", "Two", 1)
    assert daily(cfg) == ["overrides-20261124.json"]
    assert json.loads((cfg.state / "backup" / "overrides-20261124.json").read_text())[0]["series"] == "Two"
    at(monkeypatch, "20261125090000")
    edits.set_series(cfg, conn, "solo.pdf", "Three", 1)
    assert daily(cfg) == ["overrides-20261124.json", "overrides-20261125.json"]
    assert json.loads((cfg.state / "backup" / "overrides-20261124.json").read_text())[0]["series"] == "Two"


def test_export_keeps_newest_seven_daily_copies(cfg, conn, monkeypatch):
    for day in range(1, 11):
        at(monkeypatch, f"202611{day:02d}090000")
        edits.set_series(cfg, conn, "solo.pdf", f"S{day}", 1)
    assert daily(cfg) == [f"overrides-202611{d:02d}.json" for d in range(4, 11)]


def test_pruning_ignores_foreign_files(cfg, conn, monkeypatch):
    (cfg.state / "backup").mkdir()
    for n in ("kokindle-backup-20260101-000000.json", "overrides-notes.json", "overrides-20260101.json.tmp"):
        (cfg.state / "backup" / n).write_text("x")
    for day in range(1, 10):
        at(monkeypatch, f"202611{day:02d}090000")
        edits.set_series(cfg, conn, "solo.pdf", f"S{day}", 1)
    assert len(daily(cfg)) == 7
    assert (cfg.state / "backup" / "kokindle-backup-20260101-000000.json").exists()
    assert (cfg.state / "backup" / "overrides-notes.json").exists()


def test_daily_copy_failure_does_not_fail_the_edit(cfg, conn):
    (cfg.state / "backup").write_text("a file where the folder should be")
    edits.set_series(cfg, conn, "solo.pdf", "Still saved", 1)
    assert one(conn, "select series from v_books where path = 'solo.pdf'") == ("Still saved",)
    assert json.loads((cfg.state / "overrides.json").read_text())[0]["series"] == "Still saved"


def test_backup_contains_overrides_folder_prefs_and_settings(cfg, conn, monkeypatch):
    at(monkeypatch, "20261124101112")
    edits.set_series(cfg, conn, "solo.pdf", "Saga", 2)
    edits.set_view(conn, "A", "list")
    edits.set_sort(conn, "A", "recent")
    cfg.settings.parent.mkdir()
    cfg.settings.write_text(json.dumps({"recentView": "list"}))
    out = backup.make_backup(cfg, conn)
    assert out == cfg.state / "backup" / "kokindle-backup-20261124-101112.json"
    data = json.loads(out.read_text())
    assert data["format"] == "kokindle-backup" and data["version"] == 1
    assert [o["series"] for o in data["overrides"]] == ["Saga"]
    assert {"path": "A", "view_mode": "list", "sort": "recent"} in data["folders"]
    assert data["settings"] == {"recentView": "list"}


@pytest.mark.parametrize("content", [None, "not json {", '["a list"]'])
def test_backup_without_readable_settings(cfg, conn, content):
    if content is not None:
        cfg.settings.parent.mkdir()
        cfg.settings.write_text(content)
    data = json.loads(backup.make_backup(cfg, conn).read_text())
    assert data["settings"] is None


def test_cli_backup_prints_path(cfg, conn, capsys):
    conn.close()
    assert main(["backup"]) == 0
    res = json.loads(capsys.readouterr().out)
    assert res["ok"] is True and res["path"].startswith(str(cfg.state / "backup" / "kokindle-backup-"))
    assert json.loads(open(res["path"]).read())["format"] == "kokindle-backup"


def test_round_trip_restores_overrides_and_prefs(cfg, conn):
    edits.set_series(cfg, conn, "solo.pdf", "Saga", 2)
    edits.set_authors(cfg, conn, "A/x.epub", ["Kept Author"])
    edits.set_view(conn, "A", "list")
    edits.set_sort(conn, "B", "added")
    snap = backup.make_backup(cfg, conn)
    before = (conn.execute("select * from overrides order by content_id").fetchall(),
              conn.execute("select path, view_mode, sort from folders order by path").fetchall(),
              conn.execute("select path, author, position from book_authors order by path, position").fetchall())
    before = [[tuple(r) for r in part] for part in before]
    edits.set_series(cfg, conn, "solo.pdf", None, None)
    edits.set_authors(cfg, conn, "A/x.epub", ["Other"])
    edits.set_authors(cfg, conn, "solo.pdf", ["Extra"])
    edits.set_view(conn, "A", "mosaic")
    edits.set_sort(conn, "B", "title")
    edits.set_sort(conn, "A", "author")
    res = backup.restore(cfg, conn, str(snap))
    assert {k: v for k, v in res.items() if k != "previous"} == {"overrides": 2, "folders": 3, "skipped_folders": 0}
    after = (conn.execute("select * from overrides order by content_id").fetchall(),
             conn.execute("select path, view_mode, sort from folders order by path").fetchall(),
             conn.execute("select path, author, position from book_authors order by path, position").fetchall())
    assert [[tuple(r) for r in part] for part in after] == before
    assert one(conn, "select series from v_books where path = 'solo.pdf'") == ("Saga",)
    assert one(conn, "select count from v_authors where author = 'Other'") is None
    exported = json.loads((cfg.state / "overrides.json").read_text())
    assert sorted(r["content_id"] for r in exported) == sorted(r[0] for r in before[0])


def test_restore_skips_folders_missing_from_index(cfg, conn):
    edits.set_view(conn, "A", "list")
    snap = backup.make_backup(cfg, conn)
    data = json.loads(snap.read_text())
    data["folders"].append({"path": "Gone", "view_mode": "list", "sort": "title"})
    snap.write_text(json.dumps(data))
    res = backup.restore(cfg, conn, str(snap))
    assert res["skipped_folders"] == 1
    assert one(conn, "select 1 from folders where path = 'Gone'") is None


def _good(cfg, conn):
    edits.set_series(cfg, conn, "solo.pdf", "Saga", 2)
    return json.loads(backup.make_backup(cfg, conn).read_text())


BAD = {
    "wrong format": lambda d: d.update(format="other"),
    "wrong version": lambda d: d.update(version=2),
    "no version": lambda d: d.pop("version"),
    "overrides not a list": lambda d: d.update(overrides={}),
    "override without content_id": lambda d: d["overrides"].append({"series": "x"}),
    "override bad authors json": lambda d: d["overrides"].append({"content_id": "z", "authors_json": "not json"}),
    "override authors not strings": lambda d: d["overrides"].append({"content_id": "z", "authors_json": "[1]"}),
    "override bad series_index": lambda d: d["overrides"].append({"content_id": "z", "series_index": "one"}),
    "folders not a list": lambda d: d.update(folders="x"),
    "folder bad mode": lambda d: d["folders"].append({"path": "A", "view_mode": "grid", "sort": "title"}),
    "folder bad sort": lambda d: d["folders"].append({"path": "A", "view_mode": "list", "sort": "nope"}),
}


@pytest.mark.parametrize("name", list(BAD))
def test_restore_rejects_invalid_file_and_changes_nothing(cfg, conn, name):
    data = _good(cfg, conn)
    edits.set_series(cfg, conn, "solo.pdf", "Current", 1)
    edits.set_view(conn, "A", "list")
    BAD[name](data)
    bad = cfg.state / "bad.json"
    bad.write_text(json.dumps(data))
    with pytest.raises(IndexerError):
        backup.restore(cfg, conn, str(bad))
    assert one(conn, "select series from v_books where path = 'solo.pdf'") == ("Current",)
    assert one(conn, "select view_mode from folders where path = 'A'") == ("list",)


@pytest.mark.parametrize("content", ["not json {", "[]", '"str"', ""])
def test_restore_rejects_non_backup_files(cfg, conn, content):
    bad = cfg.state / "bad.json"
    bad.write_text(content)
    with pytest.raises(IndexerError):
        backup.restore(cfg, conn, str(bad))


def test_restore_missing_file(cfg, conn):
    with pytest.raises(IndexerError, match="cannot read"):
        backup.restore(cfg, conn, str(cfg.state / "nope.json"))


def test_restore_is_all_or_nothing_when_apply_fails(cfg, conn, monkeypatch):
    snap = backup.make_backup(cfg, conn)
    edits.set_series(cfg, conn, "solo.pdf", "Current", 1)
    edits.set_view(conn, "A", "list")

    def boom(*a):
        raise RuntimeError("mid-apply")
    monkeypatch.setattr(backup, "refresh_book_authors", boom)
    with pytest.raises(RuntimeError):
        backup.restore(cfg, conn, str(snap))
    assert one(conn, "select series from v_books where path = 'solo.pdf'") == ("Current",)
    assert one(conn, "select view_mode from folders where path = 'A'") == ("list",)
    assert one(conn, "select count(*) from overrides") == (1,)


def test_cli_restore_round_trip_and_error(cfg, conn, capsys):
    edits.set_series(cfg, conn, "solo.pdf", "Saga", 2)
    snap = backup.make_backup(cfg, conn)
    edits.set_series(cfg, conn, "solo.pdf", None, None)
    conn.close()
    assert main(["restore", str(snap)]) == 0
    res = json.loads(capsys.readouterr().out)
    assert res["ok"] is True and res["overrides"] == 1
    assert main(["restore", str(cfg.state / "missing.json")]) == 1
    assert json.loads(capsys.readouterr().out)["ok"] is False


def test_restore_first_saves_a_full_backup_of_the_state_it_replaces(cfg, conn, monkeypatch):
    at(monkeypatch, "20261124101010")
    edits.set_series(cfg, conn, "solo.pdf", "Saga", 2)
    snap = backup.make_backup(cfg, conn)
    snap_text = snap.read_text()
    edits.set_series(cfg, conn, "solo.pdf", "Current", 5)
    edits.set_view(conn, "A", "list")
    res = backup.restore(cfg, conn, str(snap))
    prev = res["previous"]
    assert prev != str(snap) and snap.read_text() == snap_text
    data = json.loads(open(prev).read())
    assert [(r["content_id"], r["series"], r["series_index"]) for r in data["overrides"]] == [
        (one(conn, "select content_id from books where path = 'solo.pdf'")[0], "Current", 5)]
    assert {"path": "A", "view_mode": "list", "sort": "title"} in data["folders"]
    assert one(conn, "select series from v_books where path = 'solo.pdf'") == ("Saga",)


def test_a_failed_restore_check_writes_no_backup(cfg, conn):
    bad = cfg.state / "bad.json"
    bad.write_text("[]")
    with pytest.raises(IndexerError):
        backup.restore(cfg, conn, str(bad))
    assert not list((cfg.state / "backup").glob("kokindle-backup-*.json"))


def test_restore_succeeds_with_a_warning_when_only_the_overrides_file_cannot_be_written(cfg, conn, monkeypatch):
    edits.set_series(cfg, conn, "solo.pdf", "Saga", 2)
    snap = backup.make_backup(cfg, conn)
    edits.set_series(cfg, conn, "solo.pdf", "Current", 5)

    def full(*a):
        raise OSError(28, "No space left on device")
    with monkeypatch.context() as m:
        m.setattr(edits, "export_overrides", full)
        res = backup.restore(cfg, conn, str(snap))
    assert one(conn, "select series from v_books where path = 'solo.pdf'") == ("Saga",)
    assert res["overrides"] == 1 and "overrides.json" in res["warning"] and "No space left on device" in res["warning"]
    assert "warning" not in backup.restore(cfg, conn, str(snap))
