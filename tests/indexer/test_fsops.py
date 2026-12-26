import os

import pytest

from kokindle_index import db, fsops
from kokindle_index.config import IndexerError
from kokindle_index.scan import scan


@pytest.fixture
def conn(cfg):
    return db.open_db(cfg)


def indexed(cfg, conn):
    scan(cfg, conn)
    return conn


def paths(conn):
    return sorted(r[0] for r in conn.execute("select path from books"))


def tree_files(root):
    return sorted(str(p.relative_to(root)) for p in root.rglob("*"))


def test_move_book_carries_sdr(cfg, conn):
    d = cfg.documents
    (d / "a.epub").write_bytes(b"a")
    (d / "a.sdr").mkdir()
    (d / "a.sdr" / "metadata.epub.lua").write_text("return {}")
    (d / "Sub").mkdir()
    indexed(cfg, conn)
    assert fsops.move_book(cfg, conn, "a.epub", "Sub") == {"path": "Sub/a.epub"}
    assert (d / "Sub" / "a.epub").is_file() and (d / "Sub" / "a.sdr" / "metadata.epub.lua").is_file()
    assert not (d / "a.epub").exists() and not (d / "a.sdr").exists()
    assert paths(conn) == ["Sub/a.epub"]
    assert tuple(conn.execute("select moved, dir from books").fetchone()) == (1, "Sub")


def test_move_book_to_root(cfg, conn):
    (cfg.documents / "Sub").mkdir()
    (cfg.documents / "Sub" / "a.pdf").write_bytes(b"a")
    indexed(cfg, conn)
    assert fsops.move_book(cfg, conn, "Sub/a.pdf", "") == {"path": "a.pdf"}
    assert conn.execute("select dir from books").fetchone()[0] == ""


def test_rename_book_renames_stem_files_in_sdr(cfg, conn):
    d = cfg.documents
    (d / "x.txt").write_text("x")
    (d / "x.sdr").mkdir()
    for n in ("x.mbp1", "x.mbs", "metadata.txt.lua", "xother.dat"):
        (d / "x.sdr" / n).write_text(n)
    indexed(cfg, conn)
    assert fsops.rename_book(cfg, conn, "x.txt", "y") == {"path": "y.txt"}
    assert tree_files(d) == ["y.sdr", "y.sdr/metadata.txt.lua", "y.sdr/xother.dat", "y.sdr/y.mbp1",
                             "y.sdr/y.mbs", "y.txt"]
    assert (d / "y.sdr" / "y.mbs").read_text() == "x.mbs"
    row = conn.execute("select path, filename, title from books").fetchone()
    assert tuple(row) == ("y.txt", "y.txt", "y")


def test_move_refuses_collision_and_leaves_tree_unchanged(cfg, conn):
    d = cfg.documents
    (d / "a.pdf").write_bytes(b"a")
    (d / "a.sdr").mkdir()
    (d / "Sub" / "a.sdr").mkdir(parents=True)
    (d / "Other").mkdir()
    (d / "Other" / "a.pdf").write_bytes(b"other")
    indexed(cfg, conn)
    before = tree_files(d)
    with pytest.raises(IndexerError, match="^already exists: a.sdr$"):
        fsops.move_book(cfg, conn, "a.pdf", "Sub")
    with pytest.raises(IndexerError, match="^already exists: a.pdf$"):
        fsops.move_book(cfg, conn, "a.pdf", "Other")
    assert tree_files(d) == before
    assert paths(conn) == ["Other/a.pdf", "a.pdf"]


def test_rename_refuses_existing_target(cfg, conn):
    (cfg.documents / "a.pdf").write_bytes(b"a")
    (cfg.documents / "b.pdf").write_bytes(b"b")
    indexed(cfg, conn)
    with pytest.raises(IndexerError, match='^"b.pdf" already exists in this folder$'):
        fsops.rename_book(cfg, conn, "a.pdf", "b")


