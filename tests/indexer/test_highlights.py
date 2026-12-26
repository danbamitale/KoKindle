import dataclasses
import hashlib
import json
import re
import sqlite3
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

import pytest
from epub_fixtures import write_epub, xhtml
from test_readest import KEY, awake, fake, run, sign_in  # noqa: F401  (fixtures)

from kokindle_index import convert, db, fsops, highlights, mobi_posmap, posmap, readest
from kokindle_index.scan import scan

BODY2 = ("<h1>Two</h1><p>alpha beta</p>\n<p>gamma &amp; delta café</p><p>epsilon <b>zeta</b> eta</p>"
         "<style>.x{}</style><script>var q;</script><p>again gamma &amp; delta café</p>")
CHAPTERS = {"c1.xhtml": xhtml("<p>Intro</p>"),
            "c2.xhtml": xhtml(BODY2, head="<title>T</title>"),
            "c3.xhtml": xhtml("<p>Three</p><p>0123456789abcdefghijklmnopqrstuvwxyz</p>")}
PATH = "Shelf/Tales.epub"


@pytest.fixture
def cfg(cfg, tmp_path):
    return dataclasses.replace(cfg, annotations_root=tmp_path / "annotations")


def make_book(cfg, chapters, path=PATH):
    epub = write_epub(cfg.documents / path, chapters, title="Tales")
    conn = db.open_db(cfg)
    scan(cfg, conn)
    info = convert.book_info(conn, path)
    azw3 = Path(convert.convert_book(cfg, info)["out"])
    return SimpleNamespace(conn=conn, cid=info["content_id"], epub=epub, azw3=azw3,
                           text=mobi_posmap.decode_text(azw3, kf8=True),
                           pm=posmap.load(azw3.with_suffix(".posmap")),
                           did=conn.execute("select kosync_id from books").fetchone()[0])


@pytest.fixture
def book(cfg):
    return make_book(cfg, CHAPTERS)


def put_row(root, account, cid, start, end, *, created=1_700_000_000_000, kind="HIGHLIGHT", dataset=1, tail="PDOC-g-0"):
    d = root / account
    d.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(d / "ksdk_annotation_v1.db")
    c.execute("create table if not exists nonsyncable_annotations(annotation_id text, book_id text, dataset int, "
              "start_position text, end_position text, created_time int, modified_time int, serialized_payload text)")
    c.execute("insert into nonsyncable_annotations values (?,?,?,?,?,?,?,?)",
              (f"kindle.highlight-{start}", f"kokindle-{cid}-{tail}", dataset, json.dumps({"shortPosition": start}),
               json.dumps({"shortPosition": end}), created, created, json.dumps({"type": kind, "asin": f"kokindle-{cid}"})))
    c.commit()
    c.close()


def span(book, needle: bytes, nth=0):
    at = -1
    for _ in range(nth + 1):
        at = book.text.index(needle, at + 1)
    return at, at + len(needle) - 1


def body_chars(member_bytes: bytes) -> str:
    """The firmware's character data of <body>, outside head/style/script/title/rp, whitespace kept."""
    root = ET.fromstring(member_bytes)
    parts = []

    def walk(e):
        parts.append(e.text or "")
        for c in e:
            if c.tag.rsplit("}", 1)[-1] not in ("head", "style", "script", "title", "rp"):
                walk(c)
            parts.append(c.tail or "")

    walk(next(e for e in root.iter() if e.tag.rsplit("}", 1)[-1] == "body"))
    return "".join(parts)


# ---- find -----------------------------------------------------------------------------------------------------

