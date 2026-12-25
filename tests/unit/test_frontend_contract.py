"""The frontend's idea of the API (types.ts, and the API its screen tests simulate) against the API.

The screen tests in frontend/web-app/tests never reach a real API, so this is what keeps them
from passing against one that no longer exists.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import NoneType
from typing import get_args

import pytest
from starlette.routing import Match

from app.api import schemas
from app.documents.models import DocumentStatus
from app.identity.policy import ROLE_PERMISSIONS
from app.main import app

WEB = Path(__file__).resolve().parents[2] / "frontend" / "web-app"
TYPES = (WEB / "src" / "api" / "types.ts").read_text()

MODELS = {
    "Me": schemas.MeOut, "DocumentOut": schemas.DocumentOut, "Stage": schemas.StageOut, "Run": schemas.RunOut,
    "Prediction": schemas.PredictionOut, "Field": schemas.FieldOut, "ValidationRow": schemas.ValidationOut,
    "Approved": schemas.ApprovedOut, "Page": schemas.PageOut, "AuditEvent": schemas.AuditEventOut,
    "ReviewDecision": schemas.ReviewDecisionOut, "QueueItem": schemas.ReviewQueueItem,
    "ModelVersion": schemas.ModelVersionDetail, "UserOut": schemas.UserOut, "ApiKeyInfo": schemas.ApiKeyInfo,
    "SignInOptions": schemas.SignInOptions,
    "DocumentDetail": schemas.DocumentDetail, "Results": schemas.ResultsOut,
    "Suggestions": schemas.SuggestionsOut, "Suggestion": schemas.SuggestionOut, "History": schemas.HistoryOut,
    "FoundField": schemas.FoundField, "SearchHit": schemas.SearchHit, "SearchResults": schemas.SearchResults, "ReviewQueue": schemas.ReviewQueue,
}


def interface(name: str) -> dict[str, bool]:
    """Field name -> whether the frontend expects that it can be null or missing."""
    body = re.search(rf"^export interface {name} \{{(.*?)\}}$", TYPES, re.M | re.S).group(1)
    body = re.sub(r"\{[^{}]*\}", "object", re.sub(r"//.*", "", body))
    fields = re.findall(r"(?:^|;)\s*(\w+)(\??): ([^;]+)", body)
    return {field: bool(optional) or kind.strip().endswith("| null") for field, optional, kind in fields}


@pytest.mark.parametrize("name", MODELS)
def test_frontend_types_match_the_api(name):
    expected = interface(name)
    assert expected
    actual = {field: NoneType in get_args(info.annotation) for field, info in MODELS[name].model_fields.items()}
    assert expected == {field: nullable for field, nullable in actual.items() if field in expected}


def test_frontend_knows_every_document_status():
    union = re.search(r"DocumentStatus =(.*?);", TYPES, re.S).group(1)
    assert set(re.findall(r'"(\w+)"', union)) == {status.value for status in DocumentStatus}


def test_simulated_users_have_the_permissions_of_their_role():
    simulated = json.loads((WEB / "tests" / "permissions.json").read_text())
    assert {role: set(permissions) for role, permissions in simulated.items()} == {
        role.value: {permission.value for permission in permissions} for role, permissions in ROLE_PERMISSIONS.items()
    }


def test_every_simulated_call_exists_in_the_api():
    calls = set()
    for spec in (WEB / "tests").glob("*.spec.ts"):
        text = spec.read_text().replace("${DOC}", "/documents/doc-1")
        calls |= set(re.findall(r'\.on\(\s*["`](GET|POST|PATCH|DELETE) ([^"`]+)["`]', text))
    assert len(calls) > 20
    unknown = []
    for method, path in sorted(calls):
        path = re.sub(r"\$\{\w+\}", "results", path)
        scope = {"type": "http", "method": method, "path": f"/api/v1{path}", "headers": []}
        if not any(route.matches(scope)[0] is Match.FULL for route in app.routes):
            unknown.append(f"{method} {path}")
    assert unknown == []
