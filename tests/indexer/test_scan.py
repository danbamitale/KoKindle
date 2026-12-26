import os

import pytest
from conftest import credits, make_ccdb, make_epub, make_koreader_sdr

from kokindle_index import db
from kokindle_index import scan as scan_mod
from kokindle_index.scan import scan

DAY = 86400


@pytest.fixture
def tree(cfg):
    d = cfg.documents
    make_epub(d / "Banks" / "Use of Weapons - Iain M. Banks.epub", title="Use of Weapons",
              creators=["Iain M. Banks"], calibre_series="Culture", series_index="3", cover_bytes=b"jpg")
    ko = d / "Banks" / "Player of Games - Iain M. Banks.pdf"
    ko.write_bytes(b"%PDF ko")
    make_koreader_sdr(ko, {"title": "The Player of Games", "series": "Culture #2"}, percent=0.5)
    (d / "report.pdf").write_bytes(b"%PDF report")
    (d / "Downloads" / "Items01").mkdir(parents=True)
    (d / "Downloads" / "Items01" / "x_B0ABCDEFGH.kfx").write_bytes(b"kfx")
    (d / "report.sdr").mkdir()
    (d / "report.sdr" / "inner.pdf").write_bytes(b"%PDF hidden")
    (d / "run.sh").write_text("echo hi")
    (d / ".hidden").mkdir()
    (d / ".hidden" / "h.pdf").write_bytes(b"%PDF h")
    (d / "dictionaries").mkdir()
    (d / "dictionaries" / "dict.mobi").write_bytes(b"dict")
    make_ccdb(cfg.cc_db, [{"p_uuid": "u-report", "p_location": f"{d}/report.pdf",
                           "p_titles_0_nominal": "Quarterly Report", "j_credits": credits("Acme"),
                           "p_percentFinished": 25.0, "p_lastAccess": 100}])
    return d


def rows(conn, sql="select * from books order by path", args=()):
    return [dict(r) for r in conn.execute(sql, args)]


def book(conn, path):
    r = conn.execute("select * from v_books where path = ?", (path,)).fetchone()
    return None if r is None else dict(r)


def set_override(conn, path, **kw):
    cid = book(conn, path)["content_id"]
    conn.execute("insert or replace into overrides(content_id, series, series_index) values (?, ?, ?)",
                 (cid, kw.get("series"), kw.get("series_index")))
    conn.commit()
    return cid


def test_scan_indexes_books_and_skips_noise(cfg, tree):
    conn = db.open_db(cfg)
    res = scan(cfg, conn)
    paths = [r["path"] for r in rows(conn)]
    assert paths == ["Banks/Player of Games - Iain M. Banks.pdf", "Banks/Use of Weapons - Iain M. Banks.epub",
                     "Downloads/Items01/x_B0ABCDEFGH.kfx", "report.pdf"]
    assert res["added"] == 4 and res["total"] == 4
    epub = book(conn, "Banks/Use of Weapons - Iain M. Banks.epub")
    assert epub["readable"] == 0 and epub["series"] == "Culture" and epub["series_index"] == 3.0
    assert epub["cover"] == str(cfg.covers / (epub["content_id"] + ".jpg"))
    assert (cfg.covers / (epub["content_id"] + ".jpg")).read_bytes() == b"jpg"
    ko = book(conn, "Banks/Player of Games - Iain M. Banks.pdf")
    assert (ko["title"], ko["series"], ko["series_index"], ko["progress"]) == ("The Player of Games", "Culture", 2.0, 0.5)
    assert book(conn, "Downloads/Items01/x_B0ABCDEFGH.kfx")["store"] == 1
    rep = book(conn, "report.pdf")
    assert (rep["title"], rep["authors"], rep["progress"], rep["cc_uuid"], rep["last_opened"]) == \
        ("Quarterly Report", "Acme", 0.25, "u-report", 100)
    assert rep["abs_path"] == f"{cfg.documents}/report.pdf"
    folders = {r["path"] for r in rows(conn, "select path from folders")}
    assert folders == {"", "Banks", "Downloads", "Downloads/Items01"}
    assert db.get_meta(conn, "scan_state") == "idle"
    assert {r["author"] for r in rows(conn, "select author from v_authors")} >= {"Iain M. Banks", "Acme"}