def test_find_reads_only_this_books_highlights(cfg, book):
    root = cfg.annotations_root
    put_row(root, "acct1", book.cid, 300, 304, created=2000)
    put_row(root, "acct1", book.cid, 100, 104, created=1000, kind="UNDERLINE")
    put_row(root, "acct1", "other-cid-1", 500, 504)
    put_row(root, "acct1", book.cid, 600, 604, dataset=8)
    put_row(root, "acct1", book.cid, 700, 704, kind="NOTE")
    put_row(root, "anonymous", book.cid, 200, 204, created=1500)
    got = highlights.find(cfg, book.cid)
    assert got == [{"start": 100, "end": 104, "created_ms": 1000}, {"start": 200, "end": 204, "created_ms": 1500},
                   {"start": 300, "end": 304, "created_ms": 2000}]


def test_find_prefix_is_not_a_substring_match(cfg, book):
    put_row(cfg.annotations_root, "a", book.cid + "9", 5, 9)
    assert highlights.find(cfg, book.cid) == []


def test_find_never_writes_the_reader_files(cfg, book):
    put_row(cfg.annotations_root, "a", book.cid, 5, 9)
    f = cfg.annotations_root / "a" / "ksdk_annotation_v1.db"
    before = hashlib.sha1(f.read_bytes()).hexdigest()
    highlights.find(cfg, book.cid)
    assert hashlib.sha1(f.read_bytes()).hexdigest() == before
    assert sorted(p.name for p in f.parent.iterdir()) == ["ksdk_annotation_v1.db"]


def test_find_without_the_store_or_with_a_broken_file(cfg, book):
    assert highlights.find(cfg, book.cid) == []
    (cfg.annotations_root / "x").mkdir(parents=True)
    (cfg.annotations_root / "x" / "ksdk_annotation_v1.db").write_bytes(b"not sqlite")
    put_row(cfg.annotations_root, "ok", book.cid, 5, 9)
    assert [h["start"] for h in highlights.find(cfg, book.cid)] == [5]


def test_annotations_root_default_and_env(monkeypatch, cfg):
    from kokindle_index.config import Config
    monkeypatch.delenv("KOKINDLE_ANNOTATIONS", raising=False)
    assert Config.from_env().annotations_root == Path("/mnt/us/system/ksdk/.annotations")
    monkeypatch.setenv("KOKINDLE_ANNOTATIONS", "/x/y")
    assert Config.from_env().annotations_root == Path("/x/y")


# ---- text -----------------------------------------------------------------------------------------------------

def test_text_end_inclusive(book):
    start, end = span(book, b"gamma")
    assert highlights.text(book.azw3, start, end) == "gamma"
    assert highlights.text(book.azw3, start, end - 1) == "gamm"


def test_text_strips_tags_and_entities(book):
    start, end = span(book, "gamma &amp; delta café".encode())
    assert highlights.text(book.azw3, start, end) == "gamma & delta café"
    start, _ = span(book, b"delta")
    _, end = span(book, b"epsilon")
    assert highlights.text(book.azw3, start, end) == "delta café epsilon"


def test_text_range_starting_inside_a_tag_yields_the_text(book):
    start = book.text.index(b'<p aid="4">') + 4  # inside the tag
    assert highlights.text(book.azw3, start, book.text.index(b"gamma") + 4) == "gamma"


def test_text_range_over_head_and_style_yields_only_the_body_text(book):
    start, _ = span(book, b"eta</p>")
    _, end = span(book, b"Three")
    got = highlights.text(book.azw3, start, end)
    assert got.startswith("eta") and got.endswith("Three")
    assert "Book" not in got and "var q" not in got and ".x{}" not in got


def test_text_range_inside_an_entity_is_widened_to_the_whole_entity(book):
    amp = book.text.index(b"gamma &amp;") + len("gamma &")  # at the "a" of amp
    _, end = span(book, b"delta")
    assert highlights.text(book.azw3, amp, end) == "& delta"
    assert highlights.text(book.azw3, amp + 3, end) == "& delta"  # at the ";"
    gamma, _ = span(book, b"gamma")
    assert highlights.text(book.azw3, gamma, amp + 1) == "gamma &"  # ends on the "m"
    assert highlights.text(book.azw3, gamma, amp - 1) == "gamma &"  # ends on the "&"


