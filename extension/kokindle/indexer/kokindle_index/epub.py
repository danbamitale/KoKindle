"""EPUB 2/3 reader for conversion: metadata, spine, manifest, TOC, cover. Paths are zip member names."""
import posixpath
import re
import xml.etree.ElementTree as ET
import zipfile
from html.parser import HTMLParser
from urllib.parse import unquote, urlsplit

from .config import IndexerError
from .meta_sources import _NS_CONTAINER, _NS_DC, _local

# Font obfuscation (IDPF, Adobe) is not DRM: the text is readable.
# Whole-label match (fullmatch): "Covered in Ash" or "Title Fight" are chapters, not front matter.
_FRONT_MATTER = re.compile(
    r"(cover( page| image)?|title( page)?|half[- ]title( page)?|copyright( page)?|(table of )?contents|"
    r"dedication|epigraph|front ?matter|acknowledge?ments?|(also|other books|books) by\b.*|"
    r"by the same author\b.*|about the (author|publisher)s?\b.*|praise( for\b.*)?)\s*", re.I)
_ZIP_READABLE = {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED, zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA}
_FONT_OBFUSCATION = {"http://www.idpf.org/2008/embedding", "http://ns.adobe.com/pdf/enc#RC"}


def zip_readable(info: zipfile.ZipInfo) -> bool:
    return not info.flag_bits & 0x1 and info.compress_type in _ZIP_READABLE


def unreadable_member(member: str) -> IndexerError:
    return IndexerError(f"not a readable book file: {member} is encrypted or uses an unsupported compression")