def test_scan_unchanged_files_not_rehashed(cfg, tree, monkeypatch):
    conn = db.open_db(cfg)
    scan(cfg, conn)
    calls = []
    real = scan_mod.content_id
    monkeypatch.setattr(scan_mod, "content_id", lambda p: calls.append(p) or real(p))
    res = scan(cfg, conn)
    assert calls == [] and res["added"] == res["updated"] == res["moved"] == res["removed"] == 0


def test_scan_rereads_changed_koreader_sidecar(cfg, tree):
    conn = db.open_db(cfg)
    scan(cfg, conn)
    p = cfg.documents / "Banks" / "Player of Games - Iain M. Banks.pdf"
    lua = p.with_name(p.stem + ".sdr") / "metadata.pdf.lua"
    make_koreader_sdr(p, {"title": "The Player of Games"}, percent=0.75)
    st = lua.stat()
    os.utime(lua, (st.st_atime, st.st_mtime + 10))
    scan(cfg, conn)
    assert book(conn, "Banks/Player of Games - Iain M. Banks.pdf")["progress"] == 0.75


def test_scan_detects_move_keeps_override(cfg, tree):
    conn = db.open_db(cfg)
    scan(cfg, conn)
    set_override(conn, "report.pdf", series="Reports", series_index=1)
    (cfg.documents / "Work").mkdir()
    os.rename(cfg.documents / "report.pdf", cfg.documents / "Work" / "report.pdf")
    res = scan(cfg, conn)
    assert res["moved"] == 1 and res["removed"] == 0 and res["added"] == 0
    assert book(conn, "report.pdf") is None
    moved = book(conn, "Work/report.pdf")
    assert moved["series"] == "Reports" and moved["added_at"] is not None
    assert rows(conn, "select author from book_authors where path = 'Work/report.pdf'") == [{"author": "Acme"}]


def test_scan_last_opened_ignores_move_reset(cfg, tree):
    conn = db.open_db(cfg)
    scan(cfg, conn)
    assert book(conn, "report.pdf")["last_opened"] == 100
    (cfg.documents / "Work").mkdir()
    os.rename(cfg.documents / "report.pdf", cfg.documents / "Work" / "report.pdf")
    new = f"{cfg.documents}/Work/report.pdf"
    make_ccdb(cfg.cc_db, [{"p_uuid": "u-new", "p_location": new, "p_lastAccess": 500}])
    scan(cfg, conn)
    assert book(conn, "Work/report.pdf")["last_opened"] == 100
    make_ccdb(cfg.cc_db, [{"p_uuid": "u-new", "p_location": new, "p_lastAccess": 900}])
    scan(cfg, conn)
    assert book(conn, "Work/report.pdf")["last_opened"] == 900


def test_scan_moved_before_cc_recatalogues(cfg, tree):
    conn = db.open_db(cfg)
    scan(cfg, conn)
    (cfg.documents / "Work").mkdir()
    os.rename(cfg.documents / "report.pdf", cfg.documents / "Work" / "report.pdf")
    make_ccdb(cfg.cc_db, [])
    scan(cfg, conn)
    new = f"{cfg.documents}/Work/report.pdf"
    make_ccdb(cfg.cc_db, [{"p_uuid": "u-new", "p_location": new, "p_lastAccess": 500}])
    scan(cfg, conn)
    assert book(conn, "Work/report.pdf")["last_opened"] == 100


