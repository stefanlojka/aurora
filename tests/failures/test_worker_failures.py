"""The OCR worker dies, freezes or runs out of time while it reads a document.

Run with `make failure-test`, which starts a disposable stack with a short lease (15 s instead
of 300 s) and stuck-run limit (1 min instead of 10). The reconciler runs every 60 s, so
recovery takes up to about 75 s plus the OCR itself. See docs/operations/failure-tests.md.
"""

from __future__ import annotations

import re
import time

from tests.failures.stack import Stage, compose, scan, scan_with_text, wait_until

RECOVERY = 180


def test_a_killed_process_loses_nothing(stack):
    document = stack.in_ocr()
    stack.signal_busy_child("SIGKILL")
    stack.assert_hit(document)
    assert stack.finish(document, RECOVERY)["status"] == "IN_REVIEW"
    assert stack.ocr(document) == Stage("succeeded", 2)
    stack.assert_consistent(document, pages=12)


def test_a_killed_worker_loses_nothing(stack):
    document = stack.in_ocr()
    compose("kill", "worker-ocr")
    try:
        stack.assert_hit(document)
        time.sleep(5)
    finally:
        compose("start", "worker-ocr")
    assert stack.finish(document, RECOVERY)["status"] == "IN_REVIEW"
    assert stack.ocr(document) == Stage("succeeded", 2)
    stack.assert_consistent(document, pages=12)


def test_a_worker_that_wakes_up_too_late_is_ignored(stack):
    """Frozen until the reconciler has given its stage away, it then finishes the old attempt."""
    document = stack.in_ocr()
    compose("pause", "worker-ocr")
    try:
        stack.assert_hit(document)
        wait_until(lambda: stack.ocr(document) == Stage("pending", 1), RECOVERY, "the lease to be taken back")
    finally:
        compose("unpause", "worker-ocr")
    assert stack.finish(document, RECOVERY)["status"] == "IN_REVIEW"
    assert stack.ocr(document) == Stage("succeeded", 2)
    wait_until(lambda: stack.log_entries("worker-ocr", "stale stage result discarded", document) == 1, 60,
               "the late result to be discarded")
    stack.assert_consistent(document, pages=12)


def test_a_process_that_never_answers_is_killed(stack):
    """A stopped process can't react to the soft limit, like a hung native library.

    Without the second reading, which would double the time per page: on CI's machine the retry
    then also ran out of its 20 s and the document failed. The OCR stops 15 s before the stage's
    limit (workers/ocr/tasks.py), so a limit of 35 s leaves it those 20 s."""
    with stack.ocr_time_limit(35, AURORA_OCR_SECOND_LANGUAGE=""):
        document = stack.in_ocr(pages=6)
        pid = stack.signal_busy_child("SIGSTOP")
        stack.assert_hit(document)
        assert stack.finish(document, RECOVERY)["status"] == "IN_REVIEW"
        assert stack.ocr(document) == Stage("succeeded", 2)
        # Killed 60 s after the limit, long after another process has done the work.
        wait_until(lambda: [line for line in compose("logs", "--no-log-prefix", "worker-ocr").splitlines()
                            if "killed at its hard time limit" in line and f'"pid": {pid}' in line],
                   120, "the frozen process to be killed")
        stack.assert_consistent(document, pages=6)


def test_a_second_reading_that_fails_leaves_the_document_processed(stack):
    """Every second reading fails, as with missing language data: the pages keep their first
    reading, the names get no warning about it, and the failure is logged and counted."""
    failed = 'aurora_ocr_second_readings_total{outcome="failed"}'
    with stack.ocr_setting("AURORA_OCR_SECOND_LANGUAGE", "xyz"):
        before = stack.ocr_metric(failed)
        document = stack.upload(scan(2))
        assert stack.finish(document, 120)["status"] == "IN_REVIEW"
        assert stack.ocr(document) == Stage("succeeded", 1)
        assert stack.log_entries("worker-ocr", "second reading failed", document) == 2
        assert stack.ocr_metric(failed) == before + 2
        stack.assert_consistent(document, pages=2)


def test_a_scans_own_text_that_cannot_be_checked_goes_to_review(stack):
    """The picture of every page fails to be read, as with missing language data: the document is
    processed with the text it brought, and its values say that nothing was compared."""
    failed = 'aurora_ocr_text_layer_checks_total{outcome="failed"}'
    with stack.ocr_setting("AURORA_OCR_LANGUAGE", "xyz"):
        before = stack.ocr_metric(failed)
        document = stack.upload(scan_with_text())
        assert stack.finish(document, 120)["status"] == "IN_REVIEW"
        assert stack.ocr(document) == Stage("succeeded", 1)
        assert stack.log_entries("worker-ocr", "own text couldn't be read", document) == 1
        assert stack.ocr_metric(failed) == before + 1
        stack.assert_consistent(document, pages=1)


def test_a_document_that_takes_too_long_fails_with_the_reason(stack):
    with stack.ocr_time_limit(2):
        document = stack.in_ocr()
        failed = stack.finish(document, 90)
        assert failed["status"] == "FAILED"
        # Whichever limit comes first: the OCR's own budget (here 1 s, the minimum), Tesseract's
        # timeout within it, or the stage's soft limit.
        assert re.search(r"time budget exceeded|tesseract timed out|StageTimeLimit", failed["failure_reason"])
        assert stack.ocr(document) == Stage("failed", 3)
    stack.reprocess(document)
    assert stack.finish(document, 90)["status"] == "IN_REVIEW"
    stack.assert_consistent(document, pages=12, runs=2)
