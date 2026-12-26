import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "extension/kokindle/indexer"))

from kokindle_index.config import Config  # noqa: E402


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    docs, state = tmp_path / "documents", tmp_path / "state"
    docs.mkdir()
    state.mkdir()
    monkeypatch.setenv("KOKINDLE_DOCUMENTS", str(docs))
    monkeypatch.setenv("KOKINDLE_STATE", str(state))
    monkeypatch.setenv("KOKINDLE_CC_DB", str(tmp_path / "cc.db"))
    monkeypatch.setenv("KOKINDLE_ANNOTATIONS", str(tmp_path / "annotations"))
    monkeypatch.setenv("KOKINDLE_SETTINGS", str(tmp_path / "settings" / "kokindle.json"))
    return Config.from_env()


def _lua(v, indent=1):
    pad = "    " * indent
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, str):
        return '"' + v.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'
    items = v.items() if isinstance(v, dict) else enumerate(v, 1)
    body = "".join(
        f"{pad}[{_lua(k) if isinstance(k, str) else k}] = {_lua(x, indent + 1)},\n" for k, x in items)
    return "{\n" + body + "    " * (indent - 1) + "}"


def make_koreader_sdr(book_path, props: dict, percent=None, status=None):
    from pathlib import Path
    book_path = Path(book_path)
    sdr = book_path.with_name(book_path.stem + ".sdr")
    sdr.mkdir(exist_ok=True)
    data = {"doc_props": props, "doc_path": str(book_path)}
    if percent is not None:
        data["percent_finished"] = percent
    if status is not None:
        data["summary"] = {"status": status, "modified": "2026-01-01"}
    ext = book_path.suffix.lstrip(".").lower()
    lua = f"-- {sdr}/metadata.{ext}.lua\nreturn " + _lua(data) + "\n"
    (sdr / f"metadata.{ext}.lua").write_text(lua, encoding="utf-8")
    return sdr


def make_epub(path, *, title, creators, calibre_series=None, series_index=None, collection=None,
              cover_bytes=None, epub3=False):
    import zipfile
    from pathlib import Path
    from xml.sax.saxutils import escape
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    meta = [f"<dc:title>{escape(title)}</dc:title>"]
    meta += [f"<dc:creator>{escape(c)}</dc:creator>" for c in creators]
    manifest = ['<item id="text" href="text.xhtml" media-type="application/xhtml+xml"/>']
    if calibre_series:
        meta.append(f'<meta name="calibre:series" content="{escape(calibre_series)}"/>')
        if series_index is not None:
            meta.append(f'<meta name="calibre:series_index" content="{series_index}"/>')
    if collection:
        meta.append(f'<meta property="belongs-to-collection" id="c1">{escape(collection)}</meta>')
        meta.append('<meta refines="#c1" property="collection-type">series</meta>')
        if series_index is not None:
            meta.append(f'<meta refines="#c1" property="group-position">{series_index}</meta>')
    if cover_bytes is not None:
        if epub3:
            manifest.append('<item id="ci" href="images/cover.jpg" media-type="image/jpeg" properties="cover-image"/>')
        else:
            meta.append('<meta name="cover" content="cover-img"/>')
            manifest.append('<item id="cover-img" href="images/cover.jpg" media-type="image/jpeg"/>')
    opf = (f'<?xml version="1.0" encoding="utf-8"?>\n<package xmlns="http://www.idpf.org/2007/opf" '
           f'version="{"3.0" if epub3 else "2.0"}"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/" '
           f'xmlns:opf="http://www.idpf.org/2007/opf">{"".join(meta)}</metadata>'
           f'<manifest>{"".join(manifest)}</manifest><spine><itemref idref="text"/></spine></package>')
    container = ('<?xml version="1.0"?><container version="1.0" '
                 'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
                 '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
                 '</rootfiles></container>')
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", container)
        z.writestr("OEBPS/content.opf", opf)
        z.writestr("OEBPS/text.xhtml", "<html><body><p>hi</p></body></html>")
        if cover_bytes is not None:
            z.writestr("OEBPS/images/cover.jpg", cover_bytes)
    return path


CC_COLUMNS = ["p_uuid", "p_location", "p_titles_0_nominal", "j_credits", "p_percentFinished",
              "p_lastAccess", "p_thumbnail", "p_cover"]


def make_ccdb(path, rows: list[dict]):
    import sqlite3
    conn = sqlite3.connect(path)
    conn.execute("create table if not exists Entries(" + ", ".join(CC_COLUMNS) + ")")
    conn.execute("delete from Entries")
    for r in rows:
        conn.execute(f"insert into Entries({', '.join(CC_COLUMNS)}) values ({', '.join('?' * len(CC_COLUMNS))})",
                     [r.get(c) for c in CC_COLUMNS])
    conn.commit()
    conn.close()


def credits(*names):
    import json
    return json.dumps([{"name": {"display": n, "collation": n}, "kind": "Author"} for n in names])