def test_move_rolls_back_when_sdr_rename_fails(cfg, conn, monkeypatch):
    d = cfg.documents
    (d / "a.pdf").write_bytes(b"a")
    (d / "a.sdr").mkdir()
    (d / "Sub").mkdir()
    indexed(cfg, conn)
    real, calls = os.rename, {"n": 0}

    def flaky(src, dst):
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError("disk says no")
        return real(src, dst)

    monkeypatch.setattr(os, "rename", flaky)
    with pytest.raises(IndexerError, match="disk says no"):
        fsops.move_book(cfg, conn, "a.pdf", "Sub")
    assert (d / "a.pdf").is_file() and (d / "a.sdr").is_dir() and not (d / "Sub" / "a.pdf").exists()
    assert paths(conn) == ["a.pdf"]


def test_move_without_sidecar(cfg, conn):
    (cfg.documents / "n.pdf").write_bytes(b"n")
    (cfg.documents / "Sub").mkdir()
    indexed(cfg, conn)
    fsops.move_book(cfg, conn, "n.pdf", "Sub")
    assert tree_files(cfg.documents) == ["Sub", "Sub/n.pdf"]


def test_orphan_sidecar_untouched(cfg, conn):
    d = cfg.documents
    (d / "b.sdr").mkdir()
    (d / "bb.pdf").write_bytes(b"x")
    (d / "Sub").mkdir()
    indexed(cfg, conn)
    fsops.move_book(cfg, conn, "bb.pdf", "Sub")
    fsops.rename_book(cfg, conn, "Sub/bb.pdf", "b")
    assert (d / "b.sdr").is_dir() and (d / "Sub" / "b.pdf").is_file() and not (d / "Sub" / "b.sdr").exists()


def test_store_protected(cfg, conn):
    d = cfg.documents
    (d / "Downloads" / "Items01").mkdir(parents=True)
    (d / "Downloads" / "Items01" / "s.kfx").write_bytes(b"s")
    (d / "a.pdf").write_bytes(b"a")
    indexed(cfg, conn)
    for call in (lambda: fsops.move_book(cfg, conn, "Downloads/Items01/s.kfx", ""),
                 lambda: fsops.rename_book(cfg, conn, "Downloads/Items01/s.kfx", "t"),
                 lambda: fsops.move_book(cfg, conn, "a.pdf", "Downloads"),
                 lambda: fsops.move_book(cfg, conn, "a.pdf", "Downloads/Items01"),
                 lambda: fsops.make_folder(cfg, conn, "Downloads", "x"),
                 lambda: fsops.rename_folder(cfg, conn, "Downloads", "x"),
                 lambda: fsops.move_folder(cfg, conn, "Downloads/Items01", "")):
        with pytest.raises(IndexerError, match="^store books cannot be moved$"):
            call()
    assert (d / "Downloads" / "Items01" / "s.kfx").is_file()


def test_folder_move_into_descendant_refused(cfg, conn):
    (cfg.documents / "A" / "B").mkdir(parents=True)
    indexed(cfg, conn)
    for dest in ("A", "A/B"):
        with pytest.raises(IndexerError, match="^cannot move a folder into itself$"):
            fsops.move_folder(cfg, conn, "A", dest)
    assert (cfg.documents / "A" / "B").is_dir()


def test_move_folder_updates_paths(cfg, conn):
    d = cfg.documents
    (d / "A" / "Deep").mkdir(parents=True)
    (d / "A" / "Deep" / "x.pdf").write_bytes(b"x")
    (d / "Dest").mkdir()
    (d / "AB").mkdir()
    (d / "AB" / "keep.pdf").write_bytes(b"k")
    indexed(cfg, conn)
    assert fsops.move_folder(cfg, conn, "A", "Dest") == {"path": "Dest/A"}
    assert paths(conn) == ["AB/keep.pdf", "Dest/A/Deep/x.pdf"]
    assert tuple(conn.execute("select dir, moved from books where path = 'Dest/A/Deep/x.pdf'").fetchone()) == ("Dest/A/Deep", 1)
    folders = {tuple(r) for r in conn.execute("select path, parent from folders")}
    assert {("Dest/A", "Dest"), ("Dest/A/Deep", "Dest/A"), ("AB", "")} <= folders
    assert not [f for f in folders if f[0].startswith("A/") or f[0] == "A"]