def test_text_multibyte_boundaries_are_not_cut(book):
    start, end = span(book, "café".encode())
    assert highlights.text(book.azw3, start, end - 1) == "café"  # end on the first byte of é
    assert highlights.text(book.azw3, start + 3, end) == "café"[3:]


# ---- the reader's position space -------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def big(tmp_path_factory):
    """A KF8 of ~80 KB (20 text records), non-ASCII text, built from the writer's own data: `logical` is the text
    as the reader numbers it (each file's fragment spliced in at the skeleton's insert point), which is what the
    posmap offsets are in, so the oracle does not go through the decoder."""
    from kokindle_index import epub, kf8, kf8_html
    d = tmp_path_factory.mktemp("big")
    chapters = {f"c{i}.xhtml": xhtml("<section>" + "".join(
        f"<p>Para {i}.{j} caf\u00e9 \u2014 words words words</p>" for j in range(120)) + "</section>")
        for i in range(12)}
    with epub.open_epub(write_epub(d / "b.epub", chapters)) as b:
        kb = kf8_html.build(b)
        azw3 = d / "b.azw3"
        with open(azw3, "wb") as f:
            kf8.write_kf8(f, kb)
    logical = b"".join(sk[:sk.rindex(b"</body>")] + b"".join(fr) + sk[sk.rindex(b"</body>"):] for sk, fr in kb.files)
    return SimpleNamespace(azw3=azw3, kb=kb, logical=logical)


def test_decoded_kf8_text_is_in_the_reader_position_space(big):
    got = mobi_posmap.decode_text(big.azw3, kf8=True)
    assert len(got) > 19 * 4096 and got[:len(big.logical)] == big.logical


def test_every_posmap_entry_points_at_its_element_start(big):
    text = mobi_posmap.decode_text(big.azw3, kf8=True)
    assert len(big.kb.posmap) > 1000
    for off, _, path in big.kb.posmap:
        name = re.sub(r"\[\d+\]", "", path.split("/text()")[0].rsplit("/", 1)[-1])
        assert re.match(rb"<" + name.encode() + rb"[ >]", text[off:off + 20]), (off, path, text[off:off + 20])


def test_text_from_a_posmap_position_is_the_word_there(big):
    pm = posmap.PosMap(big.kb.posmap)
    for frag, para in ((1, 1), (8, 60), (12, 120)):
        off = next(o for o, n, p in big.kb.posmap if n == frag and p == f"section/p[{para}]/text().0")
        tag = re.match(rb"<p[^>]*>", big.logical[off:])[0]
        lead = f"Para {frag - 1}.{para - 1} caf\u00e9 \u2014 ".encode()
        start = off + len(tag) + len(lead)
        assert highlights.text(big.azw3, start, start + 4) == "words"
        assert highlights.text(big.azw3, off + len(tag), off + len(tag) + 5) == f"Para {frag - 1}.{para - 1}"[:6]
        assert pm.offset_to_xpointer(start).startswith(f"/body/DocFragment[{frag}]/body/section/p[{para}]")


# ---- anchor ---------------------------------------------------------------------------------------------------

def member(book, name):
    import zipfile
    with zipfile.ZipFile(book.epub) as z:
        return z.read(f"OEBPS/{name}")


def test_anchor_spine_and_offsets(book):
    wanted = "gamma & delta café"
    start, _ = span(book, wanted.replace("&", "&amp;").encode())
    assert book.pm.offset_to_xpointer(start).startswith("/body/DocFragment[2]/")
    chars = body_chars(member(book, "c2.xhtml"))
    got = highlights.anchor(book.epub, book.pm, start, wanted)
    first = chars.index(wanted)
    assert got == {"spine": 1, "start_offset": first, "end_offset": first + len(wanted)}


