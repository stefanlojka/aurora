from __future__ import annotations

import pytest

from tests.failures.stack import ENV_FILE, Stack, small_document


@pytest.fixture(scope="session")
def stack() -> Stack:
    if not ENV_FILE.exists():
        pytest.exit("the disposable stack isn't running: use `make failure-test`", returncode=3)
    stack = Stack()
    # A broken stack would make every fault look like the cause.
    assert stack.finish(stack.upload(small_document()), 60)["status"] == "IN_REVIEW"
    return stack
