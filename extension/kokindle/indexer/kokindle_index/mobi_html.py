"""Flattens an EPUB spine into one MOBI6 HTML document.

MOBI6 renders a small HTML subset: links are byte offsets (`filepos`), images are record
indices (`recindex`), chapters are split with `<mbp:pagebreak/>`. Styling survives only as
b/i/u tags and `align`, derived from simple CSS rules (class, tag.class, tag) and style attributes.
"""
import posixpath
import re
from html import escape
from html.parser import HTMLParser

from .epub import Epub

IMAGE_TYPES = {"image/jpeg", "image/png", "image/gif"}
_IMAGE_EXTS = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif"}

# epub tag -> emitted tag; absent tags are unwrapped (children kept).
_TAGS = {t: t for t in ("p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "b", "i", "u", "s", "sup", "sub",
                        "small", "big", "blockquote", "ul", "ol", "li", "dl", "dt", "dd", "table", "tr",
                        "td", "th", "pre", "code", "tt", "strike")}
_TAGS.update({"strong": "b", "em": "i", "cite": "i", "var": "i", "dfn": "i", "del": "s", "ins": "u",
              "section": "div", "article": "div", "header": "div", "footer": "div", "aside": "div",
              "main": "div", "figure": "div", "figcaption": "div", "nav": "div", "caption": "div",
              "address": "div", "center": "div"})
_BLOCKS = {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "li", "dt", "dd", "td", "th", "pre"}
_VOID = {"br", "hr", "img", "image", "meta", "link", "input", "col", "wbr", "source", "area", "base",
         "param", "track", "embed", "keygen"}
_SKIP = {"script", "style", "head", "title", "noscript", "template", "object", "iframe", "audio", "video"}
_PLACEHOLDER = b"@@@@@@@@@@"


class _Out:
    """Byte buffer that tracks offsets and patches 10-digit filepos placeholders at the end."""

    def __init__(self):
        self.chunks, self.size, self.links = [], 0, []  # links: (offset of placeholder, target key)

    def write(self, s: str) -> None:
        b = s.encode("utf-8")
        self.chunks.append(b)
        self.size += len(b)

    def link(self, prefix: str, key, suffix: str) -> None:
        self.write(prefix)
        self.links.append((self.size, key))
        self.chunks.append(_PLACEHOLDER)
        self.size += len(_PLACEHOLDER)
        self.write(suffix)

    def finish(self, anchors: dict, fallback) -> bytes:
        data = bytearray(b"".join(self.chunks))
        for off, key in self.links:
            pos = anchors.get(key)
            if pos is None:
                pos = anchors.get((key[0], ""), fallback)
            data[off:off + 10] = b"%010d" % pos
        return bytes(data)


def _strip_at_blocks(text: str, drop=lambda name: True, inner=None) -> str:
    """Drops at-rules whose name passes `drop` (default all: MOBI has no media queries), with their
    balanced-brace block or up to `;` (@import, @charset). `inner` rewrites the body of a kept block."""
    out, i = [], 0
    while (at := text.find("@", i)) >= 0:
        brace, semi = text.find("{", at), text.find(";", at)
        if brace < 0 or (0 <= semi < brace):  # @import ...; / @charset ...;
            j = (semi + 1) if semi >= 0 else len(text)
        else:
            depth, j = 0, brace
            while j < len(text):
                depth += {"{": 1, "}": -1}.get(text[j], 0)
                j += 1
                if depth == 0:
                    break
        name = re.match(r"@([\w-]*)", text[at:])[1].lower()
        if drop(name):
            out.append(text[i:at])
        elif inner and brace >= 0 and not 0 <= semi < brace and text[j - 1] == "}":
            out.append(text[i:brace + 1] + inner(text[brace + 1:j - 1]) + "}")
        else:
            out.append(text[i:j])
        i = j
    out.append(text[i:])
    return "".join(out)


def _parse_css(text: str) -> list[tuple[str, str, dict]]:
    """Simple rules only: (tag or '', class or '', declarations). Others are ignored."""
    rules = []
    text = _strip_at_blocks(re.sub(r"/\*.*?\*/", "", text, flags=re.S))
    for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", text):
        decls = _decls(body)
        if not decls:
            continue
        for sel in selectors.split(","):
            m = re.fullmatch(r"\s*([a-zA-Z0-9]*)(?:\.([\w-]+))?\s*", sel)
            if m and (m.group(1) or m.group(2)):
                rules.append((m.group(1).lower(), m.group(2) or "", decls))
    return rules


