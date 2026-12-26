import os
import struct

import pytest

from kokindle_index.reader_state import kf8_progress, native_position, read_lpr


def krds(entries):
    """Minimal KRDS-like bytes: header, then FE key + value bytes per entry, then FF."""
    out = bytearray(b'\x00\x00\x00\x00\x00\x1a\xb1\x26\x02' + b'\x00' * 7 + b'\x01\x01\x00\x00\x00' + bytes([len(entries)]))
    for key, value in entries:
        k = key.encode()
        out += b'\xfe\x00' + struct.pack('>H', len(k)) + k + value
    return bytes(out + b'\xff')


def sval(s):
    b = s.encode()
    return b'\x03\x00' + struct.pack('>H', len(b)) + b


# Value shape of 'lpr' seen on the device: 07 02, then the position string, then a long.
LPR = lambda pos: b'\x07\x02' + sval(pos) + b'\x02\x00\x00\x01\xa2\x0b\x46\xcb\x6c'
# Real 'fpr' entry shape, which precedes lpr in the file and must not be mistaken for it.
FPR = sval('999') + b'\x02' + b'\xff' * 8


def azw3(textlen, nrec=3):
    hdr = bytearray(78)
    hdr[76:78] = struct.pack('>H', nrec)
    first = 78 + 8 * nrec + 2
    recs = b''.join(struct.pack('>II', first + i * 16, i) for i in range(nrec))
    rec0 = b'\x00\x01\x00\x00' + struct.pack('>I', textlen) + b'\x00' * 8
    return bytes(hdr) + recs + b'\x00\x00' + rec0 + b'\x00' * 16 * (nrec - 1)


def make(tmp_path, cid='abc-1', textlen=1000, state=None, name='.azw3f'):
    d = tmp_path / 'converted'
    (d / f'{cid}.sdr').mkdir(parents=True, exist_ok=True)
    (d / f'{cid}.azw3').write_bytes(azw3(textlen))
    if state is not None:
        (d / f'{cid}.sdr' / f'{cid}deadbeef{name}').write_bytes(state)
    return d


def test_read_lpr_skips_fpr():
    assert read_lpr(krds([('fpr', FPR), ('book.info.store', b'\x02' + b'\x00' * 8), ('lpr', LPR('233380'))])) == 233380


def test_read_lpr_missing_or_bad():
    assert read_lpr(krds([('fpr', FPR)])) is None
    assert read_lpr(krds([('lpr', LPR('12a4'))])) is None
    assert read_lpr(krds([('lpr', LPR('233380'))])[:-12]) is None
    assert read_lpr(b'') is None


def test_kf8_progress_fraction_and_mtime(tmp_path):
    d = make(tmp_path, textlen=621949, state=krds([('lpr', LPR('14339'))]))
    frac, mtime = kf8_progress(d, 'abc-1')
    assert round(frac * 100, 1) == 2.3
    assert mtime == os.path.getmtime(next((d / 'abc-1.sdr').glob('*.azw3f')))


def test_kf8_progress_mtime_is_not_truncated(tmp_path):
    d = make(tmp_path, state=krds([('lpr', LPR('5'))]))
    st = next((d / 'abc-1.sdr').glob('*.azw3f'))
    os.utime(st, (2_000_000_000.75, 2_000_000_000.75))
    assert kf8_progress(d, 'abc-1')[1] == 2_000_000_000.75


def _times(d, azw3_t, state_t, cid='abc-1'):
    os.utime(d / f'{cid}.azw3', (azw3_t, azw3_t))
    for p in (d / f'{cid}.sdr').iterdir():
        os.utime(p, (state_t, state_t))


def test_kf8_progress_ignores_state_older_than_the_azw3(tmp_path):
    d = make(tmp_path, state=krds([('lpr', LPR('500'))]))
    _times(d, 2_000_000_100, 2_000_000_000)  # rebuilt layout: the old position no longer applies
    assert kf8_progress(d, 'abc-1') is None
    _times(d, 2_000_000_000, 2_000_000_000)  # same time is not older
    assert kf8_progress(d, 'abc-1')[0] == 0.5
    _times(d, 2_000_000_000, 2_000_000_001)
    assert kf8_progress(d, 'abc-1')[0] == 0.5


def test_kf8_progress_ignores_kf8_state_when_mobi6_state_is_newer(tmp_path):
    d = make(tmp_path, state=krds([('lpr', LPR('500'))]))
    mbs = d / 'abc-1.sdr' / 'abc-1.mbs'
    mbs.write_bytes(b'x')
    kf = next((d / 'abc-1.sdr').glob('*.azw3f'))
    os.utime(d / 'abc-1.azw3', (1_000_000_000, 1_000_000_000))
    os.utime(kf, (2_000_000_000, 2_000_000_000))
    os.utime(mbs, (2_000_000_100, 2_000_000_100))
    assert kf8_progress(d, 'abc-1') is None
    os.utime(mbs, (1_999_999_000, 1_999_999_000))
    assert kf8_progress(d, 'abc-1')[0] == 0.5


def test_kf8_progress_capped_at_one(tmp_path):
    d = make(tmp_path, textlen=100, state=krds([('lpr', LPR('150'))]))
    assert kf8_progress(d, 'abc-1')[0] == 1.0


def test_kf8_progress_missing_files(tmp_path):
    assert kf8_progress(make(tmp_path), 'abc-1') is None  # no state file
    d = make(tmp_path, cid='x-2', state=krds([('lpr', LPR('5'))]))
    (d / 'x-2.azw3').unlink()
    assert kf8_progress(d, 'x-2') is None


def test_kf8_progress_newest_state_wins_and_bad_file_ignored(tmp_path):
    d = make(tmp_path, textlen=1000, state=krds([('lpr', LPR('100'))]))
    newer = d / 'abc-1.sdr' / 'abc-1other.azw3f'
    newer.write_bytes(krds([('lpr', LPR('500'))]))
    os.utime(d / 'abc-1.azw3', (1_000_000_000, 1_000_000_000))
    os.utime(newer, (2_000_000_000, 2_000_000_000))
    (d / 'abc-1.sdr' / 'abc-1zzz.azw3r.bad_file').write_bytes(b'junk')
    assert kf8_progress(d, 'abc-1')[0] == 0.5


def test_kf8_progress_malformed_azw3(tmp_path):
    d = make(tmp_path, state=krds([('lpr', LPR('5'))]))
    (d / 'abc-1.azw3').write_bytes(b'short')
    assert kf8_progress(d, 'abc-1') is None


def test_real_device_dump_shape():
    # Tail of a real .azw3f from the device (reader state only, no book content).
    dump = bytes.fromhex('fe0000036670720300000632333333383002ffffffffffffffff02ffffffffffffffff03010301fffe00000f626f6f6b2e696e666f2e73746f72650200000000000000b6043f4d5cac807572a8fffe000012706167652e686973746f72792e73746f72650100000000fffe0000036c707207020300000632333333383002000001a20b46cb6cff')
    assert read_lpr(dump) == 233380
