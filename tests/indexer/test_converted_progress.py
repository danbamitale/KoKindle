import json
import os

from conftest import make_epub, make_koreader_sdr
from test_reader_state import LPR, azw3, krds

from kokindle_index import db
from kokindle_index.__main__ import main
from kokindle_index.scan import scan


def _setup(cfg, lpr='500', textlen=1000, state_mtime=1_700_000_000):
    book = cfg.documents / 'Wells' / 'Red.epub'
    make_epub(book, title='All Systems Red', creators=['Martha Wells'])
    conn = db.open_db(cfg)
    scan(cfg, conn)
    cid = conn.execute('select content_id from books').fetchone()[0]
    out = cfg.state / 'converted'
    (out / f'{cid}.sdr').mkdir(parents=True)
    (out / f'{cid}.azw3').write_bytes(azw3(textlen))
    os.utime(out / f'{cid}.azw3', (state_mtime - 100, state_mtime - 100))
    (out / f'{cid}.kf8.version').write_text('8-kf8')
    st = out / f'{cid}.sdr' / f'{cid}abc.azw3f'
    st.write_bytes(krds([('lpr', LPR(lpr))]))
    os.utime(st, (state_mtime, state_mtime))
    return conn, book, st, out / f'{cid}.kf8.version'


def _row(conn):
    return conn.execute('select progress, read_state from books').fetchone()


def test_scan_sets_progress_from_reader_state(cfg):
    conn, _, _, _ = _setup(cfg)
    scan(cfg, conn)
    assert tuple(_row(conn)) == (0.5, 'reading')


def test_finished_threshold(cfg):
    conn, _, _, _ = _setup(cfg, lpr='996')
    scan(cfg, conn)
    assert tuple(_row(conn)) == (0.996, 'finished')


def test_newer_koreader_percent_wins(cfg):
    conn, book, _, _ = _setup(cfg, state_mtime=1_000_000_000)
    make_koreader_sdr(book, {'title': 'All Systems Red'}, percent=0.75)
    scan(cfg, conn)
    assert _row(conn)['progress'] == 0.75


def test_older_koreader_percent_loses(cfg):
    conn, book, _, _ = _setup(cfg, state_mtime=2_000_000_000)
    make_koreader_sdr(book, {'title': 'All Systems Red'}, percent=0.75)
    scan(cfg, conn)
    assert _row(conn)['progress'] == 0.5


def test_malformed_state_does_not_break_scan(cfg):
    conn, _, st, _ = _setup(cfg)
    st.write_bytes(b'\xfe\x00\x00\x03lpr\x03\x00\xff')
    assert scan(cfg, conn)['total'] == 1
    assert _row(conn)['progress'] is None


def test_progress_command_updates_only_changes(cfg, capsys):
    conn, _, _, _ = _setup(cfg)
    conn.close()
    assert main(['progress']) == 0
    assert json.loads(capsys.readouterr().out)['changed'] == 1
    assert main(['progress']) == 0
    assert json.loads(capsys.readouterr().out)['changed'] == 0
    conn = db.open_db(cfg)
    assert tuple(_row(conn)) == (0.5, 'reading')


def test_stale_or_failed_stamp_still_shows_progress_of_the_served_azw3(cfg):
    # convert serves a stale/failed-build .azw3 when the .sdr holds KF8 state; its progress is real.
    conn, _, _, stamp = _setup(cfg)
    for text in ('fail-8-kf8', '6-kf8'):
        stamp.write_text(text)
        scan(cfg, conn)
        assert _row(conn)['progress'] == 0.5
        conn.execute('update books set progress = null, read_state = null')
    stamp.unlink()
    scan(cfg, conn)
    assert _row(conn)['progress'] == 0.5


def test_state_older_than_a_rebuilt_azw3_is_ignored(cfg):
    conn, _, _, _ = _setup(cfg)
    scan(cfg, conn)
    assert _row(conn)['progress'] == 0.5
    cid = conn.execute('select content_id from books').fetchone()[0]
    os.utime(cfg.state / 'converted' / f'{cid}.azw3', (1_700_000_500, 1_700_000_500))
    conn.execute('update books set progress = null, read_state = null')
    scan(cfg, conn)
    assert _row(conn)['progress'] is None


def test_newer_mobi6_state_hides_kf8_progress(cfg):
    conn, _, _, _ = _setup(cfg)
    cid = conn.execute('select content_id from books').fetchone()[0]
    mbs = cfg.state / 'converted' / f'{cid}.sdr' / f'{cid}.mbs'
    mbs.write_bytes(b'x')
    os.utime(mbs, (1_700_000_050, 1_700_000_050))
    scan(cfg, conn)
    assert _row(conn)['progress'] is None


def _same_second(cfg, state_mtime):
    conn, book, st, _ = _setup(cfg)
    make_koreader_sdr(book, {'title': 'All Systems Red'}, percent=0.75)
    lua = next((book.parent / 'Red.sdr').glob('metadata.epub.lua'))
    os.utime(lua, (1_800_000_000.5, 1_800_000_000.5))
    os.utime(st, (state_mtime, state_mtime))
    os.utime(cfg.state / 'converted' / f'{st.parent.name[:-4]}.azw3', (1_800_000_000, 1_800_000_000))
    scan(cfg, conn)
    return _row(conn)['progress']


def test_same_second_state_written_later_wins(cfg):
    assert _same_second(cfg, 1_800_000_000.9) == 0.5


def test_same_second_sidecar_written_later_wins(cfg):
    assert _same_second(cfg, 1_800_000_000.1) == 0.75


def test_kf8_switched_off_ignores_kf8_state(cfg, monkeypatch):
    conn, _, _, _ = _setup(cfg)
    monkeypatch.setenv('KOKINDLE_KF8', '0')
    scan(cfg, conn)
    assert _row(conn)['progress'] is None
