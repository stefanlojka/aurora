from __future__ import annotations

import pytest

from tests.failures.stack import ENV_FILE, Stack, save_logs, small_document


@pytest.fixture(scope="session")
def stack() -> Stack:
    if not ENV_FILE.exists():
        pytest.exit("the disposable stack isn't running: use `make failure-test`", returncode=3)
    stack = Stack()
    # A broken stack would make every fault look like the cause.
    assert stack.finish(stack.upload(small_document()), 60)["status"] == "IN_REVIEW"
    return stack


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    report = yield
    if report.failed and ENV_FILE.exists():
        save_logs(item.name)
    return report
