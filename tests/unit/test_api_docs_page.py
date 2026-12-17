"""The documentation page runs scripts from another website, so it must not reach the app."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def page():
    from app.main import create_app

    return TestClient(create_app()).get("/api/v1/docs")


def test_it_describes_the_api_without_asking_for_anything(page):
    assert page.status_code == 200
    assert "/api/v1/documents" in page.text  # inside the page: its policy forbids it to fetch


def test_it_is_kept_apart_from_the_app(page):
    policy = {part.split()[0]: part.split()[1:] for part in page.headers["content-security-policy"].split("; ")}
    assert policy["sandbox"] == ["allow-scripts"]  # allow-same-origin would give it the sign-in token
    assert policy["default-src"] == ["'none'"]
    assert "connect-src" not in policy


def test_the_web_server_adds_no_second_policy_to_it():
    from pathlib import Path

    folder = Path(__file__).resolve().parents[2] / "infrastructure/docker/nginx"
    assert '/api/v1/docs "";' in (folder / "nginx.conf").read_text()
    assert "Content-Security-Policy $content_security_policy always;" in (folder / "headers.conf").read_text()


def test_api_responses_are_not_stored_in_caches(page):
    assert page.headers["cache-control"] == "no-store"
    from app.main import create_app

    live = TestClient(create_app()).get("/health/live")
    assert live.headers["cache-control"] == "no-store"


def test_docs_and_openapi_are_disabled_in_production(monkeypatch):
    from app import main
    from app.core.config import Settings

    prod = Settings(
        _env_file=None,
        profile="production",
        jwt_secret="x" * 40,
        s3_secret_key="s3-" + "y" * 30,
    )
    monkeypatch.setattr(main, "get_settings", lambda: prod)
    client = TestClient(main.create_app())
    assert client.get("/api/v1/docs").status_code == 404
    assert client.get("/api/v1/openapi.json").status_code == 404