def test_anchor_picks_the_occurrence_nearest_the_estimate(book):
    wanted = "gamma & delta café"
    chars = body_chars(member(book, "c2.xhtml"))
    first, second = chars.index(wanted), chars.rindex(wanted)
    assert first != second
    late, _ = span(book, "again gamma &amp; delta café".encode())
    got = highlights.anchor(book.epub, book.pm, late + len(b"again "), wanted, book.text)
    assert got["start_offset"] == second
    early, _ = span(book, b"alpha")
    assert highlights.anchor(book.epub, book.pm, early, wanted, book.text)["start_offset"] == first


def test_anchor_without_the_book_text_estimates_from_the_map(tmp_path):
    from kokindle_index import epub, kf8_html
    filler = "".join(f"<p>filler paragraph number {i}</p>" for i in range(60))
    path = write_epub(tmp_path / "e.epub", {"c.xhtml": xhtml(f"<p>needle here</p>{filler}<p>needle here</p>")})
    with epub.open_epub(path) as b:
        entries = kf8_html.build(b).posmap
    pm = posmap.PosMap(entries)
    chars = body_chars(member(SimpleNamespace(epub=path), "c.xhtml"))
    assert highlights.anchor(path, pm, entries[0][0], "needle here")["start_offset"] == 0
    assert highlights.anchor(path, pm, entries[-1][0], "needle here")["start_offset"] == chars.rindex("needle")


def test_anchor_ignores_whitespace_and_counts_code_points(tmp_path, cfg):
    path = write_epub(tmp_path / "e.epub", {"c.xhtml": xhtml("<p>\U0001F600 one\n  two</p><p>three</p>")})
    pm = posmap.PosMap([(10, 1, "p[1]/text().0")])
    got = highlights.anchor(path, pm, 12, "one two three")
    chars = body_chars(member(SimpleNamespace(epub=path), "c.xhtml"))
    assert got == {"spine": 0, "start_offset": chars.index("one"), "end_offset": chars.index("three") + 5}
    assert got["start_offset"] == 2  # the emoji is one code point


def test_anchor_normalises_line_endings_like_an_xml_parser(tmp_path):
    path = write_epub(tmp_path / "e.epub", {"c.xhtml": xhtml("<p>a\r\nb</p><p>c\rd</p>")})
    pm = posmap.PosMap([(10, 1, "p[1]/text().0")])
    assert body_chars(member(SimpleNamespace(epub=path), "c.xhtml")) == "a\nbc\nd"
    assert highlights.anchor(path, pm, 12, "a b") == {"spine": 0, "start_offset": 0, "end_offset": 3}
    assert highlights.anchor(path, pm, 12, "c d") == {"spine": 0, "start_offset": 3, "end_offset": 6}


def test_anchor_counts_cdata_as_character_data(tmp_path):
    path = write_epub(tmp_path / "e.epub", {"c.xhtml": xhtml("<p>Q <![CDATA[x < y]]> z</p>")})
    pm = posmap.PosMap([(10, 1, "p/text().0")])
    chars = body_chars(member(SimpleNamespace(epub=path), "c.xhtml"))
    assert chars == "Q x < y z"
    assert highlights.anchor(path, pm, 12, "x < y z") == {"spine": 0, "start_offset": 2, "end_offset": 9}


def test_anchor_compares_the_estimate_and_hits_in_the_same_space(cfg):
    pad = "\n" + " " * 24
    body = f"<div>{pad}<p>needle</p>" + "".join(f"{pad}<p>filler {i}</p>" for i in range(30)) + f"{pad}<p>needle</p>\n</div>"
    b = make_book(cfg, {"c.xhtml": xhtml(body)}, "Pretty.epub")
    chars = body_chars(member(b, "c.xhtml"))
    late = span(b, b"needle", 1)[0]
    got = highlights.anchor(b.epub, b.pm, late, "needle", b.text)
    assert got["start_offset"] == chars.rindex("needle") and chars.index("needle") != chars.rindex("needle")
    assert highlights.anchor(b.epub, b.pm, span(b, b"needle", 0)[0], "needle", b.text)["start_offset"] == chars.index("needle")
    assert highlights.anchor(b.epub, b.pm, late, "needle")["start_offset"] == chars.rindex("needle")  # map only


