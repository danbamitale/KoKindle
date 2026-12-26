import json
import os
import re
import sqlite3
import struct
import zipfile
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree as ET

from .config import COVER_MAX_BYTES
from .meta_names import split_authors

# --- KOReader metadata.<ext>.lua -------------------------------------------------

_TOKEN = re.compile(r"""
    \s+ | --[^\n]* |
    (?P<str>"(?:[^"\\]|\\.)*") |
    (?P<num>-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?) |
    (?P<name>[A-Za-z_]\w*) |
    (?P<punct>[{}\[\]=,;])
""", re.X | re.S)
_ESC = {"n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b", "f": "\f", "v": "\v",
        "\\": "\\", '"': '"', "'": "'", "\n": "\n"}


class LuaError(ValueError):
    pass


def _unescape(s: str) -> str:
    out, i = [], 0
    while i < len(s):
        c = s[i]
        if c != "\\":
            out.append(c)
            i += 1
            continue
        nxt = s[i + 1]
        if nxt.isdigit():
            m = re.match(r"\d{1,3}", s[i + 1:])
            out.append(chr(int(m.group())))
            i += 1 + len(m.group())
        else:
            out.append(_ESC.get(nxt, nxt))
            i += 2
    # Lua strings are bytes; KOReader writes UTF-8, so \ddd escapes are byte values.
    raw = "".join(out)
    try:
        return raw.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return raw


def _tokens(src: str):
    pos = 0
    while pos < len(src):
        m = _TOKEN.match(src, pos)
        if not m:
            raise LuaError(f"bad token at {pos}")
        pos = m.end()
        kind = m.lastgroup
        if kind:
            yield kind, m.group(kind)


def parse_lua(src: str):
    toks = list(_tokens(src))
    i = 0

    def peek():
        return toks[i] if i < len(toks) else (None, None)

    def take(value=None):
        nonlocal i
        if i >= len(toks) or (value is not None and toks[i][1] != value):
            raise LuaError(f"expected {value!r}")
        i += 1
        return toks[i - 1]

    def value():
        kind, v = take()
        if kind == "str":
            return _unescape(v[1:-1])
        if kind == "num":
            f = float(v)
            return int(f) if re.fullmatch(r"-?\d+", v) else f
        if kind == "name" and v in ("true", "false", "nil"):
            return {"true": True, "false": False, "nil": None}[v]
        if v == "{":
            return table()
        raise LuaError(f"unexpected {v!r}")

    def table():
        out, n = {}, 1
        while peek()[1] != "}":
            kind, v = peek()
            if v == "[":
                take("[")
                key = value()
                take("]")
                take("=")
                out[key] = value()
            elif kind == "name" and i + 1 < len(toks) and toks[i + 1][1] == "=":
                take()
                take("=")
                out[v] = value()
            else:
                out[n] = value()
                n += 1
            if peek()[1] in (",", ";"):
                take()
        take("}")
        return out

    if peek()[1] == "return":
        take()
    result = value()
    if i != len(toks):
        raise LuaError("trailing tokens")
    return result


_STATUS = {"complete": "finished", "reading": "reading", "on hold": "reading", "abandoned": "reading"}


def read_koreader(book: Path) -> dict:
    sdr = book.with_name(book.stem + ".sdr")
    lua = sdr / f"metadata{book.suffix.lower()}.lua"
    if not lua.is_file():
        return {}
    try:
        data = parse_lua(lua.read_text(encoding="utf-8", errors="replace"))
    except (LuaError, OSError, RecursionError):
        return {}
    if not isinstance(data, dict):
        return {}
    out: dict = {}
    props = data.get("doc_props") if isinstance(data.get("doc_props"), dict) else {}
    if isinstance(props.get("title"), str) and props["title"].strip():
        out["title"] = props["title"].strip()
    if isinstance(props.get("authors"), str):
        authors = split_authors(props["authors"].split("\n"))
        if authors:
            out["authors"] = authors
    if isinstance(props.get("series"), str) and props["series"].strip():
        out["series"] = props["series"].strip()
    if isinstance(props.get("series_index"), (int, float)):
        out["series_index"] = props["series_index"]
    pct = data.get("percent_finished")
    if isinstance(pct, (int, float)):
        out["progress"] = float(pct)
    summary = data.get("summary") if isinstance(data.get("summary"), dict) else {}
    state = _STATUS.get(summary.get("status"))
    if state is None and out.get("progress", 0) > 0:
        state = "reading"
    if state:
        out["read_state"] = state
    return out


