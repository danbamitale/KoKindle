"""KOReader's default "binary" document id: md5 over 1 KiB samples at 0 and 1024 << 2i (i = 0..10)."""
import hashlib
from pathlib import Path

_SAMPLE = 1024
_OFFSETS = (0, *(_SAMPLE << (2 * i) for i in range(11)))


def partial_md5(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        size = f.seek(0, 2)
        for off in _OFFSETS:
            if off >= size:
                break
            f.seek(off)
            h.update(f.read(_SAMPLE))
    return h.hexdigest()