def test_rename_folder_updates_all_child_paths(cfg, conn):
    d = cfg.documents
    (d / "Old" / "Sub").mkdir(parents=True)
    (d / "Old" / "a.pdf").write_bytes(b"a")
    (d / "Old" / "Sub" / "b.pdf").write_bytes(b"b")
    (d / "Old" / "Sub" / "b.sdr").mkdir()
    indexed(cfg, conn)
    conn.execute("update folders set view_mode = 'list' where path = 'Old'")
    assert fsops.rename_folder(cfg, conn, "Old", "New") == {"path": "New"}
    assert paths(conn) == ["New/Sub/b.pdf", "New/a.pdf"]
    assert (d / "New" / "Sub" / "b.sdr").is_dir()
    assert tuple(conn.execute("select name, parent, view_mode from folders where path = 'New'").fetchone()) == ("New", "", "list")
    assert conn.execute("select parent from folders where path = 'New/Sub'").fetchone()[0] == "New"
    assert scan(cfg, conn)["moved"] == 0


def test_make_folder(cfg, conn):
    indexed(cfg, conn)
    assert fsops.make_folder(cfg, conn, "", "Sci-Fi") == {"path": "Sci-Fi"}
    assert (cfg.documents / "Sci-Fi").is_dir()
    assert tuple(conn.execute("select parent, name from folders where path = 'Sci-Fi'").fetchone()) == ("", "Sci-Fi")
    with pytest.raises(IndexerError, match='^"Sci-Fi" already exists in this folder$'):
        fsops.make_folder(cfg, conn, "", "Sci-Fi")


NAME_ERRORS = [("", "Enter a name"), ("   ", "Enter a name"), (".", "Names can't be . or .."),
               ("..", "Names can't be . or .."), (".hidden", "Names can't start with a dot"),
               ("x.sdr", "Names can't end with .sdr"), ("a\0b", "Names can't contain control characters"),
               ("a\nb", "Names can't contain control characters")] + \
    [(f"a{c}b", f"Names can't contain {c}") for c in '/\\:*?"<>|']


@pytest.mark.parametrize("name,error", NAME_ERRORS)
def test_invalid_names_rejected(cfg, conn, name, error):
    (cfg.documents / "a.pdf").write_bytes(b"a")
    (cfg.documents / "F").mkdir()
    indexed(cfg, conn)
    before = tree_files(cfg.documents)
    for command, a in (("rename", "a.pdf"), ("mkdir", ""), ("rename-folder", "F")):
        call = {"rename": fsops.rename_book, "mkdir": fsops.make_folder, "rename-folder": fsops.rename_folder}[command]
        with pytest.raises(IndexerError) as e:
            call(cfg, conn, a, name)
        assert str(e.value) == error
        with pytest.raises(IndexerError) as e:
            fsops.check_name(cfg, command, a, name)
        assert str(e.value) == error
    assert tree_files(cfg.documents) == before


@pytest.mark.parametrize("name", ["Ends.", "Ends "])
def test_folder_names_cannot_end_with_a_space_or_dot(cfg, conn, name):
    # Windows and vfat hosts drop them, so the name would not survive a copy to a PC. A book stem is followed by its extension.
    (cfg.documents / "F").mkdir()
    (cfg.documents / "a.pdf").write_bytes(b"a")
    indexed(cfg, conn)
    for call in (lambda: fsops.make_folder(cfg, conn, "", name), lambda: fsops.rename_folder(cfg, conn, "F", name),
                 lambda: fsops.check_name(cfg, "mkdir", "", name)):
        with pytest.raises(IndexerError, match="^Names can't end with a space or a dot$"):
            call()
    assert fsops.rename_book(cfg, conn, "a.pdf", "v2.") == {"path": "v2..pdf"}


