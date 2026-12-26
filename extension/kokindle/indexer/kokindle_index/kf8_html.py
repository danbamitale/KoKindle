"""EPUB spine -> KF8 parts (kf8.Kf8Book). Layouts: docs/findings/kf8-format.md.

Each spine file becomes a skeleton (head, empty `<body aid>`) plus its body content as fragments.
Stylesheets become CSS flows, images `kindle:embed` resources, internal links `kindle:pos`. Links are
written as fixed-width placeholders and patched once every file is built, so offsets never shift.
"""
import hashlib
import re
import uuid
import zipfile
import zlib
from html import escape
from html.parser import HTMLParser
from urllib.parse import urlsplit

from .epub import Epub
from .kf8 import Kf8Book, b32, font_record, pos_linker
from .mobi_html import _VOID, _decode, _image_type, _shows_cover, _strip_at_blocks

# Dropped with their content: KF8 runs no scripts and plays no media; form controls do nothing.
_DROP = {"script", "noscript", "template", "button", "select", "textarea", "object", "iframe",
         "frame", "frameset", "applet", "audio", "video", "canvas", "map"}
# Dropped without their content: books wrap whole chapters in <form>.
_UNWRAP = {"form"}
_DROP_VOID = {"input", "embed", "keygen", "source", "track", "param", "area", "meta", "base", "basefont"}
_AID_TAGS = {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "ul", "ol", "dl", "dt", "dd", "blockquote",
             "table", "thead", "tbody", "tfoot", "tr", "td", "th", "caption", "section", "article", "aside",
             "header", "footer", "nav", "main", "figure", "figcaption", "address", "center", "pre", "hr"}
_KEPT_PREFIXED = {"xml:lang", "xml:space", "xlink:href"}
_EXTERNAL = {"http", "https", "mailto"}
_PLACEHOLDER = "kindle:pos:fid:0000:off:0000000000"
_ATTR = re.compile(r"""([^\s"'>/=]+)(?:\s*=\s*(?:"[^"]*"|'[^']*'|[^\s"'>]*))?""")
_URL = re.compile(r"""url\(\s*(['"]?)([^'")]*?)\1\s*\)""", re.I)
_CSS_DROPPED = {"import", "charset"}
_CSS_NESTED_DROPPED = _CSS_DROPPED | {"font-face"}
_IDPF = "http://www.idpf.org/2008/embedding"
_ADOBE = "http://ns.adobe.com/pdf/enc#RC"
# TrueType/OpenType only: no WOFF on Kindle, and no ttcf collection (never tried on the device).
_FONT_MAGIC = (b"\x00\x01\x00\x00", b"OTTO", b"true")
_FONT_FACE = re.compile(r"@font-face\s*\{([^{}]*)\}", re.I)
_SRC = re.compile(r"(?<![\w-])src\s*:\s*([^;]*);?", re.I)
# Fonts number after every image, which are only all known once every file is parsed.
_FONT_REF = re.compile(rb"\0font:(\d+)\0")
# The KF8 reader skips a page whose only content is <svg><image/></svg> (emulator), so such SVGs
# (the usual cover page) become a plain <img>.
_SVG_IMAGE = re.compile(r"<svg\b[^>]*>\s*(?:<title>[^<]*</title>\s*)?<image\b([^>]*?)/?>\s*(?:</image>\s*)?</svg\s*>",
                        re.I)
_HREF = re.compile(r"""(?:xlink:)?href\s*=\s*(["'])(.*?)\1""", re.I)
_PAGE_IMG_STYLE = "max-width:100%;max-height:100%"
_HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
# Elements that get a position-map entry (docs/findings/positions-and-sync.md).
_BLOCKS = _HEADINGS | {"p", "div", "li", "blockquote", "section", "article", "pre", "table", "figure"}
_LABEL_MAX = 255  # characters; a TOC line is one screen line and a CNCX string must fit a record


