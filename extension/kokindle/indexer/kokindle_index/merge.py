from dataclasses import dataclass
from pathlib import PurePosixPath

from .meta_names import parse_series, title_author_from_filename

FINISHED_AT = 0.995


@dataclass
class BookMeta:
    title: str
    authors: list[str]
    series: str | None
    series_index: float | None
    progress: float | None
    read_state: str | None
    cover: str | None
    last_access: int | None
    meta_source: str


def _state_from_progress(p: float | None) -> str:
    if not p:
        return "unread"
    return "finished" if p >= FINISHED_AT else "reading"


def merge(rel_path: str, ext: str, cc: dict | None, koreader: dict, opf: dict) -> BookMeta:
    cc = cc or {}
    fn_title, fn_authors = title_author_from_filename(PurePosixPath(rel_path).name)
    sources = (("cc", cc), ("koreader", koreader), ("opf", opf),
               ("filename", {"title": fn_title, "authors": fn_authors}))

    title, meta_source = fn_title, "filename"
    for name, src in sources:
        if src.get("title"):
            title, meta_source = src["title"], name
            break
    authors = next((src["authors"] for _, src in sources if src.get("authors")), [])
    series, series_index = None, None
    for src in (cc, koreader, opf):
        if src.get("series"):
            series, series_index = parse_series(src["series"], src.get("series_index"))
            break

    progress, read_state = None, None
    for src in (cc, koreader):
        if src.get("progress") is not None:
            progress = src["progress"]
            read_state = src.get("read_state")
            break
    if read_state is None:
        read_state = koreader.get("read_state") if progress is None else None
    if read_state is None:
        read_state = _state_from_progress(progress)

    return BookMeta(title=title, authors=list(authors), series=series, series_index=series_index,
                    progress=progress, read_state=read_state, cover=cc.get("thumbnail"),
                    last_access=cc.get("last_access"), meta_source=meta_source)
