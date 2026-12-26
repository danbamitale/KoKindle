"""Builds small EPUBs for converter tests."""
import shutil
import struct
import subprocess
import zipfile
from pathlib import Path

EBOOK_CONVERT = "/Applications/calibre.app/Contents/MacOS/ebook-convert"
MEDIA_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".ttf": "font/ttf", ".otf": "font/otf"}

CONTAINER = ('<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
             '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
             '</rootfiles></container>')


def xhtml(body: str, head: str = "") -> str:
    return (f'<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml">'
            f"<head>{head}</head><body>{body}</body></html>")


def write_epub(path, chapters: dict[str, str], *, title="Book", creators=("Ann",), language="en",
               nav: str | None = None, ncx: str | None = None, files: dict | None = None,
               cover: str | None = None, encryption: str | None = None, extra_manifest: str = "",
               guide: str = "", identifier: str | None = None, extra_identifiers: tuple = ()) -> Path:
    """chapters: OEBPS-relative href -> xhtml, in spine order (hrefs may contain spaces)."""
    from urllib.parse import quote
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    items, refs = [], []
    for i, href in enumerate(chapters):
        items.append(f'<item id="c{i}" href="{quote(href)}" media-type="application/xhtml+xml"/>')
        refs.append(f'<itemref idref="c{i}"/>')
    meta = [f"<dc:title>{title}</dc:title>", f"<dc:language>{language}</dc:language>"]
    meta += [f"<dc:creator>{c}</dc:creator>" for c in creators]
    if identifier is not None:
        meta.append(f'<dc:identifier id="uid">{identifier}</dc:identifier>')
    meta += [f"<dc:identifier>{i}</dc:identifier>" for i in extra_identifiers]
    if nav is not None:
        items.append('<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>')
    if ncx is not None:
        items.append('<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>')
    for href, _ in (files or {}).items():
        mt = MEDIA_TYPES.get(Path(href).suffix, "text/css")
        extra = ' properties="cover-image"' if href == cover else ""
        items.append(f'<item id="f{abs(hash(href))}" href="{quote(href)}" media-type="{mt}"{extra}/>')
    spine_attr = ' toc="ncx"' if ncx is not None else ""
    opf = ('<?xml version="1.0" encoding="utf-8"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0"'
           + (' unique-identifier="uid"' if identifier is not None else "") + '>'
           '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">' + "".join(meta) + "</metadata>"
           "<manifest>" + "".join(items) + extra_manifest + f"</manifest><spine{spine_attr}>" + "".join(refs) +
           "</spine>" + (f"<guide>{guide}</guide>" if guide else "") + "</package>")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", CONTAINER)
        if encryption is not None:
            z.writestr("META-INF/encryption.xml", encryption)
        z.writestr("OEBPS/content.opf", opf)
        for href, body in chapters.items():
            z.writestr(f"OEBPS/{href}", body)
        if nav is not None:
            z.writestr("OEBPS/nav.xhtml", nav)
        if ncx is not None:
            z.writestr("OEBPS/toc.ncx", ncx)
        for href, data in (files or {}).items():
            z.writestr(f"OEBPS/{href}", data)
    return path


CALIBRE_TIMEOUT = 120


def calibre_run(src, dst, *args: str, exe: str | None = None) -> Path:
    """Runs ebook-convert; a failure or timeout raises RuntimeError carrying the tail of calibre's stderr."""
    exe = exe or EBOOK_CONVERT
    cmd = [exe, str(src), str(dst), *args]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=CALIBRE_TIMEOUT)
    except subprocess.TimeoutExpired as e:
        err = e.stderr.decode(errors="replace") if isinstance(e.stderr, bytes) else (e.stderr or "")
        raise RuntimeError(f"ebook-convert timed out after {CALIBRE_TIMEOUT} s: {err[-2000:]}") from e
    if r.returncode:
        raise RuntimeError(f"ebook-convert failed ({r.returncode}): {r.stderr[-2000:]}")
    return Path(dst)


def calibre_azw3(epub_path, out_path, compress: bool = False) -> Path | None:
    """Test oracle: calibre's KF8 output, uncompressed unless `compress`, without a generated inline ToC."""
    exe = EBOOK_CONVERT if Path(EBOOK_CONVERT).exists() else shutil.which("ebook-convert")
    if not exe:
        return None
    return calibre_run(epub_path, out_path, "--no-inline-toc", *([] if compress else ["--dont-compress"]), exe=exe)


def tiny_jpeg() -> bytes:
    """8x8 grey baseline JPEG: one block, DC diff 0 then EOB, each a 1-bit Huffman code."""
    dqt = b"\xff\xdb\x00\x43\x00" + b"\x01" * 64
    sof = b"\xff\xc0\x00\x0b\x08\x00\x08\x00\x08\x01\x01\x11\x00"
    dht = b"".join(b"\xff\xc4\x00\x14" + bytes([cls]) + b"\x01" + b"\x00" * 15 + b"\x00" for cls in (0x00, 0x10))
    sos = b"\xff\xda\x00\x08\x01\x01\x00\x00\x3f\x00"
    return b"\xff\xd8" + dqt + sof + dht + sos + b"\x3f\xff\xd9"


def unreadable_member(path, member: str, *, method: int | None = None, encrypted: bool = False) -> None:
    """Rewrites a stored member's zip headers to claim another compression method (9 = deflate64, which
    zipfile cannot read) or the encrypted flag, so reading it raises NotImplementedError / RuntimeError."""
    data = bytearray(Path(path).read_bytes())
    name = member.encode()
    for sig, flag_at, method_at in ((b"PK\x03\x04", 6, 8), (b"PK\x01\x02", 8, 10)):
        i = data.find(name, data.find(sig))
        while i >= 0:
            start = data.rfind(sig, 0, i)
            if start >= 0 and start + (30 if sig[2] == 3 else 46) == i:
                if encrypted:
                    struct.pack_into("<H", data, start + flag_at, struct.unpack_from("<H", data, start + flag_at)[0] | 1)
                if method is not None:
                    struct.pack_into("<H", data, start + method_at, method)
                break
            i = data.find(name, i + 1)
        else:
            raise AssertionError(f"{member} not found")
    Path(path).write_bytes(bytes(data))
