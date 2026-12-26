import errno
import fcntl
import os
import sqlite3
import time
from contextlib import contextmanager
from typing import Callable

from .config import Config, IndexerError

SCHEMA_VERSION = 2
# Views only (no data change): bumped when _VIEWS changes, so an existing database gets them recreated on open.
VIEWS_VERSION = 2

# Called after a fresh DB is created (e.g. to re-import overrides.json).
after_create: list[Callable[[sqlite3.Connection, Config], None]] = []

_TABLES = """
create table books(
  path text primary key, content_id text not null, dir text not null, filename text not null,
  ext text not null, size int, mtime real, title text, authors text, series text,
  series_index real, meta_source text, readable int, store int, progress real, read_state text,
  cover text, cc_uuid text, cc_access_seen int, sidecar_mtime real, moved int default 0, added_at int, last_opened int,
  kosync_id text);
create index books_content_id on books(content_id);
create index books_dir on books(dir);
create table book_authors(path text not null, author text not null, sort_key text not null, position int not null);
create index book_authors_path on book_authors(path);
create table folders(path text primary key, parent text, name text not null,
  view_mode text default 'mosaic', sort text default 'title');
create table overrides(content_id text primary key, title text, authors_json text, series text,
  series_index real, orphaned_at int);
create table meta(key text primary key, value text);
"""

_KOSYNC_STATE = """
create table if not exists kosync_state(
  path text primary key, last_xpointer text, last_pushed_at int, pending int not null default 0, queued_at int,
  synced_at int, synced_device text, synced_kind text,
  alias text, alias_of text);  -- alias: null = undecided, '' = declined, else the other copy's document; alias_of: our id then
"""

_READEST_HIGHLIGHTS = """
create table if not exists readest_highlights(
  path text not null, item_id text not null, sent_at int not null, primary key(path, item_id));
"""

_READEST_SESSIONS = """
create table if not exists readest_sessions_pending(
  id integer primary key, path text not null, start_time int not null, duration int not null,
  start_bp int not null, end_bp int not null, queued_at int not null);
create table if not exists reading_marks(path text primary key, bp int not null, at int not null);
"""

_VIEWS = """
create view v_books as
select b.path, b.content_id, b.dir, b.filename, b.ext, b.size, b.mtime,
  coalesce(o.title, b.title) as title,
  case when o.authors_json is not null
       then (select group_concat(value, ' & ') from json_each(o.authors_json)) else b.authors end as authors,
  nullif(coalesce(o.series, b.series), '') as series,
  case when o.series is not null then o.series_index else b.series_index end as series_index,
  b.meta_source, b.readable, b.store, b.progress, b.read_state, b.cover, b.cc_uuid,
  b.added_at, b.last_opened,
  (select value from meta where key = 'documents_root') || '/' || b.path as abs_path
from books b left join overrides o on o.content_id = b.content_id;

create view v_folder_items as
select f.parent as folder, 'folder' as kind, f.name, f.path, f.name as title, null as authors,
  null as series, null as series_index, null as readable, 0 as store, null as progress,
  null as read_state, null as cover, null as added_at, null as last_opened,
  (select count(*) from folders c where c.parent = f.path)
    + (select count(*) from books c where c.dir = f.path) as child_count
from folders f where f.path <> '' and not (f.parent = '' and f.name = 'Downloads')
union all
select '' as folder, 'store', 'Kindle Store', 'Downloads/Items01', 'Kindle Store', null, null, null,
  null, 1, null, null, null, null, null,
  (select count(*) from books c where c.dir = 'Downloads/Items01')
where exists (select 1 from folders where path = 'Downloads')
union all
select v.dir, 'book', v.filename, v.path, v.title, v.authors, v.series, v.series_index, v.readable,
  v.store, v.progress, v.read_state, v.cover, v.added_at, v.last_opened, null
from v_books v;

create view v_series as
select series, count(*) as count,
  (select v2.cover from v_books v2 where v2.series = v.series and v2.cover is not null
   order by v2.series_index limit 1) as first_cover
from v_books v where series is not null and series <> '' group by series;

create view v_authors as
select author, min(sort_key) as sort_key, count(distinct path) as count
from book_authors group by author;
"""