def test_scan_removed_file_orphans_then_prunes_override(cfg, tree):
    conn = db.open_db(cfg)
    now = 1_000_000
    scan(cfg, conn, now=now)
    cid = set_override(conn, "report.pdf", series="S")
    data = (cfg.documents / "report.pdf").read_bytes()
    (cfg.documents / "report.pdf").unlink()
    res = scan(cfg, conn, now=now)
    assert res["removed"] == 1
    orphan = rows(conn, "select orphaned_at from overrides where content_id = ?", (cid,))
    assert orphan == [{"orphaned_at": now}]
    (cfg.documents / "report.pdf").write_bytes(data)
    scan(cfg, conn, now=now + 10 * DAY)
    assert rows(conn, "select orphaned_at from overrides where content_id = ?", (cid,)) == [{"orphaned_at": None}]
    (cfg.documents / "report.pdf").unlink()
    scan(cfg, conn, now=now + 11 * DAY)
    scan(cfg, conn, now=now + 11 * DAY + 31 * DAY)
    assert rows(conn, "select * from overrides where content_id = ?", (cid,)) == []


def test_duplicate_copies_both_indexed(cfg, tree):
    for sub in ("A", "B"):
        make_epub(cfg.documents / sub / "x.epub", title="Dup", creators=["D"])
    os.utime(cfg.documents / "B" / "x.epub", (0, os.stat(cfg.documents / "A" / "x.epub").st_mtime))
    (cfg.documents / "B" / "x.epub").write_bytes((cfg.documents / "A" / "x.epub").read_bytes())
    conn = db.open_db(cfg)
    scan(cfg, conn)
    a, b = book(conn, "A/x.epub"), book(conn, "B/x.epub")
    assert a["content_id"] == b["content_id"]
    set_override(conn, "A/x.epub", series="Shared")
    assert book(conn, "B/x.epub")["series"] == "Shared"
    os.rename(cfg.documents / "A" / "x.epub", cfg.documents / "x.epub")
    res = scan(cfg, conn)
    assert res["moved"] == 1
    assert {r["path"] for r in rows(conn, "select path from books where content_id = ?", (a["content_id"],))} == \
        {"x.epub", "B/x.epub"}


def test_scan_survives_corrupt_epub(cfg):
    (cfg.documents / "Broken Thing - Some One.epub").write_bytes(b"garbage")
    conn = db.open_db(cfg)
    scan(cfg, conn)
    b = book(conn, "Broken Thing - Some One.epub")
    assert (b["title"], b["authors"], b["cover"]) == ("Broken Thing", "Some One", None)


def test_rescan_after_partial_commit(cfg, monkeypatch):
    for i in range(30):
        (cfg.documents / f"book{i:02d}.txt").write_text(f"book {i}")
    conn = db.open_db(cfg)
    calls = {"n": 0}
    real = scan_mod.merge

    def flaky(*a, **kw):
        calls["n"] += 1
        if calls["n"] == 26:
            raise RuntimeError("killed")
        return real(*a, **kw)

    monkeypatch.setattr(scan_mod, "merge", flaky)
    with pytest.raises(RuntimeError):
        scan(cfg, conn)
    conn.close()
    conn = db.open_db(cfg)
    assert conn.execute("select count(*) from books").fetchone()[0] == 25
    monkeypatch.setattr(scan_mod, "merge", real)
    scan(cfg, conn)
    assert conn.execute("select count(*) from books").fetchone()[0] == 30
    assert conn.execute("select count(distinct path) from book_authors").fetchone()[0] == 0
    assert db.get_meta(conn, "scan_state") == "idle"


def test_v_folder_items_root_has_store_entry(cfg, tree):
    conn = db.open_db(cfg)
    scan(cfg, conn)
    root = rows(conn, "select kind, name, path, child_count from v_folder_items where folder = '' order by kind, name")
    assert {"kind": "store", "name": "Kindle Store", "path": "Downloads/Items01", "child_count": 1} in root
    assert not [r for r in root if r["kind"] == "folder" and r["name"] == "Downloads"]
    assert {"kind": "folder", "name": "Banks", "path": "Banks", "child_count": 2} in root
    assert [r["name"] for r in root if r["kind"] == "book"] == ["report.pdf"]