def test_clash_is_case_insensitive_and_names_the_existing_entry(cfg, conn):
    d = cfg.documents
    (d / "Sci-Fi").mkdir()
    (d / "F").mkdir()
    (d / "a.pdf").write_bytes(b"a")
    (d / "B.pdf").write_bytes(b"b")
    (d / "c.pdf").write_bytes(b"c")
    (d / "Notes.sdr").mkdir()
    indexed(cfg, conn)
    before = tree_files(d)
    cases = [("mkdir", "", "sci-fi", '"Sci-Fi" already exists in this folder'),
             ("rename-folder", "F", "SCI-FI", '"Sci-Fi" already exists in this folder'),
             ("rename", "a.pdf", "b", '"B.pdf" already exists in this folder'),
             # The sidecar folder the book's notes would move to.
             ("rename", "c.pdf", "notes", '"Notes.sdr" already exists in this folder')]
    calls = {"rename": fsops.rename_book, "mkdir": fsops.make_folder, "rename-folder": fsops.rename_folder}
    for command, a, name, error in cases:
        with pytest.raises(IndexerError) as e:
            calls[command](cfg, conn, a, name)
        assert str(e.value) == error
        with pytest.raises(IndexerError) as e:
            fsops.check_name(cfg, command, a, name)
        assert str(e.value) == error
    assert tree_files(d) == before


def test_rename_to_a_case_variant_of_itself(cfg, conn):
    d = cfg.documents
    (d / "a.pdf").write_bytes(b"a")
    (d / "a.sdr").mkdir()
    (d / "F").mkdir()
    indexed(cfg, conn)
    assert fsops.check_name(cfg, "rename", "a.pdf", "A") == {}
    assert fsops.rename_book(cfg, conn, "a.pdf", "A") == {"path": "A.pdf"}
    assert sorted(os.listdir(d)) == ["A.pdf", "A.sdr", "F"]
    assert fsops.check_name(cfg, "rename-folder", "F", "f") == {}
    assert fsops.rename_folder(cfg, conn, "F", "f") == {"path": "f"}
    assert "f" in os.listdir(d)
    assert paths(conn) == ["A.pdf"]


def test_check_name_writes_nothing_and_needs_no_index(cfg):
    d = cfg.documents
    (d / "a.pdf").write_bytes(b"a")
    (d / "F").mkdir()
    before = tree_files(d)
    assert fsops.check_name(cfg, "mkdir", "F", "New") == {}
    assert fsops.check_name(cfg, "rename", "a.pdf", "b") == {}
    assert fsops.check_name(cfg, "rename-folder", "F", "G") == {}
    assert tree_files(d) == before and not cfg.db_path.exists()
    for command, a, error in (("rename", "nope.pdf", "not found: nope.pdf"), ("mkdir", "nope", "not a folder: nope"),
                              ("rename", "Downloads/Items01/s.kfx", "store books cannot be moved")):
        with pytest.raises(IndexerError, match=f"^{error}$"):
            fsops.check_name(cfg, command, a, "x")
    with pytest.raises(IndexerError, match="^unknown check: move$"):
        fsops.check_name(cfg, "move", "a.pdf", "x")


@pytest.mark.parametrize("dest", ["../outside", "/etc", "missing", "a.pdf"])
def test_destination_must_be_existing_folder_inside_documents(cfg, conn, dest):
    (cfg.documents / "a.pdf").write_bytes(b"a")
    (cfg.documents / "b.pdf").write_bytes(b"b")
    indexed(cfg, conn)
    with pytest.raises(IndexerError, match="^not a folder: "):
        fsops.move_book(cfg, conn, "b.pdf", dest)