def _refresh_views(conn: sqlite3.Connection) -> None:
    # One transaction: a reader never sees a missing view. executescript would commit first, so run the statements singly.
    conn.execute("begin immediate")
    try:
        for name in ("v_authors", "v_series", "v_folder_items", "v_books"):
            conn.execute(f"drop view if exists {name}")
        for statement in _VIEWS.split(";"):
            if statement.strip():
                conn.execute(statement)
        set_meta(conn, "views_version", str(VIEWS_VERSION))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def _create(conn: sqlite3.Connection, cfg: Config) -> None:
    conn.executescript(_TABLES + _KOSYNC_STATE + _VIEWS)
    set_meta(conn, "schema_version", str(SCHEMA_VERSION))
    set_meta(conn, "views_version", str(VIEWS_VERSION))
    conn.execute("insert or ignore into folders(path, parent, name) values ('', null, '')")
    conn.commit()
    from .edits import import_overrides  # here, not at start-up: the indexer starts faster without edits loaded
    import_overrides(conn, cfg)
    for hook in after_create:
        hook(conn, cfg)


def _connect(cfg: Config) -> sqlite3.Connection:
    conn = sqlite3.connect(cfg.db_path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("pragma journal_mode=DELETE")
    return conn


def open_db(cfg: Config) -> sqlite3.Connection:
    cfg.state.mkdir(parents=True, exist_ok=True)
    fresh = not cfg.db_path.exists()
    conn = None
    try:
        conn = _connect(cfg)
        if fresh:
            _create(conn, cfg)
        elif get_meta(conn, "schema_version") == "1":
            # In place, so folder prefs and last_opened survive; the next scan fills kosync_id.
            # Idempotent and under the write lock: a killed or concurrent opener may already have added it.
            conn.execute("begin immediate")
            try:
                if not any(r[1] == "kosync_id" for r in conn.execute("pragma table_info(books)")):
                    conn.execute("alter table books add column kosync_id text")
                set_meta(conn, "schema_version", str(SCHEMA_VERSION))
                conn.commit()
            except BaseException:
                conn.rollback()
                raise
        elif get_meta(conn, "schema_version") != str(SCHEMA_VERSION):
            raise sqlite3.DatabaseError("schema mismatch")
        elif get_meta(conn, "views_version") != str(VIEWS_VERSION):
            _refresh_views(conn)
    except sqlite3.OperationalError:
        # I/O errors and locks are transient; discarding the DB would lose prefs and history.
        if conn is not None:
            conn.close()
        raise
    except sqlite3.DatabaseError:
        if conn is not None:
            conn.close()
        os.replace(cfg.db_path, cfg.db_path.with_name(f"index.db.broken-{int(time.time())}"))
        conn = _connect(cfg)
        _create(conn, cfg)
    if conn.execute("select 1 from sqlite_master where name = 'kosync_state'").fetchone() is None:
        conn.executescript(_KOSYNC_STATE)  # added after schema 2 shipped: no version bump, idempotent
    else:
        have = {r[1] for r in conn.execute("pragma table_info(kosync_state)")}
        for name, kind in (("queued_at", "int"), ("synced_at", "int"), ("synced_device", "text"), ("synced_kind", "text"),
                           ("alias", "text"), ("alias_of", "text")):
            if name not in have:
                conn.execute(f"alter table kosync_state add column {name} {kind}")
    conn.executescript(_READEST_HIGHLIGHTS + _READEST_SESSIONS)  # idempotent, like kosync_state
    set_meta(conn, "documents_root", str(cfg.documents))
    conn.commit()
    return conn


def get_meta(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("select value from meta where key = ?", (key,)).fetchone()
    return None if row is None else row[0]


def set_meta(conn: sqlite3.Connection, key: str, value) -> None:
    conn.execute("insert or replace into meta(key, value) values (?, ?)",
                 (key, None if value is None else str(value)))


def _default_timeout() -> float:
    return float(os.environ.get("KOKINDLE_LOCK_TIMEOUT", "10"))


@contextmanager
def lock(cfg: Config, timeout: float | None = None):
    cfg.state.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + (_default_timeout() if timeout is None else timeout)
    fd = os.open(cfg.state / ".lock", os.O_CREAT | os.O_RDWR, 0o644)
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as e:
                if e.errno not in (errno.EAGAIN, errno.EWOULDBLOCK, errno.EACCES):
                    raise
                if time.monotonic() >= deadline:
                    raise IndexerError("busy, try again") from None
                time.sleep(0.05)
        yield
    finally:
        os.close(fd)
