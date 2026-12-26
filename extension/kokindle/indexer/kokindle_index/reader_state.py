"""Reading progress of KF8 conversions, from the stock reader's own state.

The reader keeps <cid>.sdr/<cid><suffix>.azw3f next to converted/<cid>.azw3. It is a KRDS
key/value file: an entry is FE, then the key as 00 + u16 length + bytes; a string value is
03 00 + u16 length + bytes. 'lpr' (last position read) holds the position as digits;
position / text length (PalmDOC header of record 0) matches the reader's displayed percent.

A sideloaded MOBI is read in place: its state is <documents>/<stem>.sdr/*.mbs, and its lpr is
`<position>:<position>:<n>:<base64>`; the position is a byte offset into the book's own decoded text.
"""
import os
import re
import struct
from pathlib import Path

from .convert import sdr_state

_LPR = b'\xfe\x00\x00\x03lpr'
_MAX_DIGITS = 12
_NATIVE_MAX = 1024
_NATIVE_VALUE = re.compile(rb"(\d{1,12})(?::|\Z)")


def read_lpr(data: bytes, native: bool = False) -> int | None:
    """native: the value is `<digits>[:...]`, as a stock-reader MOBI state holds it."""
    at = data.find(_LPR)
    if at < 0:
        return None
    i = at + len(_LPR)
    end = data.find(b'\xfe', i)
    end = len(data) if end < 0 else end
    # First string value of the entry: 03 00 len16 digits.
    while True:
        i = data.find(b'\x03\x00', i, end)
        if i < 0 or i + 4 > end:
            return None
        n = struct.unpack('>H', data[i + 2:i + 4])[0]
        raw = data[i + 4:i + 4 + n]
        if native and 0 < n <= _NATIVE_MAX and len(raw) == n:
            m = _NATIVE_VALUE.match(raw)
            return int(m[1]) if m else None
        if 0 < n <= _MAX_DIGITS and len(raw) == n:
            return int(raw) if raw.isdigit() else None
        i += 1


def _text_length(azw3: Path) -> int | None:
    with open(azw3, 'rb') as f:
        head = f.read(86)
        if len(head) < 86 or struct.unpack('>H', head[76:78])[0] < 1:
            return None
        f.seek(struct.unpack('>I', head[78:82])[0] + 4)
        raw = f.read(4)
    if len(raw) < 4:
        return None
    n = struct.unpack('>I', raw)[0]
    return n or None


def native_position(book: Path) -> tuple[int, int, float] | None:
    """(last position read, text length, state file mtime) of a sideloaded MOBI from the newest .mbs in its own
    <stem>.sdr, or None when there is none or either number is unusable."""
    try:
        sdr = book.with_name(book.stem + '.sdr')
        state = max((p for p in sdr.glob('*.mbs') if p.is_file()), key=os.path.getmtime)
        lpr = read_lpr(state.read_bytes(), native=True)
        total = _text_length(book)
        if lpr is None or total is None:
            return None
        return lpr, total, state.stat().st_mtime
    except (OSError, ValueError, struct.error):
        return None


def kf8_position(converted: Path, cid: str) -> tuple[int, int, float] | None:
    """(last position read, text length, state file mtime) or None when there is no usable state.

    State counts only if KF8 is the format the reader last used (convert's sdr_state rule) and the
    .azw3f is not older than the current .azw3: after a rebuild the old lpr belongs to the old layout.
    """
    try:
        sdr = converted / f'{cid}.sdr'
        azw3 = converted / f'{cid}.azw3'
        if sdr_state(sdr) != '.azw3f':
            return None
        state = max((p for p in sdr.glob('*.azw3f') if p.is_file()), key=os.path.getmtime)
        mtime = state.stat().st_mtime
        if mtime < azw3.stat().st_mtime:
            return None
        lpr = read_lpr(state.read_bytes())
        total = _text_length(azw3)
        if lpr is None or total is None:
            return None
        return lpr, total, mtime
    except (OSError, ValueError, struct.error):
        return None


def kf8_progress(converted: Path, cid: str) -> tuple[float, float] | None:
    """(fraction read, state file mtime) or None when there is no usable state (see kf8_position)."""
    got = kf8_position(converted, cid)
    return None if got is None else (min(1.0, got[0] / got[1]), got[2])
