import os

import pytest
from conftest import make_ccdb, make_epub

from kokindle_index import db, power
from kokindle_index import scan as scan_mod
from kokindle_index.refresh import docs_signature, refresh


@pytest.fixture
def awake(monkeypatch):
    monkeypatch.setattr(power, "state", lambda: "active")


@pytest.fixture
def lib(cfg):
    make_epub(cfg.documents / "Banks" / "Use of Weapons.epub", title="Use of Weapons", creators=["Iain M. Banks"])
    (cfg.documents / "report.pdf").write_bytes(b"%PDF report")
    return cfg


def bump(path, seconds=10):
    st = path.stat()
    os.utime(path, (st.st_atime + seconds, st.st_mtime + seconds))


def test_signature_is_stable_when_nothing_changes(lib):
    assert docs_signature(lib.documents) == docs_signature(lib.documents)


def test_signature_changes_when_a_book_is_added_in_a_subfolder(lib):
    before = docs_signature(lib.documents)
    (lib.documents / "Banks" / "Excession.pdf").write_bytes(b"%PDF x")
    bump(lib.documents / "Banks")
    assert docs_signature(lib.documents) != before


def test_signature_changes_when_a_folder_is_added(lib):
    before = docs_signature(lib.documents)
    (lib.documents / "New").mkdir()
    assert docs_signature(lib.documents) != before


def test_signature_ignores_sdr_and_hidden_folders(lib):
    (lib.documents / "report.sdr").mkdir()
    (lib.documents / ".hidden").mkdir()
    before = docs_signature(lib.documents)
    (lib.documents / "report.sdr" / "state.mbs").write_bytes(b"x")
    bump(lib.documents / "report.sdr")
    (lib.documents / ".hidden" / "h.pdf").write_bytes(b"x")
    bump(lib.documents / ".hidden")
    assert docs_signature(lib.documents) == before


def test_first_refresh_scans(lib, awake):
    conn = db.open_db(lib)
    r = refresh(lib, conn)
    assert r["mode"] == "scan" and r["added"] == 2


def test_unchanged_library_refresh_skips_the_scan(lib, awake, monkeypatch):
    d = lib.documents
    make_ccdb(lib.cc_db, [{"p_uuid": "u1", "p_location": f"{d}/report.pdf", "p_percentFinished": 10.0,
                           "p_lastAccess": 100}])
    conn = db.open_db(lib)
    refresh(lib, conn)
    monkeypatch.setattr(scan_mod, "scan", lambda *a, **k: pytest.fail("scanned an unchanged library"))
    r = refresh(lib, conn)
    assert r == {"mode": "quick", "changed": 0}


def test_quick_refresh_still_picks_up_stock_reader_progress(lib, awake):
    d = lib.documents
    make_ccdb(lib.cc_db, [{"p_uuid": "u1", "p_location": f"{d}/report.pdf", "p_percentFinished": 10.0,
                           "p_lastAccess": 100}])
    conn = db.open_db(lib)
    refresh(lib, conn)
    make_ccdb(lib.cc_db, [{"p_uuid": "u1", "p_location": f"{d}/report.pdf", "p_percentFinished": 40.0,
                           "p_lastAccess": 200}])
    r = refresh(lib, conn)
    assert r == {"mode": "quick", "changed": 1}
    row = conn.execute("select progress, last_opened from books where path = 'report.pdf'").fetchone()
    assert (row["progress"], row["last_opened"]) == (0.4, 200)


def test_changed_library_refresh_scans(lib, awake):
    conn = db.open_db(lib)
    refresh(lib, conn)
    (lib.documents / "Banks" / "Excession.pdf").write_bytes(b"%PDF x")
    bump(lib.documents / "Banks")
    r = refresh(lib, conn)
    assert r["mode"] == "scan" and r["added"] == 1


def test_refresh_does_nothing_while_the_device_is_not_awake(lib, monkeypatch):
    monkeypatch.setattr(power, "state", lambda: "screenSaver")
    monkeypatch.setattr(scan_mod, "scan", lambda *a, **k: pytest.fail("scanned while asleep"))
    conn = db.open_db(lib)
    assert refresh(lib, conn) == {"mode": "asleep", "state": "screenSaver"}
    assert db.get_meta(conn, "docs_signature") is None


def test_unknown_power_state_counts_as_awake(lib, monkeypatch):
    monkeypatch.setattr(power, "state", lambda: None)
    conn = db.open_db(lib)
    assert refresh(lib, conn)["mode"] == "scan"


def test_power_state_reads_powerd(monkeypatch):
    monkeypatch.setattr(power, "_lipc", lambda: "active\n")
    assert power.state() == "active"
    monkeypatch.setattr(power, "_lipc", lambda: None)
    assert power.state() is None


def test_cli_refresh_and_scan_store_the_signature(cfg, capsys, monkeypatch):
    import json
    from kokindle_index.__main__ import main
    monkeypatch.setattr(power, "state", lambda: "active")
    (cfg.documents / "a.pdf").write_bytes(b"%PDF a")
    assert main(["scan"]) == 0
    capsys.readouterr()
    assert main(["refresh"]) == 0
    assert json.loads(capsys.readouterr().out)["mode"] == "quick"


def test_refresh_scans_once_after_an_update_that_changes_stored_covers(lib, awake):
    conn = db.open_db(lib)
    refresh(lib, conn)
    assert refresh(lib, conn)["mode"] == "quick"
    db.set_meta(conn, "covers_version", "0")  # a library indexed by a build that stored full-size covers
    conn.commit()
    assert refresh(lib, conn)["mode"] == "scan"
    assert refresh(lib, conn)["mode"] == "quick"


def test_library_indexed_at_covers_version_1_gets_one_full_scan(lib, awake):
    conn = db.open_db(lib)
    refresh(lib, conn)
    db.set_meta(conn, "covers_version", "1")  # indexed before placeholder thumbnails were dropped
    conn.commit()
    assert refresh(lib, conn)["mode"] == "scan"
    assert refresh(lib, conn)["mode"] == "quick"