def test_anchor_text_not_found_has_no_offsets(book):
    start, _ = span(book, b"gamma")
    assert highlights.anchor(book.epub, book.pm, start, "no such words") == {"spine": 1}
    assert highlights.anchor(book.epub, book.pm, start, "") == {"spine": 1}


def test_anchor_before_the_first_mark_is_spine_zero(book):
    assert highlights.anchor(book.epub, book.pm, 0, "Intro")["spine"] == 0


# ---- items and send -------------------------------------------------------------------------------------------

def sent_bodies(fake):
    return [json.loads(r["raw"]) for r in fake.calls("PUT", "/api/crosspoint/api/v1/clippings/")]


def test_items_shape(cfg, book):
    start, end = span(book, "gamma &amp; delta café".encode())
    put_row(cfg.annotations_root, "a", book.cid, start, end, created=1_700_000_123_456)
    (item,) = highlights.items(cfg, book.conn, PATH)
    chars = body_chars(member(book, "c2.xhtml"))
    assert item["id"] == "kk-" + hashlib.sha1(f"{book.cid}:{start}:{end}".encode()).hexdigest()[:20]
    assert item["text"] == "gamma & delta café" and item["spine"] == 1 and item["created_at"] == 1_700_000_123
    assert item["start_offset"] == chars.index("gamma") and item["end_offset"] > item["start_offset"]
    assert set(item) == {"id", "text", "spine", "created_at", "start_offset", "end_offset"}


def test_send_only_new_and_idempotent(cfg, book, fake):
    sign_in(cfg, fake)
    a, b = span(book, b"alpha"), span(book, b"epsilon")
    put_row(cfg.annotations_root, "a", book.cid, *a)
    put_row(cfg.annotations_root, "a", book.cid, *b)
    res = readest.send_highlights(cfg, PATH)
    assert res == {"ok": True, "sent": 2, "skipped": 0, "total": 2}
    (req,) = fake.calls("PUT")
    assert req["path"] == f"/api/crosspoint/api/v1/clippings/{book.did}"
    assert req["headers"]["authorization"] == f"Bearer {KEY}"
    assert [i["text"] for i in sent_bodies(fake)[0]["items"]] == ["alpha", "epsilon"]
    assert readest.send_highlights(cfg, PATH) == {"ok": True, "sent": 0, "skipped": 0, "total": 2}
    assert len(fake.calls("PUT")) == 1
    c = span(book, b"zeta")
    put_row(cfg.annotations_root, "a", book.cid, *c)
    assert readest.send_highlights(cfg, PATH)["sent"] == 1
    assert [i["text"] for i in sent_bodies(fake)[1]["items"]] == ["zeta"]


def fill(cfg, book, n, skip=0):
    """n highlights with distinct ranges inside one run of plain text (666 are possible)."""
    at = book.text.index(b"0123456789")
    pairs = [(at + i, at + j) for i in range(36) for j in range(i, 36)]
    for a, b in pairs[skip:skip + n]:
        put_row(cfg.annotations_root, "a", book.cid, a, b)


def test_send_batches_of_50_and_caps_at_256(cfg, book, fake):
    sign_in(cfg, fake)
    fill(cfg, book, 300)
    res = readest.send_highlights(cfg, PATH)
    assert res == {"ok": True, "sent": 256, "skipped": 0, "total": 300, "capped": True}
    assert [len(b["items"]) for b in sent_bodies(fake)] == [50, 50, 50, 50, 50, 6]
    again = readest.send_highlights(cfg, PATH)
    assert again["sent"] == 0 and again["capped"] is True and len(fake.calls("PUT")) == 6


