"""`make llm-check`: what it sends, and what it says about a model."""

from __future__ import annotations

import pytest

from app.core.config import Settings
from scripts import check_language_model as check
from tests.unit.test_connected_model import service


def settings(url: str) -> Settings:
    return Settings(_env_file=None, llm_url=url, llm_model="m", llm_groups="finance")


@pytest.fixture(autouse=True)
def few_documents(monkeypatch):
    docs = check.known_layouts(1)[:4]
    monkeypatch.setattr(check, "known_layouts", lambda copies: docs)
    monkeypatch.setattr(check, "unknown_forms", lambda copies: [])
    return docs


def test_it_counts_and_says_what_wasnt_checked(capsys, few_documents):
    with service({"document_type": None, **{f: None for d in few_documents for f in d.fields}}) as (url, seen):
        assert check.main([], settings(url)) == 0
    out = capsys.readouterr().out
    assert "on this computer" in out and "0 of " in out and "none suggested" in out
    assert "Unknown forms: not prepared" in out
    assert f"Document type: 0 of {len(few_documents)} right, 0 wrong, {len(few_documents)} not named" in out
    assert len(seen) == 2 * len(few_documents)  # the type, then the values


def test_a_wrong_key_stops_it_soon():
    with service({}, status=401) as (url, seen), pytest.raises(SystemExit, match="status 401"):
        check.main([], settings(url))
    assert len(seen) == check.STOP_AFTER


def test_without_a_model_it_says_what_to_set():
    with pytest.raises(SystemExit, match="AURORA_LLM_URL"):
        check.main([], Settings(_env_file=None))


def test_dockers_name_for_this_computer_is_translated():
    assert check.connection(settings("http://host.docker.internal:11434/v1")).url == "http://localhost:11434/v1"
