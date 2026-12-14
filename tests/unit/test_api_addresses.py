"""Web servers log addresses, so the API takes free text in the request body only (threat model, T4)."""

from __future__ import annotations

from app.main import app

# Text parameters that hold a fixed word, a code or an id, never something a person wrote.
CODES = {"status", "document_type", "name", "resource_type", "resource_id", "action"}


def test_no_address_holds_free_text():
    parameters = [
        (parameter["name"], kind)
        for methods in app.openapi()["paths"].values()
        for operation in methods.values()
        for parameter in operation.get("parameters", []) if parameter["in"] == "query"
        for kind in parameter["schema"].get("anyOf", [parameter["schema"]])
    ]
    text = {name for name, kind in parameters if kind.get("type") == "string" and "format" not in kind}
    assert text == CODES
