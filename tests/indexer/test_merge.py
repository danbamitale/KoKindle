import pytest

from kokindle_index.merge import merge

CC = {"cc_uuid": "u", "title": "CC Title", "authors": ["CC Author"], "progress": 0.4,
      "last_access": 7, "thumbnail": "/t.jpg"}
KO = {"title": "KO Title", "authors": ["KO Author"], "series": "KO Series #2", "progress": 0.9,
      "read_state": "finished"}
OPF = {"title": "OPF Title", "authors": ["OPF Author"], "series": "OPF Series", "series_index": "5"}
NAME = "Dir/File Title, The - File Author.epub"


def test_merge_prefers_cc_over_koreader_over_opf_over_filename():
    m = merge(NAME, "epub", CC, KO, OPF)
    assert (m.title, m.authors, m.meta_source) == ("CC Title", ["CC Author"], "cc")
    assert (m.series, m.series_index) == ("KO Series", 2.0)
    assert (m.progress, m.read_state) == (0.4, "reading")
    assert (m.cover, m.last_access) == ("/t.jpg", 7)

    m = merge(NAME, "epub", None, KO, OPF)
    assert (m.title, m.authors, m.meta_source) == ("KO Title", ["KO Author"], "koreader")
    assert (m.progress, m.read_state) == (0.9, "finished")

    m = merge(NAME, "epub", None, {}, OPF)
    assert (m.title, m.authors, m.meta_source) == ("OPF Title", ["OPF Author"], "opf")
    assert (m.series, m.series_index) == ("OPF Series", 5.0)

    m = merge(NAME, "epub", None, {}, {})
    assert (m.title, m.authors, m.meta_source) == ("The File Title", ["File Author"], "filename")
    assert (m.series, m.series_index, m.progress, m.read_state) == (None, None, None, "unread")


def test_merge_fields_independent():
    m = merge(NAME, "pdf", {"title": "CC", "authors": [], "progress": None}, {}, {"authors": ["O"]})
    assert m.title == "CC" and m.authors == ["O"]


def test_merge_splits_koreader_series_suffix():
    m = merge("a.epub", "epub", None, {"series": "Culture #1"}, {})
    assert (m.series, m.series_index) == ("Culture", 1.0)


@pytest.mark.parametrize("p,state", [(0.0, "unread"), (0.5, "reading"), (0.995, "finished")])
def test_merge_read_state_from_progress_thresholds(p, state):
    assert merge("a.pdf", "pdf", {"progress": p}, {}, {}).read_state == state


def test_merge_epub_without_sources_uses_filename():
    m = merge("Algebraist, The - Iain M. Banks.epub", "epub", None, {}, {})
    assert m.title == "The Algebraist" and m.authors == ["Iain M. Banks"]
