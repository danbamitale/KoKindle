"""Position map of a converted book: KF8 text offset <-> CRe XPointer (the form KOReader and Readest exchange).

One line per element that starts a block, in text order: `offset <TAB> DocFragment n <TAB> path`, where the
XPointer is /body/DocFragment[n]/body/<path>. Written next to the converted book; the file is the same for
the same book.

A sideloaded MOBI has the same file with `form=mobi` in the header (and `n` = 0): its XPointer is KOReader's
/html/body/body/<path>, and `offset` is a byte offset into the book's decoded text (docs/findings/positions-and-sync.md)."""
import bisect
import os
import re
from pathlib import Path

HEADER = "kokindle-posmap 1"
_PREFIX = "/body/DocFragment[{}]/body"
_MOBI_PREFIX = "/html/body/body"
_CHAR_OFFSET = re.compile(r"\.\d+$")
_TEXT = re.compile(r"/text\(\)(?:\[\d+\])?$")


def write(path: Path, entries: list[tuple[int, int, str]], form: str = "epub", **fields) -> None:
    """Atomically replaces `path`. entries: (offset, DocFragment n, path), in text order; n is 0 for form "mobi".
    fields: extra `key=value` header fields of a MOBI map (rules, enc)."""
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    head = HEADER if form == "epub" else " ".join([HEADER, f"form={form}", *(f"{k}={v}" for k, v in fields.items())])
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(head + "\n")
            f.writelines(f"{off}\t{n}\t{p}\n" for off, n, p in entries)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def xpointer(n: int, path: str) -> str:
    return _PREFIX.format(n) + (f"/{path}" if path else "")


def xpointer_mobi(path: str) -> str:
    return _MOBI_PREFIX + (f"/{path}" if path else "")


class PosMap:
    def __init__(self, entries: list[tuple[int, int, str]], form: str = "epub", fields: dict | None = None):
        self.form, self.fields = form, fields or {}
        self.offsets = [e[0] for e in entries]
        self.xpointers = [xpointer_mobi(p) if form == "mobi" else xpointer(n, p) for _, n, p in entries]
        # Keys drop the character offset (KOReader sends .57 where we store .0); `elements` also drops the text step.
        self._exact: dict[str, int] = {}
        self._elements: dict[str, int] = {}
        for off, xp in zip(self.offsets, self.xpointers):
            self._exact.setdefault(_CHAR_OFFSET.sub("", xp), off)
            self._elements.setdefault(_TEXT.sub("", _CHAR_OFFSET.sub("", xp)), off)

    def __len__(self) -> int:
        return len(self.offsets)

    def offset_to_xpointer(self, offset: int) -> str | None:
        """The last entry at or before `offset`; None before the first one."""
        i = bisect.bisect_right(self.offsets, offset) - 1
        return self.xpointers[i] if i >= 0 else None

    def xpointer_to_offset(self, xp: str, text=None) -> int | None:
        """The exact entry, else that of the nearest ancestor element that has one, else None.
        MOBI maps only: `text` (the decoded book, or a function returning it) refines an exact `text().N` hit to the
        byte offset of character N in that text node; it is read only when N > 0."""
        xp = xp.strip()
        key = _CHAR_OFFSET.sub("", xp)
        if key in self._exact:
            off = self._exact[key]
            m = _CHAR_OFFSET.search(xp)
            if self.form == "mobi" and text is not None and m and m[0] != ".0":
                from .mobi_posmap import char_offset
                i = bisect.bisect_right(self.offsets, off)
                body = text() if callable(text) else text
                return char_offset(body, off, self.offsets[i] if i < len(self.offsets) else len(body),
                                   int(m[0][1:]), self.fields.get("enc") == "cp1252")
            return off
        key = _TEXT.sub("", key)
        while key.count("/") > 3:  # keeps /body/DocFragment[n]/body (or /html/body/body): a whole chapter is not a position
            if key in self._elements:
                return self._elements[key]
            key = key.rsplit("/", 1)[0]
        return None


def load(path: Path) -> PosMap:
    """ValueError for a file that is not a position map; OSError when it cannot be read."""
    with open(path, encoding="utf-8") as f:
        head = f.readline().rstrip("\n")
        if head != HEADER and not head.startswith(HEADER + " form="):
            raise ValueError(f"not a position map: {path}")
        fields = dict(w.split("=", 1) for w in head[len(HEADER):].split() if "=" in w)
        form = fields.pop("form", "epub")
        if form not in ("epub", "mobi"):
            raise ValueError(f"unknown position map form: {path}")
        try:
            entries = [(int(a), int(b), c) for a, b, c in (line.rstrip("\n").split("\t", 2) for line in f)]
        except ValueError as e:
            raise ValueError(f"corrupt position map: {path}") from e
    return PosMap(entries, form, fields)
