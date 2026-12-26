import hashlib
import os

import pytest
from conftest import make_epub

from kokindle_index import db
from kokindle_index.kosync_id import partial_md5
from kokindle_index.scan import scan

OFFSETS = [0] + [1024 << (2 * i) for i in range(11)]


def reference(data: bytes) -> str:
    h = hashlib.md5()
    for off in OFFSETS:
        if off >= len(data):
            break
        h.update(data[off:off + 1024])
    return h.hexdigest()


@pytest.mark.parametrize("size", [10, 1500, 5000, 70000])
def test_partial_md5_matches_reference(tmp_path, size):
    data = os.urandom(size)
    p = tmp_path / "b.epub"
    p.write_bytes(data)
    assert partial_md5(p) == reference(data)


def test_partial_md5_samples_only_listed_offsets(tmp_path):
    data = bytearray(70000)
    p = tmp_path / "b.epub"
    p.write_bytes(bytes(data))
    base = partial_md5(p)
    data[2100] = 1  # 2048..4096 is not sampled
    data[3000] = 1
    p.write_bytes(bytes(data))
    assert partial_md5(p) == base
    data[1500] = 1
    p.write_bytes(bytes(data))
    assert partial_md5(p) != base


def test_partial_md5_edges(tmp_path):
    p = tmp_path / "e.epub"
    p.write_bytes(b"")
    assert partial_md5(p) == hashlib.md5().hexdigest()
    p.write_bytes(b"x" * 1024)  # offset 1024 is at EOF: stop
    assert partial_md5(p) == hashlib.md5(b"x" * 1024).hexdigest()
    big = b"y" * 5000
    p.write_bytes(big)
    assert partial_md5(p) == hashlib.md5(big[0:1024] + big[1024:2048] + big[4096:5000]).hexdigest()
    assert partial_md5(p) == partial_md5(p).lower()


def test_scan_fills_kosync_id_for_epubs_and_mobis_only(cfg):
    d = cfg.documents
    make_epub(d / "a.epub", title="A", creators=["X"])
    (d / "b.pdf").write_bytes(b"%PDF b")
    (d / "c.mobi").write_bytes(b"mobi")
    (d / "d.azw3").write_bytes(b"azw3")
    conn = db.open_db(cfg)
    scan(cfg, conn)
    got = {r["path"]: r["kosync_id"] for r in conn.execute("select path, kosync_id from books")}
    assert got["a.epub"] == partial_md5(d / "a.epub") and got["c.mobi"] == partial_md5(d / "c.mobi")
    assert got["b.pdf"] is None and got["d.azw3"] is None


def test_scan_recomputes_when_epub_changes_and_backfills(cfg):
    d = cfg.documents
    make_epub(d / "a.epub", title="A", creators=["X"])
    conn = db.open_db(cfg)
    scan(cfg, conn)
    conn.execute("update books set kosync_id = null")
    conn.commit()
    scan(cfg, conn)
    assert conn.execute("select kosync_id from books").fetchone()[0] == partial_md5(d / "a.epub")
    make_epub(d / "a.epub", title="A changed", creators=["X"])
    os.utime(d / "a.epub", (1, 1))
    scan(cfg, conn)
    assert conn.execute("select kosync_id from books").fetchone()[0] == partial_md5(d / "a.epub")


def test_open_db_migrates_v1_keeping_rows(cfg):
    conn = db.open_db(cfg)
    conn.execute("insert into books(path, content_id, dir, filename, ext) values ('x.epub','c','','x.epub','epub')")
    conn.execute("alter table books drop column kosync_id")
    db.set_meta(conn, "schema_version", "1")
    conn.commit()
    conn.close()
    conn = db.open_db(cfg)
    assert db.get_meta(conn, "schema_version") == str(db.SCHEMA_VERSION)
    assert conn.execute("select path, kosync_id from books").fetchall()[0][0] == "x.epub"


def test_open_db_migration_survives_a_column_that_is_already_there(cfg):
    conn = db.open_db(cfg)
    db.set_meta(conn, "schema_version", "1")  # killed between alter and set_meta
    conn.commit()
    conn.close()
    conn = db.open_db(cfg)
    assert db.get_meta(conn, "schema_version") == str(db.SCHEMA_VERSION)
    assert conn.execute("select count(*) from pragma_table_info('books') where name = 'kosync_id'").fetchone()[0] == 1