class _Rules:
    """Rules indexed by class and by tag, applied in source order."""

    def __init__(self, rules: list):
        self.by_class: dict[str, list] = {}
        self.by_tag: dict[str, list] = {}
        for order, (tag, cls, decls) in enumerate(rules):
            entry = (order, tag, decls)
            (self.by_class.setdefault(cls, []) if cls else self.by_tag.setdefault(tag, [])).append(entry)

    def match(self, tag: str, classes: list[str]) -> dict:
        found = list(self.by_tag.get(tag, ()))
        for c in classes:
            found += [e for e in self.by_class.get(c, ()) if not e[1] or e[1] == tag]
        decls = {}
        for _, _, d in sorted(found, key=lambda e: e[0]):
            decls.update(d)
        return decls


def _decls(body: str) -> dict:
    out = {}
    for part in body.split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            k, v = k.strip().lower(), v.strip().lower().replace("!important", "").strip()
            if k in ("font-weight", "font-style", "text-align", "text-decoration", "font-variant"):
                out[k] = v
    return out


def _style_of(decls: dict) -> tuple[list[str], str | None]:
    wraps = []
    w = decls.get("font-weight", "")
    if w in ("bold", "bolder") or (w.isdigit() and int(w) >= 600):
        wraps.append("b")
    if decls.get("font-style") in ("italic", "oblique"):
        wraps.append("i")
    if "underline" in decls.get("text-decoration", ""):
        wraps.append("u")
    align = decls.get("text-align")
    return wraps, align if align in ("center", "right", "justify", "left") else None


class _DocParser(HTMLParser):
    def __init__(self, conv: "_Converter", member: str, css_rules: list):
        super().__init__(convert_charrefs=True)
        self.c, self.member, self.rules = conv, member, css_rules
        self.stack = []  # (source tag, closing html)
        # Skipped region: only the opening tag's own nesting counts, so stray or unclosed
        # tags inside (e.g. <noscript><p>x</noscript>) cannot leak and swallow the chapter.
        self.skip_tag, self.skip = None, 0
        self.in_svg = 0

    def _decls_for(self, tag: str, attrs: dict) -> dict:
        decls = self.rules.match(tag, (attrs.get("class") or "").split())
        if attrs.get("style"):
            decls.update(_decls(attrs["style"]))
        return decls

    def handle_starttag(self, tag, attrs_list):
        tag = tag.lower()
        attrs = {k.lower(): (v or "") for k, v in attrs_list}
        if self.skip:
            if tag == self.skip_tag:
                self.skip += 1
            return
        if tag in _SKIP:
            self.skip_tag, self.skip = tag, 1
            return
        if tag == "svg":
            self.in_svg += 1
        out = self.c.out
        for key in ("id", "name"):
            if attrs.get(key) and (key == "id" or tag == "a"):
                self.c.anchors.setdefault((self.member, attrs[key]), out.size)
        if tag in ("img", "image"):
            src = attrs.get("src") or attrs.get("xlink:href") or attrs.get("href")
            idx = self.c.image(self.member, src) if src else None
            if idx:
                out.write(f'<img recindex="{idx:05d}" />')
            return
        if tag in ("br", "hr"):
            out.write(f"<{tag}/>")
            return
        if tag in _VOID:
            return
        wraps, align = _style_of(self._decls_for(tag, attrs))
        mapped = _TAGS.get(tag)
        opening, closing = "", ""
        if tag == "a" and attrs.get("href"):
            target = self.c.epub.resolve(self.member, attrs["href"])
            if target and self.c.epub.exists(target[0]):
                out.link("<a filepos=", target, ">")
                closing = "</a>"
        elif mapped:
            align = align or (attrs.get("align") or "").lower() or None
            if mapped in _BLOCKS and align in ("center", "right", "justify", "left"):
                opening, closing = f'<{mapped} align="{align}">', f"</{mapped}>"
            else:
                opening, closing = f"<{mapped}>", f"</{mapped}>"
        opening += "".join(f"<{w}>" for w in wraps if w != mapped)
        closing = "".join(f"</{w}>" for w in reversed(wraps) if w != mapped) + closing
        out.write(opening)
        self.stack.append((tag, closing))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag.lower() not in _VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if self.skip:
            if tag == self.skip_tag:
                self.skip -= 1
            return
        if tag == "svg":
            self.in_svg = max(0, self.in_svg - 1)
        if not any(t == tag for t, _ in self.stack):
            return
        while self.stack:
            t, closing = self.stack.pop()
            self.c.out.write(closing)
            if t == tag:
                break

    def handle_data(self, data):
        if not self.skip and not self.in_svg:
            self.c.out.write(escape(data, quote=False))

    def finish(self):
        self.close()
        while self.stack:
            self.c.out.write(self.stack.pop()[1])