def test_cap_counts_what_was_sent_before(cfg, book, fake):
    sign_in(cfg, fake)
    fill(cfg, book, 250)
    assert readest.send_highlights(cfg, PATH)["sent"] == 250
    fill(cfg, book, 10, skip=250)
    res = readest.send_highlights(cfg, PATH)
    assert res["sent"] == 6 and res["capped"] is True


def test_cap_counts_rows_even_when_the_highlight_is_gone(cfg, book, fake):
    sign_in(cfg, fake)
    mark(book.conn, ids=[f"gone-{i}" for i in range(250)])
    fill(cfg, book, 10)
    res = readest.send_highlights(cfg, PATH)
    assert res["sent"] == 6 and res["capped"] is True


def states(conn):
    return {r[0]: r[1] for r in conn.execute("select item_id, sent_at from readest_highlights")}


def test_a_rejected_batch_is_retried_item_by_item(cfg, book, fake):
    sign_in(cfg, fake)
    fill(cfg, book, 3)
    bad = (400, {"message": "Invalid clippings"})
    fake.clippings_queue = [bad, (200, {}), bad, (200, {})]
    res = readest.send_highlights(cfg, PATH)
    assert res == {"ok": True, "sent": 2, "skipped": 1, "total": 3}
    assert len(fake.calls("PUT")) == 4
    ids = [i["id"] for i in sent_bodies(fake)[0]["items"]]
    assert [b["items"][0]["id"] for b in sent_bodies(fake)[1:]] == ids
    st = states(book.conn)
    assert st[ids[0]] > 0 and st[ids[1]] == 0 and st[ids[2]] > 0
    assert readest.send_highlights(cfg, PATH) == {"ok": True, "sent": 0, "skipped": 1, "total": 3}
    assert len(fake.calls("PUT")) == 4  # the rejected one is not tried again


def test_a_lone_rejected_item_is_not_retried_and_does_not_count_to_the_cap(cfg, book, fake):
    sign_in(cfg, fake)
    fill(cfg, book, 1)
    fake.clippings_queue = [(400, {})]
    assert readest.send_highlights(cfg, PATH) == {"ok": True, "sent": 0, "skipped": 1, "total": 1}
    assert len(fake.calls("PUT")) == 1
    assert book.conn.execute("select sent_at from readest_highlights").fetchone()[0] == 0
    assert highlights.gather(cfg, book.conn, PATH)["sent"] == 0


def test_a_server_error_while_retrying_stops_without_rejecting(cfg, book, fake):
    sign_in(cfg, fake)
    fill(cfg, book, 3)
    fake.clippings_queue = [(400, {}), (200, {}), (500, {})]
    res = readest.send_highlights(cfg, PATH)
    assert res == {"ok": False, "error": "Could not send highlights", "sent": 1, "total": 3}
    assert sorted(v > 0 for v in states(book.conn).values()) == [True]
    assert len(fake.calls("PUT")) == 3  # the third item was not tried


def test_find_survives_an_unreadable_annotations_root(cfg, book, monkeypatch):
    def boom(self, pattern):
        raise PermissionError("denied")
    monkeypatch.setattr(Path, "glob", boom)
    assert highlights.find(cfg, book.cid) == []


def test_text_is_cut_to_4096_bytes_on_a_character_boundary():
    assert highlights.clip_text("é" * 3000) == "é" * 2048
    assert highlights.clip_text("a" * 4096 + "é") == "a" * 4096
    assert highlights.clip_text("é" * 5) == "é" * 5


def test_highlight_for_missing_copy_is_skipped(cfg, book, fake):
    sign_in(cfg, fake)
    put_row(cfg.annotations_root, "a", book.cid, *span(book, b"alpha"))
    book.azw3.unlink()
    assert readest.send_highlights(cfg, PATH) == {"ok": True, "sent": 0, "skipped": 1, "total": 1}
    assert fake.calls("PUT") == []


