"""The database, the queue or object storage goes away while a document is read.

Run with `make failure-test`; see test_worker_failures.py for the shortened waiting times.

The documents have 6 pages, so that the OCR also ends during the outage on a slow machine. That
is when the worker needs the service.
"""

from __future__ import annotations

from tests.failures.stack import Stage, small_document

RECOVERY = 180
PAGES = 6


def assert_refused(response, error: str) -> None:
    assert (response.status_code, response.json()["error"]) == (503, error)


def assert_left_nothing(stack, data: bytes) -> None:
    """A refused upload left no document: otherwise the same file would count as a duplicate."""
    with stack.client() as client:
        again = stack.try_upload(client, data)
    assert again.status_code == 202, again.text
    assert stack.finish(again.json()["document"]["id"], 60)["status"] == "IN_REVIEW"


def test_a_database_outage_loses_nothing(stack):
    refused = small_document()
    with stack.client() as client:  # signed in before the outage
        document = stack.in_ocr(PAGES)
        with stack.outage("postgres"):
            assert_refused(stack.try_upload(client, refused), "database_unavailable")
    assert stack.finish(document, RECOVERY)["status"] == "IN_REVIEW"
    assert stack.ocr(document) == Stage("succeeded", 2)  # so the outage did interrupt attempt 1
    assert_left_nothing(stack, refused)
    stack.assert_consistent(document, pages=PAGES)


def test_a_queue_outage_loses_nothing(stack):
    """Uploads are accepted meanwhile, and the reconciler sends their messages later."""
    document = stack.in_ocr(PAGES)
    with stack.outage("redis"):
        stack.assert_hit(document)
        uploaded = stack.upload(small_document())
    assert stack.finish(document, RECOVERY)["status"] == "IN_REVIEW"
    assert stack.finish(uploaded, RECOVERY)["status"] == "IN_REVIEW"
    stack.assert_consistent(uploaded, pages=1)
    stack.assert_consistent(document, pages=PAGES)


def test_documents_wait_for_storage(stack):
    """Three ordinary attempts are over 15 s after the first error, which comes when the OCR is done.

    So the outage is longer than the others: a slow machine must still need a fourth attempt.
    """
    refused = small_document()
    with stack.client() as client:
        document = stack.in_ocr(PAGES)
        with stack.outage("minio", seconds=60):
            stack.assert_hit(document)
            assert_refused(stack.try_upload(client, refused), "storage_unavailable")
    assert stack.finish(document, RECOVERY)["status"] == "IN_REVIEW"
    assert stack.ocr(document).attempts > 3
    assert_left_nothing(stack, refused)
    stack.assert_consistent(document, pages=PAGES)