# --- EPUB OPF ---------------------------------------------------------------------

_NS_CONTAINER = "{urn:oasis:names:tc:opendocument:xmlns:container}"
_NS_DC = "{http://purl.org/dc/elements/1.1/}"


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def read_opf(book: Path) -> dict:
    try:
        with zipfile.ZipFile(book) as z:
            container = ET.fromstring(z.read("META-INF/container.xml"))
            rootfile = container.find(f".//{_NS_CONTAINER}rootfile")
            if rootfile is None:
                return {}
            opf_path = rootfile.get("full-path", "")
            pkg = ET.fromstring(z.read(opf_path))
    except (zipfile.BadZipFile, KeyError, ET.ParseError, OSError, ValueError, RuntimeError):
        return {}
    base = PurePosixPath(opf_path).parent
    meta_el = next((e for e in pkg if _local(e.tag) == "metadata"), None)
    manifest_el = next((e for e in pkg if _local(e.tag) == "manifest"), None)
    out: dict = {}
    if meta_el is None:
        return out
    title = meta_el.find(f"{_NS_DC}title")
    if title is not None and (title.text or "").strip():
        out["title"] = title.text.strip()
    creators = [c.text.strip() for c in meta_el.findall(f"{_NS_DC}creator") if (c.text or "").strip()]
    if creators:
        out["authors"] = split_authors(creators)
    metas = [e for e in meta_el if _local(e.tag) == "meta"]
    named = {e.get("name"): e.get("content") for e in metas if e.get("name")}
    if named.get("calibre:series"):
        out["series"] = named["calibre:series"]
        if named.get("calibre:series_index"):
            out["series_index"] = named["calibre:series_index"]
    else:
        coll = next((e for e in metas if e.get("property") == "belongs-to-collection"), None)
        if coll is not None and (coll.text or "").strip():
            out["series"] = coll.text.strip()
            ref = "#" + (coll.get("id") or "")
            pos = next((e.text for e in metas if e.get("refines") == ref
                        and e.get("property") == "group-position"), None)
            if pos:
                out["series_index"] = pos.strip()
    items = [e for e in manifest_el if _local(e.tag) == "item"] if manifest_el is not None else []
    cover = next((e for e in items if "cover-image" in (e.get("properties") or "").split()), None)
    if cover is None and named.get("cover"):
        cover = next((e for e in items if e.get("id") == named["cover"]), None)
    if cover is not None and cover.get("href"):
        member = str(base / cover.get("href")) if str(base) != "." else cover.get("href")
        out["cover_member"] = member
        out["cover_ext"] = PurePosixPath(member).suffix.lstrip(".").lower() or "jpg"
    return out


def extract_cover(book: Path, member: str, dest: Path) -> bool:
    try:
        with zipfile.ZipFile(book) as z:
            info = z.getinfo(member)
            if info.file_size > COVER_MAX_BYTES:
                return False
            data = z.read(info)
    except (zipfile.BadZipFile, KeyError, OSError, RuntimeError, ValueError):
        return False
    if len(data) > COVER_MAX_BYTES:
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, dest)
    return True


MOBI_EXTS = frozenset({"mobi", "azw", "azw3", "prc"})
_IMAGE_MAGIC = ((b"\xff\xd8\xff", "jpg"), (b"\x89PNG\r\n\x1a\n", "png"), (b"GIF8", "gif"))
_REC0_MAX = 256 * 1024


