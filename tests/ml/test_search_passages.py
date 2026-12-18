import json
from pathlib import Path

import pytest

from ml.search.passages import cut, cut_pages

ROOT = Path(__file__).resolve().parents[2]


def words_of(text, p):
    return text[p.start:p.end].split()


def test_passages_cover_every_word_with_the_given_overlap():
    text = " ".join(f"w{i}" for i in range(23))
    ps = cut(text, 1, words=10, overlap=3)
    assert [words_of(text, p) for p in ps] == [
        [f"w{i}" for i in range(0, 10)],
        [f"w{i}" for i in range(7, 17)],
        [f"w{i}" for i in range(14, 23)],
    ]
    assert [p.index for p in ps] == [0, 1, 2]


def test_a_passage_is_the_page_text_itself():
    text = "Patient:\tAnna  Wikström\n\nUnfit for work.  "
    (p,) = cut(text, 2, words=200, overlap=40)
    assert text[p.start:p.end] == "Patient:\tAnna  Wikström\n\nUnfit for work."
    assert p.page == 2


def test_no_trailing_passage_inside_the_last_one():
    text = " ".join(str(i) for i in range(10))
    assert len(cut(text, 1, words=10, overlap=3)) == 1
    assert len(cut(text, 1, words=8, overlap=2)) == 2


def test_empty_pages_have_no_passages_and_pages_are_numbered_from_one():
    ps = cut_pages(["", "one two", "   "], words=5, overlap=1)
    assert [(p.page, p.index) for p in ps] == [(2, 0)]


@pytest.mark.parametrize("words,overlap", [(0, 0), (5, 5), (5, -1)])
def test_bad_sizes_are_refused(words, overlap):
    with pytest.raises(ValueError):
        cut("a b c", 1, words=words, overlap=overlap)


def test_the_pre_registered_queries():
    q = json.loads((ROOT / "ml" / "search" / "queries.json").read_text())
    assert (len(q["cuad"]), len(q["synthetic"]), len(q["unanswerable"])) == (40, 30, 20)
    assert sum(x["language"] == "sv" for x in q["synthetic"]) == 15
    assert sum(x["language"] == "sv" for x in q["unanswerable"]) == 10
    ids = [x["id"] for group in ("cuad", "synthetic", "unanswerable") for x in q[group]]
    assert len(ids) == len(set(ids))
    assert all(x["relevant"] is None for x in q["unanswerable"])