def test_unreadable_file_skipped_not_fatal(cfg, tree, monkeypatch):
    conn = db.open_db(cfg)
    real = scan_mod.content_id

    def failing(p):
        if p.name == "report.pdf":
            raise PermissionError(13, "Permission denied")
        return real(p)

    monkeypatch.setattr(scan_mod, "content_id", failing)
    res = scan(cfg, conn)
    assert res["skipped"] == 1 and res["total"] == 3
    assert db.get_meta(conn, "scan_state") == "idle"


def test_scan_state_reset_on_crash(cfg, tree, monkeypatch):
    conn = db.open_db(cfg)
    monkeypatch.setattr(scan_mod, "_join_cc", lambda *a: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(RuntimeError):
        scan(cfg, conn)
    assert db.get_meta(conn, "scan_state") == "idle"


def test_non_utf8_filename_skipped(cfg, tree):
    name = os.fsencode(cfg.documents) + b"/bad\xff.pdf"
    try:
        with open(name, "wb") as f:
            f.write(b"x")
    except OSError:
        pytest.skip("filesystem rejects non-UTF-8 names")
    conn = db.open_db(cfg)
    res = scan(cfg, conn)
    assert res["total"] == 4


def test_unreadable_dir_keeps_its_rows(cfg, tree, monkeypatch):
    conn = db.open_db(cfg)
    scan(cfg, conn)
    conn.execute("update folders set view_mode = 'list' where path = 'Banks'")
    conn.commit()
    real = os.scandir

    def flaky(path):
        if str(path).endswith("/Banks"):
            raise OSError(5, "Input/output error")
        return real(path)

    monkeypatch.setattr(scan_mod.os, "scandir", flaky)
    res = scan(cfg, conn)
    assert res["removed"] == 0 and res["total"] == 4
    assert tuple(conn.execute("select view_mode from folders where path = 'Banks'").fetchone()) == ("list",)


def test_rescan_clears_cover_paths_whose_file_is_gone(cfg):
    d = cfg.documents
    for n in ("a", "b", "c"):
        (d / f"{n}.pdf").write_bytes(n.encode())
    conn = db.open_db(cfg)
    scan(cfg, conn)
    thumbs = cfg.state / "thumbs"
    thumbs.mkdir()
    for n in ("a", "b"):
        (thumbs / f"{n}.jpg").write_bytes(b"j")
    conn.execute("update books set cover = ? || '/' || substr(filename, 1, 1) || '.jpg'", (str(thumbs),))
    conn.execute("update books set cover = '/no/such/dir/c.jpg' where filename = 'c.pdf'")
    conn.commit()
    (thumbs / "b.jpg").unlink()
    scan(cfg, conn)
    covers = {r["path"]: r["cover"] for r in rows(conn)}
    # The UI cannot stat files, so a dangling path would draw an empty box instead of the generated cover.
    assert covers == {"a.pdf": str(thumbs / "a.jpg"), "b.pdf": None, "c.pdf": None}


# --- covers: placeholder thumbnails, embedded MOBI covers --------------------------

def _jpeg(w, h):
    return (b"\xff\xd8\xff\xc0\x00\x0b\x08" + h.to_bytes(2, "big") + w.to_bytes(2, "big")
            + b"\x01\x01\x11\x00" + b"\0" * 32)


def _mobi_book(path, cover=None):
    from kokindle_index.mobi import build_mobi
    imgs = [_jpeg(10, 10)] + ([cover] if cover else [])
    path.write_bytes(build_mobi(b"<html><body>hi</body></html>", imgs, title="T", authors=["A"],
                                cover_index=2 if cover else None))


def _cc_thumb(cfg, name, data):
    t = cfg.documents.parent / "thumbs"
    t.mkdir(exist_ok=True)
    (t / name).write_bytes(data)
    return str(t / name)


def test_scan_ignores_a_placeholder_cc_thumbnail(cfg):
    d = cfg.documents
    (d / "a.pdf").write_bytes(b"%PDF a")
    (d / "b.pdf").write_bytes(b"%PDF b")
    ok = _cc_thumb(cfg, "ok.jpg", _jpeg(300, 450))
    bad = _cc_thumb(cfg, "bad.jpg", _jpeg(60, 40))
    make_ccdb(cfg.cc_db, [{"p_uuid": "a", "p_location": f"{d}/a.pdf", "p_thumbnail": ok},
                          {"p_uuid": "b", "p_location": f"{d}/b.pdf", "p_thumbnail": bad}])
    conn = db.open_db(cfg)
    scan(cfg, conn)
    assert (book(conn, "a.pdf")["cover"], book(conn, "b.pdf")["cover"]) == (ok, None)


def test_scan_takes_the_embedded_cover_of_a_mobi_with_a_placeholder_thumbnail(cfg):
    d = cfg.documents
    cover = _jpeg(300, 450)
    _mobi_book(d / "Chike.mobi", cover)
    _mobi_book(d / "Plain.mobi")
    make_ccdb(cfg.cc_db, [{"p_uuid": "c", "p_location": f"{d}/Chike.mobi",
                           "p_thumbnail": _cc_thumb(cfg, "ph.jpg", _jpeg(60, 40))},
                          {"p_uuid": "p", "p_location": f"{d}/Plain.mobi",
                           "p_thumbnail": _cc_thumb(cfg, "ph2.jpg", _jpeg(60, 40))}])
    conn = db.open_db(cfg)
    scan(cfg, conn)
    chike, plain = book(conn, "Chike.mobi"), book(conn, "Plain.mobi")
    assert chike["cover"] == str(cfg.covers / (chike["content_id"] + ".jpg"))
    assert (cfg.covers / (chike["content_id"] + ".jpg")).read_bytes() == cover
    assert plain["cover"] is None  # no cover anywhere: the generated cover shows


def test_scan_prefers_a_plausible_cc_thumbnail_over_the_embedded_cover(cfg):
    d = cfg.documents
    _mobi_book(d / "a.mobi", _jpeg(300, 450))
    good = _cc_thumb(cfg, "g.jpg", _jpeg(200, 300))
    make_ccdb(cfg.cc_db, [{"p_uuid": "a", "p_location": f"{d}/a.mobi", "p_thumbnail": good}])
    conn = db.open_db(cfg)
    scan(cfg, conn)
    assert book(conn, "a.mobi")["cover"] == good


def test_next_scan_fixes_a_row_that_stored_the_placeholder(cfg):
    d = cfg.documents
    _mobi_book(d / "Chike.mobi", _jpeg(300, 450))
    bad = _cc_thumb(cfg, "ph.jpg", _jpeg(60, 40))
    make_ccdb(cfg.cc_db, [{"p_uuid": "c", "p_location": f"{d}/Chike.mobi", "p_thumbnail": bad}])
    conn = db.open_db(cfg)
    scan(cfg, conn)
    conn.execute("update books set cover = ?", (bad,))  # what the earlier build stored
    conn.commit()
    res = scan(cfg, conn)
    assert res["updated"] == 0  # the file did not change; the cover pass still revisits the row
    b = book(conn, "Chike.mobi")
    assert b["cover"] == str(cfg.covers / (b["content_id"] + ".jpg"))


def test_quick_join_does_not_adopt_a_placeholder(cfg):
    from kokindle_index.meta_sources import CcIndex
    d = cfg.documents
    (d / "a.pdf").write_bytes(b"%PDF a")
    conn = db.open_db(cfg)
    scan(cfg, conn)
    make_ccdb(cfg.cc_db, [{"p_uuid": "a", "p_location": f"{d}/a.pdf",
                           "p_thumbnail": _cc_thumb(cfg, "ph.jpg", _jpeg(60, 40))}])
    scan_mod._join_cc(conn, CcIndex(cfg.cc_db, d), cfg)
    assert book(conn, "a.pdf")["cover"] is None


def test_scan_keeps_a_landscape_cc_thumbnail(cfg):
    d = cfg.documents
    (d / "deck.pdf").write_bytes(b"%PDF deck")
    wide = _cc_thumb(cfg, "wide.jpg", _jpeg(600, 400))
    make_ccdb(cfg.cc_db, [{"p_uuid": "d", "p_location": f"{d}/deck.pdf", "p_thumbnail": wide}])
    conn = db.open_db(cfg)
    scan(cfg, conn)
    assert book(conn, "deck.pdf")["cover"] == wide


def test_scan_rejects_a_tiny_embedded_mobi_cover(cfg):
    d = cfg.documents
    _mobi_book(d / "Tiny.mobi", _jpeg(60, 40))
    conn = db.open_db(cfg)
    scan(cfg, conn)
    b = book(conn, "Tiny.mobi")
    assert b["cover"] is None
    assert not list(cfg.covers.glob(b["content_id"] + ".*"))


def test_scan_keeps_a_landscape_embedded_mobi_cover(cfg):
    d = cfg.documents
    _mobi_book(d / "Wide.mobi", _jpeg(600, 400))
    conn = db.open_db(cfg)
    scan(cfg, conn)
    b = book(conn, "Wide.mobi")
    assert b["cover"] == str(cfg.covers / (b["content_id"] + ".jpg"))


def test_scan_detected_move_keeps_kosync_state(cfg, tree):
    conn = db.open_db(cfg)
    scan(cfg, conn)
    src = "Banks/Use of Weapons - Iain M. Banks.epub"
    conn.execute("insert into kosync_state(path, alias) values (?, ?)", (src, "linkedcopy"))
    conn.commit()
    (cfg.documents / "Moved").mkdir()
    os.rename(cfg.documents / src, cfg.documents / "Moved" / "Use of Weapons - Iain M. Banks.epub")
    scan(cfg, conn)
    rows = conn.execute("select path, alias from kosync_state").fetchall()
    assert [tuple(r) for r in rows] == [("Moved/Use of Weapons - Iain M. Banks.epub", "linkedcopy")]


def put(cfg, name, mtime, data=None):
    p = cfg.documents / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data or b"%PDF " + name.encode())
    os.utime(p, (mtime, mtime))
    return p