def deobfuscate(data: bytes, algorithm: str, uid: str) -> bytes:
    """Undoes EPUB font obfuscation. ValueError for an unknown algorithm or an Adobe uid with no UUID."""
    if algorithm == _IDPF:
        key, n = hashlib.sha1(re.sub(r"[ \t\r\n]", "", uid).encode("utf-8")).digest(), 1040
    elif algorithm == _ADOBE:
        key, n = uuid.UUID(uid.strip()).bytes, 1024
    else:
        raise ValueError(f"unknown font obfuscation {algorithm!r}")
    head = bytes(b ^ key[i % len(key)] for i, b in enumerate(data[:n]))
    return head + memoryview(data)[n:]  # one full copy, not a slice and a join


def _strip_nested(block: str) -> str:
    return _strip_at_blocks(block, drop=lambda n: n in _CSS_NESTED_DROPPED, inner=_strip_nested)


def _keep_attr(name: str) -> bool:
    n = name.lower()
    if n.startswith("on") or n in ("aid", "srcset"):
        return False
    return ":" not in n or n in _KEPT_PREFIXED or n.startswith("xmlns")


def _svg_images(raw: str) -> str:
    def img(m):
        href = _HREF.search(m[1])
        return f'<img src="{href[2]}" alt="" style="{_PAGE_IMG_STYLE}"/>' if href else m[0]
    return _SVG_IMAGE.sub(img, raw)


def _attrs(pairs) -> str:
    return "".join(f' {k}="{escape(v, quote=True)}"' for k, v in pairs)


class _File:
    def __init__(self, member: str | None):
        self.member = member
        self.body = bytearray()
        self.links: list[tuple[int, tuple[str, str]]] = []  # (placeholder offset in body, target)
        self.sheets: list[tuple[str | None, str | None]] = []  # (member, inline css), source order
        self.flows: list[int] = []
        self.title = ""
        self.heading: list[str] | None = None  # text of the first h1-h6, once it closes
        self.marks: list[tuple[int, str]] = []  # (offset in body, XPointer path under DocFragment[n]/body)
        self.html_attrs: list = []
        self.body_attrs: list = []
        self.skeleton = b""

    def write(self, s: str) -> None:
        self.body += s.encode("utf-8")


class _Node:
    """An element of the source DOM, as the CRe XPointer of a reader sees it (dropped elements included)."""
    __slots__ = ("tag", "parent", "index", "counts", "texts", "first", "block_child", "offset")

    def __init__(self, tag: str, parent: "_Node | None", offset: int):
        self.tag, self.parent, self.offset = tag, parent, offset
        self.counts: dict[str, int] = {}  # child tag -> number of children with it
        self.texts = 0  # direct text nodes with something other than whitespace
        self.first: _Node | None = None
        self.block_child = False
        self.index = 0
        if parent is not None:
            parent.counts[tag] = self.index = parent.counts.get(tag, 0) + 1
            if parent.first is None:
                parent.first = self
            if tag in _BLOCKS:
                parent.block_child = True

    def path(self) -> str:
        """Segments below <body>; `[k]` only when the parent has several children of this name."""
        segs, n = [], self
        while n.parent is not None:
            segs.append(f"{n.tag}[{n.index}]" if n.parent.counts[n.tag] > 1 else n.tag)
            n = n.parent
        return "/".join(reversed(segs))


