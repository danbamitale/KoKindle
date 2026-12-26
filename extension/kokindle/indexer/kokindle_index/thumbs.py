"""Covers at display size. Extracted EPUB covers are often ~1400 x 2200 px; a tile shows 288 x 430, so the Kindle would
decode ~25x the pixels on every page turn. JPEGs are reduced by a power of two with the firmware's djpeg/cjpeg (DCT
scaling, cheap), keeping at least TARGET_H px for the largest cover on screen (Book actions, 440 tall)."""
import os
import struct
import subprocess
from pathlib import Path

DJPEG = "/usr/bin/djpeg"
CJPEG = "/usr/bin/cjpeg"
TARGET_H = 480
SHRINK_MIN_BYTES = 100 * 1024  # smaller files are already small or were reduced; skip their header read
_SOF = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}


def _tool(name: str, default: str) -> str:
    return default if os.path.exists(default) else name  # off-device (tests): from PATH


def reduction(height: int | None) -> int:
    """Largest of 8, 4, 2 that keeps at least TARGET_H px, else 1 (leave as is)."""
    if not height:
        return 1
    return next((k for k in (8, 4, 2) if height // k >= TARGET_H), 1)


def jpeg_size(path) -> tuple[int, int] | None:
    """(width, height) from the JPEG frame header; None if not a JPEG or unreadable."""
    try:
        with open(path, "rb") as f:
            data = f.read(256 * 1024)
    except OSError:
        return None
    if data[:2] != b"\xff\xd8":
        return None
    i = 2
    while i + 9 < len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in _SOF:
            h, w = struct.unpack(">HH", data[i + 5:i + 9])
            return w, h
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7 or marker == 0xFF:
            i += 1 if marker == 0xFF else 2
            continue
        i += 2 + struct.unpack(">H", data[i + 2:i + 4])[0]
    return None


def image_size(path) -> tuple[int, int] | None:
    """(width, height) of a JPEG or PNG; None for anything else or unreadable."""
    size = jpeg_size(path)
    if size is not None:
        return size
    try:
        with open(path, "rb") as f:
            head = f.read(24)
    except OSError:
        return None
    if head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR":
        return struct.unpack(">II", head[16:24])
    return None


MIN_COVER_H = 100


def plausible_cover(path) -> bool:
    """False for the stock placeholders cc.db points at (60 x 40): under MIN_COVER_H tall. Landscape and square
    images are real covers (PDFs, comics, decks). An image whose size cannot be read is kept, as before."""
    size = image_size(path)
    return size is None or size[1] >= MIN_COVER_H


def shrink(path) -> bool:
    """Reduce a large JPEG cover in place; True if rewritten. Any failure keeps the original."""
    path = Path(path)
    size = jpeg_size(path)
    k = reduction(size[1] if size else None)
    if k == 1:
        return False
    tmp = path.with_name(path.name + ".tmp")
    try:
        ppm = subprocess.run([_tool("djpeg", DJPEG), "-scale", f"1/{k}", str(path)],
                             capture_output=True, timeout=30, check=True).stdout
        out = subprocess.run([_tool("cjpeg", CJPEG), "-quality", "85", "-optimize"],
                             input=ppm, capture_output=True, timeout=30, check=True).stdout
        if not out:
            return False
        tmp.write_bytes(out)
        os.replace(tmp, path)
        return True
    except (OSError, subprocess.SubprocessError):
        tmp.unlink(missing_ok=True)
        return False


def shrink_covers(folder: Path) -> int:
    """Reduce large covers left from before this change; returns how many were rewritten."""
    n = 0
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return 0
    for e in entries:
        try:
            if e.is_file() and e.stat().st_size >= SHRINK_MIN_BYTES and shrink(e.path):
                n += 1
        except OSError:
            continue
    return n


def remove_orphans(folder: Path, conn) -> int:
    """Delete covers no book uses: not any book's cover path and not named for any book's content id.
    Temporary files (*.tmp, a write in progress) and anything that is not a regular file are left alone."""
    used = {r[0] for r in conn.execute("select cover from books where cover is not null")}
    ids = {r[0] for r in conn.execute("select content_id from books")}
    n = 0
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return 0
    for e in entries:
        if e.name.endswith(".tmp") or e.path in used or e.name.split(".", 1)[0] in ids:
            continue
        try:
            if e.is_file(follow_symlinks=False):
                os.unlink(e.path)
                n += 1
        except OSError:
            continue
    return n
