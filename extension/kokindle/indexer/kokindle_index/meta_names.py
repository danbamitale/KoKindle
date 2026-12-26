import re
from pathlib import PurePosixPath

_ASIN = re.compile(r"_B0[0-9A-Z]{8}$")
_ARTICLE = re.compile(r"^(.*), (The|A|An)$")
_AUTHOR_SEP = re.compile(r"\s*(?:&|;|\band\b)\s*")
_SERIES_NUM = re.compile(r"^(.*?)\s*#\s*(\d+(?:\.\d+)?)\s*$")


def _front_article(title: str) -> str:
    m = _ARTICLE.match(title)
    return f"{m.group(2)} {m.group(1)}" if m else title


def title_author_from_filename(filename: str) -> tuple[str, list[str]]:
    stem = _ASIN.sub("", PurePosixPath(filename).stem)
    title, sep, author = stem.rpartition(" - ")
    if not sep:
        return _front_article(stem.strip()), []
    return _front_article(title.strip()), split_authors(author)


def split_authors(raw: str | list[str]) -> list[str]:
    parts = raw if isinstance(raw, list) else [raw]
    out: list[str] = []
    for p in parts:
        out.extend(a for a in (s.strip() for s in _AUTHOR_SEP.split(p or "")) if a)
    return out


def author_sort_key(name: str) -> str:
    name = name.strip()
    if "," in name:
        return name
    words = name.split()
    return name if len(words) < 2 else f"{words[-1]}, {' '.join(words[:-1])}"


def _to_float(v) -> float | None:
    try:
        return None if v is None or v == "" else float(v)
    except (TypeError, ValueError):
        return None


def parse_series(raw: str | None, index: float | str | None = None) -> tuple[str | None, float | None]:
    raw = (raw or "").strip()
    if not raw:
        return None, None
    m = _SERIES_NUM.match(raw)
    if m and m.group(1):
        return m.group(1), float(m.group(2))
    return raw, _to_float(index)
