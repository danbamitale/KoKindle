import hashlib
import json
import multiprocessing as mp
import sqlite3
import time

import pytest

from kokindle_index import db
from kokindle_index.config import IndexerError, is_store
from kokindle_index.identity import content_id


def test_content_id_uses_first_64k_and_size(tmp_path):
    head = b"x" * 65536
    a, b = tmp_path / "a", tmp_path / "b"
    a.write_bytes(head + b"tail-one")
    b.write_bytes(head + b"other-longer-tail")
    assert content_id(a) != content_id(b)
    data = a.read_bytes()
    assert content_id(a) == hashlib.sha1(data[:65536]).hexdigest() + "-" + str(len(data))


def test_open_db_creates_schema_and_views(cfg):
    conn = db.open_db(cfg)
    names = {r[0] for r in conn.execute("select name from sqlite_master where type in ('table','view')")}
    assert {"books", "book_authors", "folders", "overrides", "meta"} <= names
    assert {"v_books", "v_folder_items", "v_series", "v_authors"} <= names
    assert db.get_meta(conn, "schema_version") == str(db.SCHEMA_VERSION)
    assert conn.execute("pragma journal_mode").fetchone()[0] == "delete"


def test_open_db_recovers_corrupt_file(cfg):
    cfg.db_path.write_bytes(b"this is not a database" * 100)
    (cfg.state / "overrides.json").write_text(json.dumps([]))
    imported = []
    db.after_create.append(lambda conn, c: imported.append(True))
    try:
        conn = db.open_db(cfg)
    finally:
        db.after_create.pop()
    assert db.get_meta(conn, "schema_version") == str(db.SCHEMA_VERSION)
    assert list(cfg.state.glob("index.db.broken-*"))
    assert imported == [True]


def _hold_lock(state, ready, release):
    import os
    os.environ["KOKINDLE_STATE"] = state
    from kokindle_index.config import Config
    with db.lock(Config.from_env()):
        ready.set()
        release.wait(5)


def test_lock_times_out_busy(cfg):
    ctx = mp.get_context("spawn")
    ready, release = ctx.Event(), ctx.Event()
    p = ctx.Process(target=_hold_lock, args=(str(cfg.state), ready, release))
    p.start()
    try:
        assert ready.wait(10)
        start = time.monotonic()
        with pytest.raises(IndexerError, match="^busy, try again$"):
            with db.lock(cfg, timeout=0.2):
                pass
        assert time.monotonic() - start < 2
    finally:
        release.set()
        p.join(5)


def test_is_store():
    assert is_store("Downloads/Items01/x.kfx")
    assert is_store("Downloads")
    assert not is_store("Downloadsx/a.pdf")
    assert not is_store("a/Downloads/b.pdf")


def test_open_db_does_not_discard_on_operational_error(cfg, monkeypatch):
    import sqlite3
    conn = db.open_db(cfg)
    conn.close()
    real = db._connect

    def busy(c):
        conn = real(c)
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(db, "_connect", busy)
    with pytest.raises(sqlite3.OperationalError):
        db.open_db(cfg)
    assert not list(cfg.state.glob("index.db.broken-*"))


def test_open_db_refreshes_the_views_of_an_older_database(cfg):
    conn = db.open_db(cfg)
    conn.execute("drop view v_books")
    conn.execute("create view v_books as select path, series from books")
    conn.execute("delete from meta where key = 'views_version'")
    conn.commit()
    conn.close()
    conn = db.open_db(cfg)
    cols = [r[1] for r in conn.execute("pragma table_info(v_books)")]
    assert "series_index" in cols and "abs_path" in cols
    assert db.get_meta(conn, "views_version") == str(db.VIEWS_VERSION)
    assert {"v_folder_items", "v_series", "v_authors"} <= {r[0] for r in conn.execute("select name from sqlite_master where type = 'view'")}


def test_view_refresh_is_atomic_for_other_readers(cfg):
    conn = db.open_db(cfg)
    conn.execute("delete from meta where key = 'views_version'")
    conn.commit()
    conn.close()

    seen = []
    reader = sqlite3.connect(cfg.db_path, timeout=0.2)

    def probe(statement):
        # Fires as each statement starts; at the first CREATE VIEW every drop has run.
        if statement.strip().lower().startswith("create view v_books"):
            try:
                reader.execute("select count(*) from v_books").fetchone()
                seen.append("ok")
            except sqlite3.OperationalError as e:
                seen.append(str(e))

    conn = db._connect(cfg)
    conn.set_trace_callback(probe)
    db._refresh_views(conn)
    conn.set_trace_callback(None)
    reader.close()
    assert seen == ["ok"]
    assert db.get_meta(conn, "views_version") == str(db.VIEWS_VERSION)