class Epub:
    def __init__(self, z: zipfile.ZipFile):
        self._z = z
        self._names = set(z.namelist())
        self.obfuscated: dict[str, str] = {}  # font member -> obfuscation algorithm (encryption.xml)
        self._check_drm()
        try:
            container = ET.fromstring(z.read("META-INF/container.xml"))
            rootfile = container.find(f".//{_NS_CONTAINER}rootfile")
            self.opf_path = rootfile.get("full-path", "")
            pkg = ET.fromstring(z.read(self.opf_path))
        except (KeyError, AttributeError, ET.ParseError) as e:
            raise IndexerError(f"not a readable EPUB: {e}") from e
        base = posixpath.dirname(self.opf_path)
        part = {_local(e.tag): e for e in pkg}
        meta = part.get("metadata")
        meta = meta if meta is not None else ET.Element("metadata")
        self.title = (meta.findtext(f"{_NS_DC}title") or "").strip()
        self.authors = [c.text.strip() for c in meta.findall(f"{_NS_DC}creator") if (c.text or "").strip()]
        self.language = (meta.findtext(f"{_NS_DC}language") or "en").strip() or "en"
        uid_id = pkg.get("unique-identifier")
        # As written: the IDPF font key strips whitespace itself.
        self.uid = next((e.text or "" for e in meta.findall(f"{_NS_DC}identifier")
                         if uid_id and e.get("id") == uid_id), "")
        # Every dc:identifier, the unique one first: some producers key the font on another (UUID) one.
        self.identifiers = list(dict.fromkeys(
            [self.uid, *(e.text or "" for e in meta.findall(f"{_NS_DC}identifier"))]))

        self._items = {}  # id -> (member, media_type, properties)
        self._types = {}  # member -> media_type
        manifest = part.get("manifest")
        for e in (manifest if manifest is not None else []):
            if _local(e.tag) != "item" or not e.get("href"):
                continue
            member = posixpath.normpath(posixpath.join(base, unquote(e.get("href"))))
            self._items[e.get("id")] = (member, e.get("media-type", ""), (e.get("properties") or "").split())
            self._types[member] = e.get("media-type", "")

        spine = part.get("spine")
        spine = spine if spine is not None else ET.Element("spine")
        refs = [(self._items[r.get("idref")][0], r.get("linear", "yes") != "no") for r in spine
                if _local(r.tag) == "itemref" and r.get("idref") in self._items
                and self._items[r.get("idref")][0] in self._names]
        # CRe counts every itemref, so DocFragment[N] needs the OPF position, not the position in self.spine.
        self.spine_numbers: dict[str, int] = {}
        for n, r in enumerate((r for r in spine if _local(r.tag) == "itemref"), 1):
            item = self._items.get(r.get("idref"))
            if item:
                self.spine_numbers.setdefault(item[0], n)
        # Non-linear items (notes, answers) follow the main text so links into them resolve;
        # image-only ones (cover pages) are left out.
        self.spine = [m for m, linear in refs if linear] + \
                     [m for m, linear in refs if not linear and not self._image_only(m)]

        named = {e.get("name"): e.get("content") for e in meta if _local(e.tag) == "meta" and e.get("name")}
        cover = next((m for m, _, props in self._items.values() if "cover-image" in props), None)
        if cover is None and named.get("cover") in self._items:
            cover = self._items[named["cover"]][0]
        self.cover = cover if cover in self._names and self.media_type(cover).startswith("image/") else None

        nav = next((m for m, _, props in self._items.values() if "nav" in props), None)
        ncx = self._items.get(spine.get("toc") or "", (None,))[0]
        if ncx is None:
            ncx = next((m for m, t, _ in self._items.values() if t == "application/x-dtbncx+xml"), None)
        landmarks = []
        self.toc = []
        if nav in self._names:
            self.toc, landmarks = self._nav(nav)
        if not self.toc and ncx in self._names:
            self.toc = self._ncx_toc(ncx)
        self.start = self._start(part.get("guide"), base, landmarks)

    def _start(self, guide, base: str, landmarks: list) -> tuple[str, str] | None:
        """Where reading begins: OPF guide 'text', then EPUB3 landmarks 'bodymatter',
        then the first TOC entry that is not front matter, then the first spine item."""
        for ref in (guide if guide is not None else []):
            if _local(ref.tag) == "reference" and (ref.get("type") or "").lower() in ("text", "start"):
                target = self.resolve(self.opf_path, ref.get("href") or "")
                if target and target[0] in self._names:
                    return target
        for kind, member, frag in landmarks:
            if kind == "bodymatter" and member in self._names:
                return member, frag
        for label, _, member, frag in self.toc:
            if not _FRONT_MATTER.fullmatch(label.strip()) and member in self._names:
                return member, frag
        return (self.spine[0], "") if self.spine else None

    def _image_only(self, member: str) -> bool:
        text = re.sub(rb"<[^>]+>|\s|&nbsp;", b"", re.sub(rb"(?is)<head.*?</head>", b"", self.read(member)))
        return len(text) < 20 and re.search(rb"<(img|image)\b", self.read(member)) is not None

    def _check_drm(self) -> None:
        if "META-INF/encryption.xml" not in self._names:
            return
        try:
            root = ET.fromstring(self._z.read("META-INF/encryption.xml"))
        except ET.ParseError as e:
            raise IndexerError("DRM-protected EPUB (unreadable encryption.xml)") from e
        algos = {e.get("Algorithm") for e in root.iter() if _local(e.tag) == "EncryptionMethod"}
        if algos - _FONT_OBFUSCATION:
            raise IndexerError("DRM-protected EPUB")
        if "META-INF/rights.xml" in self._names:
            raise IndexerError("DRM-protected EPUB")
        for data in (e for e in root.iter() if _local(e.tag) == "EncryptedData"):
            method = next((e.get("Algorithm") for e in data.iter() if _local(e.tag) == "EncryptionMethod"), None)
            ref = next((e.get("URI") for e in data.iter() if _local(e.tag) == "CipherReference"), None)
            if method and ref:  # URIs are relative to the container root
                self.obfuscated[posixpath.normpath(unquote(ref))] = method

    def read(self, member: str) -> bytes:
        """KeyError for a missing member. An unreadable one fails the book for both formats alike, not as
        zipfile's RuntimeError / NotImplementedError, which the KF8 path would take for a builder bug."""
        if member in self._names and not self.readable(member):
            raise unreadable_member(member)
        return self._z.read(member)

    def size(self, member: str) -> int:
        return self._z.getinfo(member).file_size

    def exists(self, member: str) -> bool:
        return member in self._names

    def readable(self, member: str) -> bool:
        """Whether the member exists and zipfile can read it: not encrypted, a supported compression method
        (reading a deflate64 or password-protected member raises NotImplementedError / RuntimeError)."""
        if member not in self._names:
            return False
        return zip_readable(self._z.getinfo(member))

    def media_type(self, member: str) -> str:
        return self._types.get(member, "")

    def resolve(self, from_member: str, href: str) -> tuple[str, str] | None:
        """In-book target of an href as (member, fragment); None for external links."""
        u = urlsplit(href)
        if u.scheme or u.netloc:
            return None
        if not u.path:
            return from_member, unquote(u.fragment)
        member = posixpath.normpath(posixpath.join(posixpath.dirname(from_member), unquote(u.path)))
        return member, unquote(u.fragment)

    def _ncx_toc(self, member: str) -> list:
        try:
            root = ET.fromstring(self.read(member))
        except ET.ParseError:
            return []
        out = []

        def walk(el, depth):
            for p in el:
                if _local(p.tag) != "navPoint":
                    continue
                label = next((t.text for t in p.iter() if _local(t.tag) == "text"), "") or ""
                content = next((c for c in p if _local(c.tag) == "content"), None)
                target = self.resolve(member, content.get("src", "")) if content is not None else None
                if target and label.strip():
                    out.append((label.strip(), depth, *target))
                walk(p, depth + 1)

        nav_map = next((e for e in root if _local(e.tag) == "navMap"), None)
        if nav_map is not None:
            walk(nav_map, 0)
        return out

    def _nav(self, member: str) -> tuple[list, list]:
        parser = _NavParser()
        parser.feed(self.read(member).decode("utf-8", "replace"))
        toc = []
        for label, depth, href in parser.entries:
            target = self.resolve(member, href)
            if target and label:
                toc.append((label, depth, *target))
        landmarks = [(kind, *t) for kind, href in parser.landmarks if (t := self.resolve(member, href))]
        return toc, landmarks

    def close(self) -> None:
        self._z.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class _NavParser(HTMLParser):
    """Collects (label, depth, href) from <nav epub:type="toc"> and (type, href) from landmarks."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.entries, self._in_toc, self._nav_depth, self._ol = [], False, 0, 0
        self.landmarks, self._in_landmarks = [], False
        self._href, self._text = None, []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "nav":
            self._nav_depth += 1
            kinds = (a.get("epub:type") or "").split()
            if "toc" in kinds and not self.entries:
                self._in_toc = True
            self._in_landmarks = "landmarks" in kinds
        elif self._in_landmarks and tag == "a" and a.get("href"):
            for kind in (a.get("epub:type") or "").split():
                self.landmarks.append((kind, a["href"]))
        elif self._in_toc and tag == "ol":
            self._ol += 1
        elif self._in_toc and tag == "a":
            self._href, self._text = a.get("href") or "", []

    def handle_endtag(self, tag):
        if tag == "nav":
            self._nav_depth -= 1
            self._in_toc = self._in_landmarks = False
        elif self._in_toc and tag == "ol":
            self._ol -= 1
        elif self._in_toc and tag == "a" and self._href is not None:
            self.entries.append((" ".join("".join(self._text).split()), max(0, self._ol - 1), self._href))
            self._href = None

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)


def open_epub(path) -> Epub:
    try:
        z = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as e:
        raise IndexerError(f"not a readable EPUB: {e}") from e
    try:
        return Epub(z)
    except BaseException:
        z.close()
        raise