class _Converter:
    def __init__(self, book: Epub):
        self.epub, self.out = book, _Out()
        self.anchors: dict = {}
        self.images: list = []  # (size, read) pairs
        self._image_index: dict[str, int] = {}
        self._sheets: dict[str, list] = {}

    def image(self, from_member: str, src: str) -> int | None:
        target = self.epub.resolve(from_member, src)
        if not target:
            return None
        return self._add_image(target[0])

    def _add_image(self, member: str) -> int | None:
        if member in self._image_index:
            return self._image_index[member]
        if not _image_type(self.epub, member):
            return None
        # Read while writing (write_mobi), not now: picture books would otherwise sit in memory.
        self.images.append((self.epub.size(member), lambda m=member: self.epub.read(m)))
        self._image_index[member] = len(self.images)
        return len(self.images)

    def _sheet(self, member: str) -> list:
        if member not in self._sheets:  # parsed once per book, not per chapter
            self._sheets[member] = _parse_css(self.epub.read(member).decode("utf-8", "replace"))
        return self._sheets[member]

    def _css_for(self, member: str, raw: str) -> "_Rules":
        rules = []
        for m in re.finditer(r"<link\b[^>]*>", raw, flags=re.I):
            tag = m.group(0)
            href = re.search(r'href\s*=\s*["\']([^"\']+)', tag, flags=re.I)
            if href and "stylesheet" in tag.lower():
                target = self.epub.resolve(member, href.group(1))
                if target and self.epub.exists(target[0]):
                    rules += self._sheet(target[0])
        for css in re.findall(r"<style\b[^>]*>(.*?)</style>", raw, flags=re.I | re.S):
            rules += _parse_css(css)
        return _Rules(rules)

    def run(self) -> tuple[bytes, list, int | None]:
        out = self.out
        out.write("<html><head><guide>")
        out.link('<reference type="toc" title="Table of Contents" filepos=', ("#toc", ""), " />")
        start_key = self.epub.start or ("#toc", "")
        out.link('<reference type="text" title="Start" filepos=', start_key, " />")
        out.write("</guide></head><body>")
        cover = self._add_image(self.epub.cover) if self.epub.cover else None
        # A new book opens at the top, so the cover leads unless the first page already shows it.
        if cover and not _shows_cover(self.epub):
            out.write(f'<p align="center"><img recindex="{cover:05d}" /></p><mbp:pagebreak/>')
        for i, member in enumerate(self.epub.spine):
            if i:
                out.write("<mbp:pagebreak/>")
            self.anchors[(member, "")] = out.size
            raw = _decode(self.epub.read(member))
            parser = _DocParser(self, member, self._css_for(member, raw))
            body = re.search(r"<body\b[^>]*>(.*)</body\s*>", raw, flags=re.I | re.S)
            parser.feed(body.group(1) if body else raw)
            parser.finish()
        out.write("<mbp:pagebreak/>")
        self.anchors[("#toc", "")] = out.size
        out.write("<h2>Contents</h2>")
        for label, depth, member, frag in self.epub.toc:
            out.write("<p>" + "&nbsp;" * (4 * depth))
            out.link("<a filepos=", (member, frag), ">")
            out.write(escape(label, quote=False) + "</a></p>")
        out.write("</body></html>")
        # Links to members outside the spine (e.g. a non-linear cover page) go to the first chapter.
        first = self.anchors.get((self.epub.spine[0], ""), 0) if self.epub.spine else 0
        return out.finish(self.anchors, first), self.images, cover


def _image_type(book: Epub, member: str) -> str | None:
    """The image's media type when it is a readable JPEG, PNG or GIF member of the book."""
    mt = book.media_type(member) or _IMAGE_EXTS.get(posixpath.splitext(member)[1].lower(), "")
    return mt if mt in IMAGE_TYPES and book.readable(member) else None


def _shows_cover(book: Epub) -> bool:
    """Whether the first spine file references the cover image."""
    first = book.spine[0] if book.spine else None
    if first is None or not book.cover:
        return False
    for src in re.findall(r'(?:src|href)\s*=\s*["\']([^"\']+)', _decode(book.read(first)), flags=re.I):
        target = book.resolve(first, src)
        if target and target[0] == book.cover:
            return True
    return False


def _decode(data: bytes) -> str:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16")
    m = re.match(rb'<\?xml[^>]*encoding=["\']([\w-]+)', data)
    enc = m.group(1).decode() if m else "utf-8"
    # utf-8-sig drops a BOM; a utf-16 label without a UTF-16 BOM is a mislabelled UTF-8 file.
    if enc.lower().replace("_", "-") in ("utf-8", "utf-16"):
        enc = "utf-8-sig"
    try:
        return data.decode(enc)
    except (LookupError, UnicodeDecodeError):
        return data.decode("utf-8", "replace")


def flatten(book: Epub) -> tuple[bytes, list, int | None]:
    """(MOBI6 HTML, image records as (size, read) in recindex order, 1-based cover index or None).
    The book must stay open until the images are read."""
    return _Converter(book).run()