def test_added_at_first_scan_uses_the_file_date_capped_at_now(cfg):
    put(cfg, "old.pdf", 1000)
    put(cfg, "future.pdf", 9000)
    conn = db.open_db(cfg)
    scan(cfg, conn, now=5000)
    assert book(conn, "old.pdf")["added_at"] == 1000
    assert book(conn, "future.pdf")["added_at"] == 5000


def test_added_at_later_scan_stamps_the_scan_time(cfg):
    put(cfg, "old.pdf", 1000)
    conn = db.open_db(cfg)
    scan(cfg, conn, now=5000)
    put(cfg, "copied.pdf", 900)
    scan(cfg, conn, now=6000)
    assert book(conn, "copied.pdf")["added_at"] == 6000
    assert book(conn, "old.pdf")["added_at"] == 1000


def test_added_at_unfinished_first_scan_still_uses_the_file_date(cfg):
    put(cfg, "a.pdf", 1000)
    conn = db.open_db(cfg)
    scan(cfg, conn, now=5000)
    conn.execute("delete from meta where key = 'last_scan_at'")
    conn.commit()
    put(cfg, "b.pdf", 1100)
    scan(cfg, conn, now=6000)
    assert book(conn, "b.pdf")["added_at"] == 1100


def test_added_at_survives_a_move_and_a_replaced_file(cfg):
    p = put(cfg, "a.pdf", 1000)
    conn = db.open_db(cfg)
    scan(cfg, conn, now=5000)
    (cfg.documents / "Work").mkdir()
    os.rename(p, cfg.documents / "Work" / "a.pdf")
    scan(cfg, conn, now=6000)
    assert book(conn, "Work/a.pdf")["added_at"] == 1000
    put(cfg, "Work/a.pdf", 6500, b"%PDF replaced")
    scan(cfg, conn, now=7000)
    assert book(conn, "Work/a.pdf")["added_at"] == 1000
