"""An installation with PostgreSQL 17 moves to 19 without losing anything. Run with `make failure-test`."""

from __future__ import annotations

import re
import subprocess
import time

import pytest

from tests.failures.stack import ROOT, compose, run_script, small_document
from tests.failures.test_restore import approve, snapshot

VOLUME = "aurora-check_postgres-data"
OLD_IMAGE = re.search(r"^OLD_IMAGE=(\S+)$", (ROOT / "scripts/upgrade-database.sh").read_text(), re.MULTILINE).group(1)


def docker(*args: str, stdin: str = "") -> str:
    done = subprocess.run(["docker", *args], input=stdin, capture_output=True, text=True, timeout=300, check=False)  # noqa: S603, S607
    assert done.returncode == 0, f"docker {' '.join(args[:3])}: {done.stderr[-500:]}"
    return done.stdout


def in_volume(command: str) -> str:
    return docker("run", "--rm", "--user", "postgres", "--volume", f"{VOLUME}:/v", "--entrypoint", "sh", OLD_IMAGE,
                  "-euc", command)


def go_back_to_17() -> None:
    """Put the stack's data into a PostgreSQL 17 database, laid out as before the change."""
    dump = compose("exec", "-T", "postgres", "pg_dump", "-U", "aurora", "--no-owner", "--no-privileges", "aurora")
    compose("stop")
    in_volume("rm -rf /v/19")
    docker("run", "--detach", "--name", "aurora-check-17", "--network", "none", "--user", "postgres",
           "--env", "POSTGRES_USER=aurora", "--env", "POSTGRES_PASSWORD=unused", "--env", "POSTGRES_DB=aurora",
           "--volume", f"{VOLUME}:/var/lib/postgresql/data", OLD_IMAGE)
    try:
        deadline = time.monotonic() + 60
        while subprocess.run(["docker", "exec", "aurora-check-17", "pg_isready", "-q", "-h", "127.0.0.1"],  # noqa: S607
                             check=False).returncode:
            assert time.monotonic() < deadline, docker("logs", "aurora-check-17")
            time.sleep(1)
        docker("exec", "--interactive", "aurora-check-17", "psql", "-X", "-q", "-v", "ON_ERROR_STOP=1",
               "-U", "aurora", "-d", "aurora", stdin=dump)
        docker("stop", "aurora-check-17")
    finally:
        docker("rm", "--force", "--volumes", "aurora-check-17")


def test_the_data_moves_from_postgresql_17_to_19(stack):
    document = stack.upload(small_document())
    assert stack.finish(document, 60)["status"] == "IN_REVIEW"
    approve(stack, document)
    before = snapshot(document)
    go_back_to_17()

    # Updated without the script: the server refuses, instead of starting with an empty database.
    with pytest.raises(AssertionError):
        compose("run", "--rm", "--no-deps", "-T", "postgres")
    assert in_volume("cat /v/PG_VERSION").strip() == "17"
    with pytest.raises(AssertionError, match="isn't upgraded yet"):
        run_script("upgrade-database.sh", "--remove-old")

    # A failed attempt leaves the old data alone, and what it left behind doesn't disturb the next.
    in_volume("mkdir -p /v/19/new && echo half > /v/19/new/PG_VERSION")
    assert "[upgrade] done" in run_script("upgrade-database.sh")
    # Stopped between the last two moves: the next run only finishes them.
    in_volume("mv /v/19/docker /v/19/new && touch /v/19/restored")
    assert "[upgrade] done" in run_script("upgrade-database.sh")
    assert "nothing to do" in run_script("upgrade-database.sh")

    compose("up", "--detach", "--wait", "--wait-timeout", "300", timeout=360)
    assert snapshot(document) == before
    assert compose("exec", "-T", "postgres", "psql", "-U", "aurora", "-d", "aurora", "-At", "-c",
                   "show server_version").startswith("19.")
    stack.assert_consistent(document, pages=1)
    # Jobs, search and the services' accounts work on the new server too.
    assert stack.finish(stack.upload(small_document()), 60)["status"] == "IN_REVIEW"

    assert in_volume("cat /v/17/docker/PG_VERSION").strip() == "17"
    run_script("upgrade-database.sh", "--remove-old")
    assert in_volume("ls /v").split() == ["19"]
