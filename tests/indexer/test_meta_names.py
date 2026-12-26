import pytest

from kokindle_index.meta_names import (author_sort_key, parse_series, split_authors,
                                       title_author_from_filename)


def test_filename_article_moved_and_author_split():
    assert title_author_from_filename("Algebraist, The - Iain M. Banks.epub") == ("The Algebraist", ["Iain M. Banks"])


def test_filename_asin_stripped():
    assert title_author_from_filename("3 Days, 9 Months, 27 Years_B0FHHY4S4K.kfx") == ("3 Days, 9 Months, 27 Years", [])


def test_filename_only_trailing_article_moved():
    got = title_author_from_filename("Anxious Hearts Guide_ Rising Above Anxious Attachment, The - Rikki Cloos.epub")
    assert got[0] == "The Anxious Hearts Guide_ Rising Above Anxious Attachment"


def test_filename_plain():
    assert title_author_from_filename("notes.txt") == ("notes", [])


def test_filename_splits_on_last_dash():
    assert title_author_from_filename("Spider-Man - Part 1 - Stan Lee.pdf") == ("Spider-Man - Part 1", ["Stan Lee"])


@pytest.mark.parametrize("raw,expected", [
    ("Terry Pratchett & Neil Gaiman", ["Terry Pratchett", "Neil Gaiman"]),
    ("Terry Pratchett and Neil Gaiman", ["Terry Pratchett", "Neil Gaiman"]),
    ("A; B", ["A", "B"]),
    ("Achebe, Chinua", ["Achebe, Chinua"]),
    (["X & Y", "Z"], ["X", "Y", "Z"]),
    ("", []),
])
def test_split_authors(raw, expected):
    assert split_authors(raw) == expected


def test_author_sort_key():
    assert author_sort_key("Iain M. Banks") == "Banks, Iain M."
    assert author_sort_key("Achebe, Chinua") == "Achebe, Chinua"
    assert author_sort_key("Anonymous") == "Anonymous"


def test_parse_series():
    assert parse_series("Culture #1") == ("Culture", 1.0)
    assert parse_series("Culture", 2) == ("Culture", 2.0)
    assert parse_series("Discworld #2.5") == ("Discworld", 2.5)
    assert parse_series("") == (None, None)
    assert parse_series(None) == (None, None)
    assert parse_series("Culture", "bad") == ("Culture", None)