class _Parser(HTMLParser):
    def __init__(self, conv: "_Converter", f: _File):
        super().__init__(convert_charrefs=True)
        self.c, self.f = conv, f
        self.stack: list[tuple[str, str]] = []  # (tag, name as written)
        # Only the opening tag's own nesting counts, so stray tags inside cannot swallow the file.
        self.skip_tag, self.skip = None, 0
        self.in_head = self.in_title = self.in_body = False
        self.style: list[str] = []
        self.heading_tag, self.heading_text = None, []
        self.nodes: list[_Node] = []  # open source elements, <body> first
        self.blocks: list[_Node] = []
        self.root_closed = False
        self.text_open = False  # inside a text run: one DOM text node, however many data calls

    def _open(self, tag: str) -> _Node:
        node = _Node(tag, self.nodes[-1] if self.nodes else None, len(self.f.body))
        if tag in _BLOCKS and self.nodes:
            self.blocks.append(node)
        return node

    def _track_start(self, tag: str, leaf: bool) -> None:
        if not self.nodes:
            if self.root_closed:
                return
            self.nodes.append(_Node("body", None, 0))
        node = self._open(tag)
        if not leaf:
            self.nodes.append(node)

    def _track_end(self, tag: str) -> None:
        for i in range(len(self.nodes) - 1, -1, -1):
            if self.nodes[i].tag == tag:
                del self.nodes[i:]
                self.root_closed = self.root_closed or i == 0
                return

    def _names(self, tag: str) -> tuple[str, dict]:
        """html.parser lowercases names; SVG needs viewBox etc. as written."""
        raw = self.get_starttag_text() or ""
        m = re.match(r"<\s*([^\s/>]+)", raw)
        name = m[1] if m and m[1].lower() == tag else tag
        rest = raw[m.end():] if m else ""
        return name, {a.lower(): a for a in _ATTR.findall(rest)}

    def handle_starttag(self, tag, attrs, selfclosing=False):
        self.text_open = False
        if self.skip:
            if tag == self.skip_tag and not selfclosing:
                self.skip += 1
            return
        f, c = self.f, self.c
        a, seen = [], set()
        for k, v in attrs:  # a repeated attribute: the first wins, as in a browser
            if k not in seen:
                seen.add(k)
                a.append((k, v or ""))
        d = dict(a)
        if tag == "html":
            f.html_attrs = [(k, v) for k, v in a if k in ("lang", "xml:lang", "dir")]
            return
        if tag == "head":
            self.in_head = True
            return
        if tag == "body":
            self.in_head, self.in_body = False, True
            f.body_attrs = [(k, c.clean_css(v, f.member, inline=True) if k == "style" else v)
                            for k, v in a if _keep_attr(k)]
            if d.get("id"):
                c.anchors.setdefault((f.member, d["id"]), 0)
            if not self.nodes and not self.root_closed:
                self.nodes.append(_Node("body", None, 0))
            return
        if tag == "link":
            if "stylesheet" in d.get("rel", "").lower() and d.get("href"):
                target = c.epub.resolve(f.member, d["href"])
                if target and c.epub.exists(target[0]):
                    f.sheets.append((target[0], None))
            return
        # A self-closed skip tag (<script/>, <style/>, <iframe/>...) or <title/> has no end tag: entering skip
        # or title mode would eat the file.
        if tag == "style":
            if not selfclosing:
                self.skip_tag, self.skip, self.style = "style", 1, []
            return
        if self.in_head:
            if tag == "title" and not selfclosing:
                self.in_title = True
            return
        self._track_start(tag, selfclosing or tag in _VOID or tag in _DROP_VOID)
        # Before any drop: a link to a dropped or unwrapped element's id lands where it stood.
        for key in ("id", "name"):
            if d.get(key) and (key == "id" or tag == "a"):
                c.anchors.setdefault((f.member, d[key]), len(f.body))
        if tag in _DROP:
            if not selfclosing:
                self.skip_tag, self.skip = tag, 1
            return
        if tag in _DROP_VOID or tag in _UNWRAP or ":" in tag:
            return
        self.in_body = True
        if f.heading is None and self.heading_tag is None and tag in _HEADINGS and not selfclosing:
            self.heading_tag, self.heading_text = tag, []
        name, case = self._names(tag)
        if tag in ("img", "image") and not any(d.get(k) for k in ("src", "href", "xlink:href")):
            return
        out, link, has_href = [], None, False
        for k, v in a:
            if not _keep_attr(k):
                continue
            if k in ("src", "href", "xlink:href") and tag in ("img", "image"):
                v = c.image(f.member, v)
                if v is None:
                    return
            elif k in ("href", "xlink:href") and tag == "a":  # SVG <a> uses xlink:href
                if has_href:  # one placeholder per element
                    continue
                has_href = True
                target = c.epub.resolve(f.member, v)
                if target is None:
                    if urlsplit(v).scheme.lower() not in _EXTERNAL:
                        continue
                else:
                    link, v = target, _PLACEHOLDER
            elif k == "style":
                v = c.clean_css(v, f.member, inline=True)
            out.append((case.get(k, k), v))
        if tag in _AID_TAGS:
            out.append(("aid", c.aid()))
        start = f"<{name}{_attrs(out)}"
        if link:
            at = start.index(_PLACEHOLDER)
            f.links.append((len(f.body) + len(start[:at].encode("utf-8")), link))
        if tag in _VOID:
            f.write(start + "/>")
        elif selfclosing:
            f.write(f"{start}></{name}>")
        else:
            f.write(start + ">")
            self.stack.append((tag, name))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs, selfclosing=True)

    def handle_endtag(self, tag):
        self.text_open = False
        if self.skip:
            if tag == self.skip_tag:
                self.skip -= 1
                if not self.skip:
                    if tag == "style":
                        self.f.sheets.append((None, "".join(self.style)))
                    else:
                        self._track_end(tag)
            return
        self._track_end(tag)
        if tag == "head":
            self.in_head = False
        elif tag == "title":
            self.in_title = False
        elif tag == self.heading_tag:
            if "".join(self.heading_text).strip():  # an image-only heading does not name the file
                self.f.heading = self.heading_text
            self.heading_tag = None
        if not any(t == tag for t, _ in self.stack):
            return
        while self.stack:
            t, name = self.stack.pop()
            self.f.write(f"</{name}>")
            if t == tag:
                break

    def handle_data(self, data):
        if self.skip:
            if self.skip_tag == "style":
                self.style.append(data)
            return
        if self.in_title:
            self.f.title += data
        elif not self.in_head and (self.in_body or data.strip()):
            self.in_body = True
            if data.strip() and self.nodes and not self.text_open:
                self.nodes[-1].texts += 1
            self.text_open = self.text_open or bool(data.strip())
            self.f.write(escape(data, quote=False))
            if self.heading_tag:
                self.heading_text.append(data)

    def finish(self):
        self.close()
        while self.stack:
            self.f.write(f"</{self.stack.pop()[1]}>")
        self.f.marks = [(n.offset, p) for n, p in map(self._mark, self.blocks) if p is not None]

    @staticmethod
    def _mark(node: _Node) -> tuple[_Node, str | None]:
        """The XPointer path that opens `node`: its first text, else (a heading, or a block of inline content
        only) its first child element, as in `h2/span`. A container of blocks is left to its children."""
        if node.texts:
            return node, node.path() + ("/text().0" if node.texts == 1 else "/text()[1].0")
        if node.first is not None and (node.tag in _HEADINGS or not node.block_child):
            return node, node.first.path()
        return node, None


