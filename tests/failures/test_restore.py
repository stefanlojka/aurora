"""A backup is restored (scripts/backup.sh and scripts/restore.sh), run with `make failure-test`."""

from __future__ import annotations

from tests.failures.stack import compose, run_script, small_document


def go_back_to(version: str) -> None:
    compose("run", "--rm", "-T", "init", "alembic", "-c", "backend/alembic.ini", "downgrade", version)


def update() -> None:
    """What `make up` does with the database: migrate, then give the services their rights."""
    compose("run", "--rm", "-T", "init")


def approve(stack, document: str) -> None:
    with stack.client() as reviewer:
        for field in reviewer.get(f"/documents/{document}/results").json()["fields"]:
            if field["status"] == "pending" and field["review_reasons"]:
                decided = reviewer.post(f"/documents/{document}/review/fields/{field['id']}",
                                        json={"action": "confirm" if field["value"] else "reject"})
                assert decided.status_code == 200, decided.text
        approved = reviewer.post(f"/documents/{document}/review/approve", json={})
    assert approved.status_code == 200, approved.text


def latest_change(admin, document: str) -> tuple | None:
    listed = admin.get("/integration/v1/changes", params={"limit": 500})
    assert listed.status_code == 200, listed.text
    return next(((c["type"], c["reason"]) for c in listed.json()["items"] if c["document_id"] == document), None)


def test_a_backup_from_before_an_update_can_be_restored(stack):
    """The newer version has the table result_changes, which refers to documents and isn't in the
    backup. Restoring must remove it, and the migration that follows must create it again."""
    data = small_document()
    document = stack.upload(data)
    assert stack.finish(document, 60)["status"] == "IN_REVIEW"
    approve(stack, document)
    go_back_to("0003")
    try:
        run_script("backup.sh", "restore-check")
    finally:
        update()
    later = stack.upload(small_document())
    stack.finish(later, 60)
    with stack.client("admin") as admin:
        assert admin.delete(f"/documents/{document}", params={"reason": "restore test"}).status_code == 200
        assert latest_change(admin, document) == ("withdrawn", "deleted")

    run_script("restore.sh", "restore-check", "--yes")

    with stack.client("admin") as admin:
        restored = admin.get(f"/documents/{document}/content")
        assert (restored.status_code, restored.content) == (200, data)
        assert admin.get(f"/documents/{later}").status_code == 404  # uploaded after the backup
        assert latest_change(admin, document) == ("approved", None)
    stack.assert_consistent(document, pages=1)