def test_unknown_book_refused(cfg, conn):
    indexed(cfg, conn)
    with pytest.raises(IndexerError, match="^not found: nope.pdf$"):
        fsops.move_book(cfg, conn, "nope.pdf", "")


def test_move_unicode_and_punctuation(cfg, conn):
    d = cfg.documents
    names = ["African Origin of Civilization, The - Cheikh Anta Diop.epub", "Ève & Co #2 'x'.pdf"]
    for n in names:
        (d / n).write_bytes(n.encode())
        (d / (n.rsplit(".", 1)[0] + ".sdr")).mkdir()
    (d / "Été").mkdir()
    indexed(cfg, conn)
    for n in names:
        assert fsops.move_book(cfg, conn, n, "Été") == {"path": f"Été/{n}"}
        assert (d / "Été" / n).is_file() and (d / "Été" / (n.rsplit(".", 1)[0] + ".sdr")).is_dir()
    assert paths(conn) == sorted(f"Été/{n}" for n in names)


def test_shared_sidecar_refused(cfg, conn):
    d = cfg.documents
    (d / "Foo.pdf").write_bytes(b"pdf")
    (d / "Foo.txt").write_text("txt")
    (d / "Foo.sdr").mkdir()
    (d / "Foo.sdr" / "metadata.pdf.lua").write_text("pdf")
    (d / "Foo.sdr" / "metadata.txt.lua").write_text("txt")
    (d / "A").mkdir()
    indexed(cfg, conn)
    before = tree_files(d)
    with pytest.raises(IndexerError, match="^shared sidecar: Foo.sdr is also used by Foo.pdf$"):
        fsops.move_book(cfg, conn, "Foo.txt", "A")
    with pytest.raises(IndexerError, match="^shared sidecar"):
        fsops.rename_book(cfg, conn, "Foo.pdf", "Bar")
    assert tree_files(d) == before


def test_move_over_stale_row_succeeds(cfg, conn):
    d = cfg.documents
    (d / "A").mkdir()
    (d / "A" / "x.pdf").write_bytes(b"old")
    (d / "x.pdf").write_bytes(b"new")
    indexed(cfg, conn)
    (d / "A" / "x.pdf").unlink()
    assert fsops.move_book(cfg, conn, "x.pdf", "A") == {"path": "A/x.pdf"}
    assert paths(conn) == ["A/x.pdf"]
    (d / "B").mkdir()
    (d / "B" / "y.pdf").write_bytes(b"y")
    (d / "C" / "B").mkdir(parents=True)
    (d / "C" / "B" / "z.pdf").write_bytes(b"z")
    indexed(cfg, conn)
    (d / "C" / "B" / "z.pdf").unlink()
    (d / "C" / "B").rmdir()
    assert fsops.move_folder(cfg, conn, "B", "C") == {"path": "C/B"}
    assert paths(conn) == ["A/x.pdf", "C/B/y.pdf"]


def test_rename_retitles_when_title_mirrors_old_filename(cfg, conn):
    d = cfg.documents
    (d / "Old Name.txt").write_text("x")
    (d / "Meta.pdf").write_bytes(b"p")
    indexed(cfg, conn)
    conn.execute("update books set meta_source = 'cc', title = 'Old Name' where path = 'Old Name.txt'")
    conn.execute("update books set meta_source = 'cc', title = 'Real PDF Title' where path = 'Meta.pdf'")
    conn.commit()
    fsops.rename_book(cfg, conn, "Old Name.txt", "New Name")
    fsops.rename_book(cfg, conn, "Meta.pdf", "Other")
    assert conn.execute("select title from books where path = 'New Name.txt'").fetchone()[0] == "New Name"
    assert conn.execute("select title from books where path = 'Other.pdf'").fetchone()[0] == "Real PDF Title"