class _Converter:
    def __init__(self, book: Epub):
        self.epub = book
        self.images: list = []  # (size, read) pairs, kindle:embed order
        self._image_refs: dict[str, str] = {}
        self.fonts: list = []  # (size, read) FONT record pairs
        self._font_of: dict[str, int | None] = {}  # member -> index in fonts, None when unusable
        self.flows: list[bytes] = []  # CSS flows 1..N
        self._flow_of: dict = {}
        self.anchors: dict[tuple[str, str], int] = {}  # (member, id) -> offset in that file's body
        self._aid = 0

    def aid(self) -> str:
        self._aid += 1
        return b32(self._aid)

    def add_image(self, member: str) -> str | None:
        if member not in self._image_refs:
            mime = _image_type(self.epub, member)
            if not mime:
                return None
            # Read while writing (write_kf8), not now: picture books would otherwise sit in memory.
            self.images.append((self.epub.size(member), lambda m=member: self.epub.read(m)))
            self._image_refs[member] = f"kindle:embed:{b32(len(self.images), 4)}?mime={mime}"
        return self._image_refs[member]

    def image(self, from_member: str, src: str) -> str | None:
        target = self.epub.resolve(from_member, src)
        return self.add_image(target[0]) if target else None

    def _font_record(self, member: str) -> bytes | bytearray:
        data = self.epub.read(member)
        if member in self.epub.obfuscated:
            data = self._deobfuscated(data, self.epub.obfuscated[member])
        if data[:4] not in _FONT_MAGIC:
            raise ValueError("not a TrueType/OpenType font")
        return font_record(data)

    def _deobfuscated(self, data: bytes, algorithm: str) -> bytes:
        """Tries the OPF unique identifier, then the other dc:identifiers: the font's own signature says
        which one was the key (checked on the first 4 bytes, so a wrong key costs no full copy)."""
        for ident in self.epub.identifiers:
            try:
                if deobfuscate(data[:4], algorithm, ident)[:4] in _FONT_MAGIC:
                    return deobfuscate(data, algorithm, ident)
            except ValueError:
                continue
        raise ValueError("font obfuscation key not found (unknown algorithm or no matching identifier)")

    def add_font(self, member: str) -> int | None:
        """Index into fonts, or None when the font cannot be read, deobfuscated or used."""
        if member not in self._font_of:
            self._font_of[member] = None
            try:
                # Sized now (compressed size), built again while writing: one font in memory at a time.
                size = len(self._font_record(member)) if self.epub.readable(member) else None
            except (ValueError, KeyError, OSError, EOFError, NotImplementedError, RuntimeError, zlib.error,
                    zipfile.BadZipFile):
                size = None
            if size is not None:
                self.fonts.append((size, lambda m=member: self._font_record(m)))
                self._font_of[member] = len(self.fonts) - 1
        return self._font_of[member]

    def font_face(self, m: re.Match, base: str) -> str:
        """The rule with its `src` declarations (an .eot one often comes first) reduced to the first usable
        font, or "" when there is none."""
        for src in _SRC.finditer(m[1]):
            for u in _URL.finditer(src[1]):
                target = self.epub.resolve(base, u[2].strip())
                k = self.add_font(target[0]) if target else None
                if k is not None:
                    return f"@font-face {{src: url(\0font:{k}\0);{_SRC.sub('', m[1])}}}"
        return ""

    def clean_css(self, text: str, base: str, inline: bool = False) -> str:
        """Drops @import/@charset, points image url()s at resources and @font-face src at fonts. Inside
        @media and the like, and in a style attribute (`inline`), @font-face goes too: no font would be used."""
        def url(m):
            ref = None if m[2].startswith("\0font:") else self.image(base, m[2].strip())
            return f"url({ref})" if ref else m[0]
        text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
        if inline:
            text = _strip_at_blocks(text, drop=lambda n: n in _CSS_NESTED_DROPPED)
        else:
            text = _strip_at_blocks(text, drop=lambda n: n in _CSS_DROPPED, inner=_strip_nested)
            # Fonts first, so a font src that is an image does not register an image resource.
            text = _FONT_FACE.sub(lambda m: self.font_face(m, base), text)
        return _URL.sub(url, text)

    def add_flow(self, f: _File, member: str | None, inline: str | None) -> None:
        key = ("sheet", member) if member else ("inline", f.member, inline)
        if key not in self._flow_of:
            text = _decode(self.epub.read(member)) if member else inline
            self.flows.append(self.clean_css(text, member or f.member).encode("utf-8"))
            self._flow_of[key] = len(self.flows)
        if self._flow_of[key] not in f.flows:
            f.flows.append(self._flow_of[key])

    def skeleton(self, f: _File) -> bytes:
        links = "".join(f'<link rel="stylesheet" type="text/css" href="kindle:flow:{b32(n, 4)}?mime=text/css"/>'
                        for n in f.flows)
        return ('<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml" '
                f'xmlns:xlink="http://www.w3.org/1999/xlink"{_attrs(f.html_attrs)}><head>'
                f"<title>{escape(f.title.strip() or self.epub.title, quote=False)}</title>"
                '<meta http-equiv="Content-Type" content="text/html; charset=utf-8"/>'
                f'{links}</head><body aid="{self.aid()}"{_attrs(f.body_attrs)}></body></html>').encode("utf-8")

    def _posmap(self, files: list[_File]) -> list[tuple[int, int, str]]:
        """(offset in the KF8 text, DocFragment number, path) per mark. Flow 0 is each file's skeleton and
        body in turn, and the body starts at the skeleton's </body> (the offset kindle:pos links use)."""
        out, start = [], 0
        for f in files:
            n = self.epub.spine_numbers.get(f.member) if f.member else None
            if n is not None:
                at = start + f.skeleton.rindex(b"</body>")
                out += [(at + off, n, path) for off, path in f.marks]
            start += len(f.skeleton) + len(f.body)
        return out

    def run(self) -> Kf8Book:
        files = []
        cover = self.add_image(self.epub.cover) if self.epub.cover else None
        # A new book opens at the top, so the cover leads unless the first page already shows it.
        if cover and not _shows_cover(self.epub):
            f = _File(None)
            f.write(f'<div aid="{self.aid()}" style="text-align:center">'
                    f'<img src="{cover}" alt="" style="{_PAGE_IMG_STYLE}"/></div>')
            files.append(f)
        for member in self.epub.spine:
            f = _File(member)
            parser = _Parser(self, f)
            parser.feed(_svg_images(_decode(self.epub.read(member))))
            parser.finish()
            if not f.body:  # a zero-length fragment is untested on the reader
                f.write(f'<div aid="{self.aid()}"></div>')
            # After the body: images number in first-reference order, HTML before CSS.
            for sheet, inline in f.sheets:
                self.add_flow(f, sheet, inline)
            files.append(f)
        for f in files:
            f.skeleton = self.skeleton(f)

        index_of = {f.member: k for k, f in enumerate(files) if f.member}
        first = index_of.get(self.epub.spine[0], 0) if self.epub.spine else 0

        def target(member: str, frag: str) -> tuple[int, int]:
            """(file, offset in file); a missing anchor is its file's start, a non-spine file the first file's."""
            if member not in index_of:
                return first, 0
            k = index_of[member]
            off = self.anchors.get((member, frag)) if frag else None
            if off is None or off >= len(files[k].body):
                return k, 0
            return k, files[k].skeleton.rindex(b"</body>") + off

        css = [_FONT_REF.sub(lambda m: f"kindle:embed:{b32(len(self.images) + int(m[1]) + 1, 4)}".encode(), c)
               for c in self.flows]
        book = Kf8Book(files=[(f.skeleton, _fragments(bytes(f.body))) for f in files], css=css,
                       images=self.images, fonts=self.fonts, title=self.epub.title, authors=self.epub.authors,
                       language=self.epub.language, cover_index=1 if cover else None)
        book.posmap = self._posmap(files)
        pos_link = pos_linker(book)
        for k, f in enumerate(files):
            for at, (member, frag) in f.links:
                f.body[at:at + len(_PLACEHOLDER)] = pos_link(*target(member, frag)).encode()
            book.files[k] = (f.skeleton, _fragments(bytes(f.body)))
        book.ncx = [(label, depth, *target(member, frag))
                    for label, depth, member, frag in _in_spine(self.epub.toc, index_of)]
        if not book.ncx:
            # No usable TOC (none, or every entry outside the spine): one entry per spine file, so Go To works.
            book.ncx = [(_label("".join(f.heading or ())) or f"Chapter {n}", 0, index_of[f.member], 0)
                        for n, f in enumerate((f for f in files if f.member), 1)]
        return book