def _mobi_cover_record(f) -> bytes | None:
    """The cover image record of a non-DRM MOBI/AZW3, reading only the PalmDB table entries and records needed."""
    head = f.read(78)
    if len(head) < 78 or head[60:64] not in (b"BOOK", b"TEXt"):
        return None
    n = struct.unpack(">H", head[76:78])[0]
    if n < 3:
        return None
    f.seek(78)
    first = f.read(16)
    if len(first) < 16:
        return None
    off0, off1 = struct.unpack(">I", first[:4])[0], struct.unpack(">I", first[8:12])[0]
    if not 78 < off0 < off1 or off1 - off0 > _REC0_MAX:
        return None
    f.seek(off0)
    r0 = f.read(off1 - off0)
    if len(r0) < 0xA0 or r0[16:20] != b"MOBI" or struct.unpack(">H", r0[12:14])[0] != 0:
        return None  # not MOBI, or DRM
    hdr_len = struct.unpack(">I", r0[20:24])[0]
    first_image = struct.unpack(">I", r0[0x6C:0x70])[0]
    if hdr_len < 0x70 or first_image >= n or not struct.unpack(">I", r0[0x80:0x84])[0] & 0x40:
        return None
    e = 16 + hdr_len
    if r0[e:e + 4] != b"EXTH":
        return None
    count, p, offsets = struct.unpack(">I", r0[e + 8:e + 12])[0], e + 12, {}
    for _ in range(count):
        if p + 8 > len(r0):
            break
        t, ln = struct.unpack(">II", r0[p:p + 8])
        if ln < 8:
            break
        if t in (201, 202) and ln == 12:
            offsets.setdefault(t, struct.unpack(">I", r0[p + 8:p + 12])[0])
        p += ln
    for t in (201, 202):
        idx = first_image + offsets.get(t, 0xFFFFFFFF)
        if idx >= n:
            continue
        f.seek(78 + 8 * idx)
        ent = f.read(16 if idx + 1 < n else 8)
        start = struct.unpack(">I", ent[:4])[0]
        if len(ent) == 16:
            end = struct.unpack(">I", ent[8:12])[0]
        else:
            end = os.fstat(f.fileno()).st_size
        if not 0 < end - start <= COVER_MAX_BYTES:
            continue
        f.seek(start)
        data = f.read(end - start)
        if any(data.startswith(m) for m, _ in _IMAGE_MAGIC):
            return data
    return None


def extract_mobi_cover(book: Path, dest_stem: Path) -> Path | None:
    """Write a MOBI/AZW3's embedded cover to dest_stem + .jpg/.png/.gif; None if there is none (or DRM)."""
    try:
        with open(book, "rb") as f:
            data = _mobi_cover_record(f)
    except (OSError, struct.error):
        return None
    if data is None:
        return None
    ext = next(e for m, e in _IMAGE_MAGIC if data.startswith(m))
    dest = dest_stem.with_name(dest_stem.name + "." + ext)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, dest)
    return dest


# --- cc.db (read-only) ------------------------------------------------------------

def _credits(raw) -> list[str]:
    try:
        items = json.loads(raw) if raw else []
    except (TypeError, ValueError):
        return []
    names = []
    for c in items if isinstance(items, list) else []:
        name = c.get("name") if isinstance(c, dict) else None
        display = name.get("display") if isinstance(name, dict) else None
        if isinstance(display, str) and display.strip():
            names.append(display.strip())
    return names


class CcIndex:
    def __init__(self, cc_db: Path, documents: str | Path):
        self._rows: dict[str, dict] = {}
        if not Path(cc_db).is_file():
            return
        prefix = str(documents).rstrip("/") + "/"
        try:
            conn = sqlite3.connect(f"file:{cc_db}?mode=ro", uri=True)
            try:
                cur = conn.execute(
                    "select p_uuid, p_location, p_titles_0_nominal, j_credits, p_percentFinished, "
                    "p_lastAccess, p_thumbnail, p_cover from Entries where substr(p_location, 1, ?) = ?",
                    (len(prefix), prefix))
                for uuid, loc, title, creds, pct, access, thumb, cover in cur:
                    self._rows[loc] = {
                        "cc_uuid": uuid,
                        "title": title or None,
                        "authors": _credits(creds),
                        "progress": None if pct in (None, "") else float(pct) / 100.0,
                        "last_access": None if access in (None, "") else int(access),
                        "thumbnail": thumb or cover or None,
                    }
            finally:
                conn.close()
        except sqlite3.Error:
            self._rows = {}

    def get(self, abs_path: str) -> dict | None:
        return self._rows.get(abs_path)