def test_unreadable_text_is_skipped_not_sent(cfg, book, fake):
    sign_in(cfg, fake)
    put_row(cfg.annotations_root, "a", book.cid, 10 ** 9, 10 ** 9 + 3)
    put_row(cfg.annotations_root, "a", book.cid, *span(book, b"alpha"))
    res = readest.send_highlights(cfg, PATH)
    assert res == {"ok": True, "sent": 1, "skipped": 1, "total": 2}


def test_nothing_to_send_makes_no_request(cfg, book, fake):
    sign_in(cfg, fake)
    assert readest.send_highlights(cfg, PATH) == {"ok": True, "sent": 0, "skipped": 0, "total": 0}
    assert fake.requests == []


def test_not_signed_in_and_non_epub(cfg, book, fake):
    assert readest.send_highlights(cfg, PATH)["signed_out"] is True
    sign_in(cfg, fake)
    assert readest.send_highlights(cfg, "nope.epub") == {"ok": False, "error": "Book not found"}


def test_a_book_without_a_document_id_sends_nothing(cfg, book, fake):
    sign_in(cfg, fake)
    put_row(cfg.annotations_root, "a", book.cid, *span(book, b"alpha"))
    book.conn.execute("update books set ext = 'mobi'")
    book.conn.commit()
    assert readest.send_highlights(cfg, PATH) == {"ok": True, "sent": 0, "skipped": 0, "total": 0}
    assert fake.requests == []


def test_an_unreadable_book_id_sends_nothing_and_counts_the_highlights_skipped(cfg, book, fake):
    sign_in(cfg, fake)
    put_row(cfg.annotations_root, "a", book.cid, *span(book, b"alpha"))
    book.conn.execute("update books set kosync_id = null")
    book.conn.commit()
    (cfg.documents / PATH).unlink()
    assert readest.send_highlights(cfg, PATH) == {"ok": True, "sent": 0, "skipped": 1, "total": 1}
    assert fake.requests == []


def test_decode_and_anchor_run_outside_the_index_lock(cfg, book, fake, monkeypatch):
    sign_in(cfg, fake)
    put_row(cfg.annotations_root, "a", book.cid, *span(book, b"alpha"))
    seen = []
    for mod, name in ((mobi_posmap, "decode_text"), (highlights, "anchor")):
        real = getattr(mod, name)

        def probe(*a, _real=real, _name=name, **k):
            try:
                with db.lock(cfg, timeout=0.2):
                    seen.append((_name, "free"))
            except readest.IndexerError:
                seen.append((_name, "held"))
            return _real(*a, **k)

        monkeypatch.setattr(mod, name, probe)
    assert readest.send_highlights(cfg, PATH)["sent"] == 1
    assert seen == [("decode_text", "free"), ("anchor", "free")]


def test_each_section_is_read_once_for_all_its_highlights(cfg, book, monkeypatch):
    for word in (b"alpha", b"epsilon", b"zeta"):
        put_row(cfg.annotations_root, "a", book.cid, *span(book, word))
    calls = []
    real = highlights._body_chars
    monkeypatch.setattr(highlights, "_body_chars", lambda markup: calls.append(1) or real(markup))
    got = highlights.items(cfg, book.conn, PATH)
    assert [i["text"] for i in got] == ["alpha", "epsilon", "zeta"] and len(calls) == 1
    assert {i["spine"] for i in got} == {1}


def test_revoked_key_signs_out_and_records_nothing(cfg, book, fake):
    sign_in(cfg, fake, key="stale")
    put_row(cfg.annotations_root, "a", book.cid, *span(book, b"alpha"))
    res = readest.send_highlights(cfg, PATH)
    assert res["ok"] is False and res.get("signed_out") is True
    assert book.conn.execute("select count(*) from readest_highlights").fetchone()[0] == 0


