"""The API's code waits for the database and the storage, so it has to run in threads: in an
`async` function it would stop every other request meanwhile."""

from __future__ import annotations

import inspect
import io

import pytest
from fastapi import UploadFile

from app.api.routers import admin, auth, documents, integration, models, review, system
from app.core.errors import FileTooLarge

ROUTERS = (admin, auth, documents, integration, models, review, system)


def test_no_endpoint_runs_on_the_main_loop():
    endpoints = [route.endpoint for module in ROUTERS for route in module.router.routes]
    assert len(endpoints) > 30
    assert [e.__name__ for e in endpoints if inspect.iscoroutinefunction(e)] == []


def test_an_upload_may_be_as_large_as_the_limit_and_no_larger():
    assert documents._read_limited(UploadFile(io.BytesIO(b"12345")), 5) == b"12345"
    with pytest.raises(FileTooLarge):
        documents._read_limited(UploadFile(io.BytesIO(b"123456")), 5)