def _label(text: str) -> str:
    """A TOC label on one line, at most _LABEL_MAX characters."""
    return " ".join(text.split())[:_LABEL_MAX].rstrip()


def _in_spine(toc: list, index_of: dict) -> list:
    """TOC entries whose file is in the book, labels capped. An entry dropped for pointing outside the
    spine takes no depth: its children rise to its level instead of joining an earlier unrelated entry."""
    out, ancestors = [], []  # ancestors: (original depth, kept) of the open entries
    for label, depth, member, frag in toc:
        while ancestors and ancestors[-1][0] >= depth:
            ancestors.pop()
        keep = member in index_of and _label(label) != ""
        if keep:
            out.append((_label(label), sum(k for _, k in ancestors), member, frag))
        ancestors.append((depth, keep))
    return out


def _fragments(body: bytes) -> list[bytes]:
    """Body content split into fragments. One per file for now; every caller handles N, and split
    points must not depend on link targets (placeholders and patched links have equal length)."""
    return [body]


def build(book: Epub) -> Kf8Book:
    """KF8 parts for `book`; `ncx` is (label, depth, file_index, offset_in_file) from the EPUB TOC, or one
    entry per spine file (its first heading, else "Chapter N") when the TOC has no entry in the spine.
    The book must stay open until the images and fonts are read."""
    return _Converter(book).run()