def test_a_failed_batch_keeps_the_earlier_ones(cfg, book, fake):
    sign_in(cfg, fake)
    fill(cfg, book, 120)
    fake.clippings_queue = [(200, {}), (500, {"message": "Could not sync clippings"})]
    res = readest.send_highlights(cfg, PATH)
    assert res == {"ok": False, "error": "Could not send highlights", "sent": 50, "total": 120}
    fake.clippings_queue = []
    res = readest.send_highlights(cfg, PATH)
    assert res["ok"] is True and res["sent"] == 70


def test_unreachable(cfg, book, fake):
    sign_in(cfg, fake)
    s = json.loads(cfg.readest_path.read_text())
    cfg.readest_path.write_text(json.dumps({**s, "base_url": "http://127.0.0.1:1"}))
    put_row(cfg.annotations_root, "a", book.cid, *span(book, b"alpha"))
    assert readest.send_highlights(cfg, PATH) == {"ok": False, "error": "Readest unreachable"}


def test_cli(cfg, book, fake, capsys, monkeypatch):
    monkeypatch.setenv("KOKINDLE_ANNOTATIONS", str(cfg.annotations_root))
    sign_in(cfg, fake)
    put_row(cfg.annotations_root, "a", book.cid, *span(book, b"alpha"))
    book.conn.close()
    code, res, out = run(capsys, "readest-highlights", PATH)
    assert code == 0 and res == {"ok": True, "sent": 1, "skipped": 0, "total": 1}
    assert KEY not in out


# ---- moves ----------------------------------------------------------------------------------------------------

def mark(conn, path="Shelf/Tales.epub", ids=("kk-1", "kk-2")):
    for i in ids:
        conn.execute("insert into readest_highlights(path, item_id, sent_at) values (?,?,1)", (path, i))
    conn.commit()


def sent_paths(conn):
    return sorted(tuple(r) for r in conn.execute("select path, item_id from readest_highlights"))


def test_moves_carry_sent_ids_for_a_book_move(cfg, book):
    mark(book.conn)
    (cfg.documents / "Other").mkdir()
    fsops.move_book(cfg, book.conn, PATH, "Other")
    assert sent_paths(book.conn) == [("Other/Tales.epub", "kk-1"), ("Other/Tales.epub", "kk-2")]


def test_moves_carry_sent_ids_for_a_folder_rename(cfg, book):
    mark(book.conn)
    fsops.rename_folder(cfg, book.conn, "Shelf", "Renamed")
    assert sent_paths(book.conn) == [("Renamed/Tales.epub", "kk-1"), ("Renamed/Tales.epub", "kk-2")]


def test_moves_carry_sent_ids_for_a_book_rename(cfg, book):
    mark(book.conn)
    fsops.rename_book(cfg, book.conn, PATH, "Stories")
    assert sent_paths(book.conn) == [("Shelf/Stories.epub", "kk-1"), ("Shelf/Stories.epub", "kk-2")]


def test_moves_carry_sent_ids_for_a_scan_detected_move(cfg, book):
    mark(book.conn)
    (cfg.documents / "Moved").mkdir()
    (cfg.documents / PATH).rename(cfg.documents / "Moved" / "Tales.epub")
    scan(cfg, book.conn)
    assert sent_paths(book.conn) == [("Moved/Tales.epub", "kk-1"), ("Moved/Tales.epub", "kk-2")]


def test_rows_of_removed_books_are_dropped_by_the_scan(cfg, book):
    mark(book.conn)
    (cfg.documents / PATH).unlink()
    scan(cfg, book.conn)
    assert sent_paths(book.conn) == []


def test_the_table_is_added_to_an_existing_database(cfg):
    conn = db.open_db(cfg)
    conn.execute("drop table readest_highlights")
    conn.commit()
    conn.close()
    conn = db.open_db(cfg)
    assert conn.execute("select count(*) from readest_highlights").fetchone()[0] == 0
