import hashlib
from pathlib import Path

HEAD_BYTES = 65536


def content_id(path: Path) -> str:
    with open(path, "rb") as f:
        head = f.read(HEAD_BYTES)
        size = f.seek(0, 2)
    return hashlib.sha1(head).hexdigest() + "-" + str(size)
