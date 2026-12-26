import json

import pytest
from conftest import make_epub

from kokindle_index import db, edits
from kokindle_index.config import IndexerError
from kokindle_index.scan import scan


@pytest.fixture
def conn(cfg):
    make_epub(cfg.documents / "A" / "x.epub", title="Dup", creators=["Orig Author"], calibre_series="Orig", series_index=1)
    (cfg.documents / "B").mkdir()
    (cfg.documents / "B" / "x.epub").write_bytes((cfg.documents / "A" / "x.epub").read_bytes())
    (cfg.documents / "solo.pdf").write_bytes(b"solo")
    c = db.open_db(cfg)
    scan(cfg, c)
    return c


def one(conn, sql, *args):
    r = conn.execute(sql, args).fetchone()
    return None if r is None else tuple(r)


def test_set_series_visible_in_v_books_and_v_series(cfg, conn):
    edits.set_series(cfg, conn, "solo.pdf", "Solo Saga", 2.5)
    assert one(conn, "select series, series_index from v_books where path = 'solo.pdf'") == ("Solo Saga", 2.5)
    assert one(conn, "select count from v_series where series = 'Solo Saga'") == (1,)
    assert one(conn, "select count from v_series where series = 'Orig'") == (2,)


def test_set_authors_override_updates_v_authors_for_duplicates(cfg, conn):
    edits.set_authors(cfg, conn, "A/x.epub", ["New One", "New Two"])
    for p in ("A/x.epub", "B/x.epub"):
        assert one(conn, "select authors from v_books where path = ?", p) == ("New One & New Two",)
        assert [r[0] for r in conn.execute("select author from book_authors where path = ? order by position", (p,))] \
            == ["New One", "New Two"]
    assert one(conn, "select count, sort_key from v_authors where author = 'New Two'") == (2, "Two, New")
    assert one(conn, "select count from v_authors where author = 'Orig Author'") is None


def test_clear_override_restores_scanned_values(cfg, conn):
    edits.set_series(cfg, conn, "A/x.epub", "Other", 9)
    edits.set_authors(cfg, conn, "A/x.epub", ["Z"])
    edits.set_series(cfg, conn, "A/x.epub", None, None)
    edits.set_authors(cfg, conn, "A/x.epub", None)
    assert one(conn, "select series, series_index, authors from v_books where path = 'B/x.epub'") == ("Orig", 1.0, "Orig Author")
    assert one(conn, "select count(*) from overrides") == (0,)
    assert one(conn, "select count from v_authors where author = 'Orig Author'") == (2,)
    assert json.loads((cfg.state / "overrides.json").read_text()) == []


def test_overrides_survive_rescan(cfg, conn):
    edits.set_authors(cfg, conn, "solo.pdf", ["Kept"])
    (cfg.documents / "solo.pdf").write_bytes(b"solo")
    scan(cfg, conn)
    assert [r[0] for r in conn.execute("select author from book_authors where path = 'solo.pdf'")] == ["Kept"]


def test_overrides_json_written_and_reimported_after_corruption(cfg, conn):
    edits.set_series(cfg, conn, "solo.pdf", "Saved", 1)
    edits.set_authors(cfg, conn, "solo.pdf", ["Saved Author"])
    exported = json.loads((cfg.state / "overrides.json").read_text())
    assert len(exported) == 1 and exported[0]["series"] == "Saved"
    conn.close()
    cfg.db_path.write_bytes(b"corrupt" * 1000)
    conn = db.open_db(cfg)
    scan(cfg, conn)
    assert one(conn, "select series, authors from v_books where path = 'solo.pdf'") == ("Saved", "Saved Author")
    assert one(conn, "select count from v_authors where author = 'Saved Author'") == (1,)


def test_set_view_and_sort(cfg, conn):
    edits.set_view(conn, "A", "list")
    edits.set_sort(conn, "A", "recent")
    assert one(conn, "select view_mode, sort from folders where path = 'A'") == ("list", "recent")
    with pytest.raises(IndexerError, match="^not a folder: Nope$"):
        edits.set_view(conn, "Nope", "list")


def test_set_view_rejects_unknown_mode(cfg, conn):
    with pytest.raises(IndexerError, match="^invalid view mode: grid$"):
        edits.set_view(conn, "A", "grid")
    with pytest.raises(IndexerError, match="^invalid sort: size$"):
        edits.set_sort(conn, "A", "size")


def test_edit_unknown_book(cfg, conn):
    with pytest.raises(IndexerError, match="^not found: nope.pdf$"):
        edits.set_series(cfg, conn, "nope.pdf", "S", None)


def test_touch_sets_last_opened_to_now(cfg, conn, monkeypatch):
    monkeypatch.setattr(edits.time, "time", lambda: 1_800_000_000.7)
    assert edits.touch(conn, "solo.pdf") == {"path": "solo.pdf", "last_opened": 1_800_000_000}
    assert one(conn, "select last_opened from v_books where path = 'solo.pdf'") == (1_800_000_000,)
    with pytest.raises(IndexerError, match="^not found: nope.pdf$"):
        edits.touch(conn, "nope.pdf")


def test_set_sort_accepts_progress(cfg, conn):
    edits.set_sort(conn, "A", "progress")
    assert one(conn, "select sort from folders where path = 'A'") == ("progress",)


def test_explicit_clear_takes_a_file_series_away_but_none_reverts(cfg, conn):
    # B/x.epub carries series "Orig" in its file. "" is an explicit "no series"; None removes the override.
    edits.set_series(cfg, conn, "B/x.epub", "", None)
    assert one(conn, "select series, series_index from v_books where path = 'B/x.epub'") == (None, None)
    # A/x.epub is the same file (same content id), so the override covers both copies.
    assert one(conn, "select series, series_index from v_books where path = 'A/x.epub'") == (None, None)
    assert one(conn, "select count from v_series where series = 'Orig'") is None
    assert one(conn, "select series from overrides") == ("",)
    # Survives a rescan and the export / import round trip.
    scan(cfg, conn)
    assert one(conn, "select series from v_books where path = 'B/x.epub'") == (None,)
    assert [r["series"] for r in json.loads((cfg.state / "overrides.json").read_text())] == [""]
    # A blank series is the same clear; a series typed again replaces it.
    edits.set_series(cfg, conn, "B/x.epub", "   ", 7)
    assert one(conn, "select series, series_index from v_books where path = 'B/x.epub'") == (None, None)
    edits.set_series(cfg, conn, "B/x.epub", "Back", 3)
    assert one(conn, "select series, series_index from v_books where path = 'B/x.epub'") == ("Back", 3.0)
    edits.set_series(cfg, conn, "B/x.epub", "", None)
    edits.set_series(cfg, conn, "B/x.epub", None, None)
    assert one(conn, "select series, series_index from v_books where path = 'B/x.epub'") == ("Orig", 1.0)
    assert one(conn, "select count(*) from overrides") == (0,)


def test_cleared_series_survives_a_rebuilt_database(cfg, conn):
    edits.set_series(cfg, conn, "B/x.epub", "", None)
    conn.close()
    cfg.db_path.unlink()
    fresh = db.open_db(cfg)
    scan(cfg, fresh)
    assert one(fresh, "select series from v_books where path = 'B/x.epub'") == (None,)
