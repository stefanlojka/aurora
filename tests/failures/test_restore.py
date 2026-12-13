"""A backup is restored (scripts/backup.sh and scripts/restore.sh), run with `make failure-test`."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest

from tests.failures.stack import DIR, ENV_FILE, SCRIPT, compose, query, run_script, small_document


def answer_key_script(answer: str | None) -> tuple[int, str]:
    """Run scripts/backup-key.sh like a person who saves the key and pastes it back, or who
    pastes something else. Returns the exit code and the private key it showed."""
    with subprocess.Popen([str(SCRIPT), "script", "backup-key.sh"], text=True, stdin=subprocess.PIPE,  # noqa: S603
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as script:
        shown = next(line.strip() for line in script.stdout if line.strip().startswith("AGE-SECRET-KEY-"))
        script.stdin.write(f"{answer or shown}\n")
        script.stdin.close()
        script.stdout.read()
    return script.returncode, shown


@pytest.fixture(scope="module")
def private_key(stack) -> str:
    """Backups are switched on as in a deployment whose .env is older than they are."""
    older = "".join(line for line in ENV_FILE.read_text().splitlines(keepends=True)
                    if not line.startswith("AURORA_BACKUP_"))
    ENV_FILE.write_text(older)
    code, shown = answer_key_script("not the key")
    assert (code, ENV_FILE.read_text()) == (1, older)
    code, private = answer_key_script(None)
    assert code == 0 and private != shown
    added = ENV_FILE.read_text().removeprefix(older)
    assert re.fullmatch(r"AURORA_BACKUP_DB_PASSWORD=\w{40}\nAURORA_BACKUP_S3_SECRET_KEY=\w{40}\n"
                        r"AURORA_BACKUP_PUBLIC_KEY=age1\w{58}\n", added)
    assert ENV_FILE.stat().st_mode & 0o777 == 0o600
    with pytest.raises(AssertionError, match="There is a key already"):
        run_script("backup-key.sh")
    compose("up", "--detach", "--wait")  # creates the read-only accounts
    return private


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


def make_backup() -> str:
    """The path of a new encrypted backup, inside the stack's own folder."""
    path = Path(run_script("backup.sh").split("[backup] done: ")[1].strip())
    assert path.read_bytes().startswith(b"age-encryption.org/v1")
    return f"backups/{path.name}"


def snapshot(document: str) -> dict:
    """What has to be the same after a restore: every table's rows, and every stored file."""
    tables = [name for [name] in query("select tablename from pg_tables where schemaname = 'public' order by 1", document)]
    rows = " union all ".join(f"select '{t}', count(*), md5(string_agg(x::text, '' order by x::text)) from {t} x"  # noqa: S608
                              for t in tables)
    files = compose("exec", "-T", "minio", "sh", "-c", """
        export MC_CONFIG_DIR=/tmp/mc MC_HOST_s="http://$MINIO_ROOT_USER:$MINIO_ROOT_PASSWORD@localhost:9000"
        for bucket in aurora-originals aurora-derived aurora-models; do mc ls --recursive --json "s/$bucket"; done""")
    return {"rows": query(rows, document),
            "files": sorted((f["key"], f["size"], f["etag"]) for f in map(json.loads, files.splitlines()))}


def test_a_backup_from_before_an_update_can_be_restored(stack, private_key):
    """The newer version has the table result_changes, which refers to documents and isn't in the
    backup. Restoring must remove it, and the migration that follows must create it again."""
    data = small_document()
    document = stack.upload(data)
    assert stack.finish(document, 60)["status"] == "IN_REVIEW"
    approve(stack, document)
    go_back_to("0003")
    try:
        backup = make_backup()
    finally:
        update()
    later = stack.upload(small_document())
    stack.finish(later, 60)
    with stack.client("admin") as admin:
        assert admin.delete(f"/documents/{document}", params={"reason": "restore test"}).status_code == 200
        assert latest_change(admin, document) == ("withdrawn", "deleted")

    run_script("restore.sh", backup, "--yes", stdin=private_key)

    with stack.client("admin") as admin:
        restored = admin.get(f"/documents/{document}/content")
        assert (restored.status_code, restored.content) == (200, data)
        assert admin.get(f"/documents/{later}").status_code == 404  # uploaded after the backup
        assert latest_change(admin, document) == ("approved", None)
    stack.assert_consistent(document, pages=1)


def test_a_backup_restores_into_an_empty_system(stack, private_key):
    """Everything is lost, as on a new machine: the database, the files and the services' accounts."""
    document = stack.upload(small_document())
    assert stack.finish(document, 60)["status"] == "IN_REVIEW"
    approve(stack, document)
    backup = make_backup()
    before = snapshot(document)
    # The models too: the fresh installation below trains its own, with other content.
    assert any(name.endswith("/model.joblib") for name, _, _ in before["files"])

    compose("down", "--volumes")
    compose("up", "--detach", "--wait", "--wait-timeout", "600", timeout=660)
    with stack.client("admin") as admin:
        assert admin.get(f"/documents/{document}").status_code == 404
    run_script("restore.sh", backup, "--yes", stdin=private_key)

    assert snapshot(document) == before
    stack.assert_consistent(document, pages=1)
    # It also works: the restored database and the restored model belong together.
    assert stack.finish(stack.upload(small_document()), 60)["status"] == "IN_REVIEW"


def test_a_wrong_key_or_a_damaged_backup_changes_nothing(stack, private_key):
    document = stack.upload(small_document())
    stack.finish(document, 60)
    intact = DIR / make_backup()
    damaged, cut_off = DIR / "backups" / "damaged.tar.age", DIR / "backups" / "cut-off.tar.age"
    data = bytearray(intact.read_bytes())
    cut_off.write_bytes(data[:len(data) // 2])
    data[len(data) // 2] ^= 1
    damaged.write_bytes(data)
    other_key = next(line for line in compose("run", "--rm", "--no-deps", "-T", "--entrypoint", "age-keygen",
                                              "backup").splitlines() if line.startswith("AGE-SECRET-KEY-"))
    before, started = snapshot(document), compose("ps", "--format", "{{.Name}} {{.ID}}")
    for backup, key in ((intact, other_key), (intact, "nonsense"), (damaged, private_key), (cut_off, private_key)):
        with pytest.raises(AssertionError, match="Nothing was changed"):
            run_script("restore.sh", str(backup), "--yes", stdin=key)
    assert snapshot(document) == before
    assert compose("ps", "--format", "{{.Name}} {{.ID}}") == started
    assert list((DIR / "backups").glob(".restore*")) == []  # nothing decrypted is left behind


def test_the_backup_service_cannot_open_its_own_backups_or_change_data(stack, private_key):
    backup = DIR / make_backup()
    shell = ("run", "--rm", "--no-deps", "-T", "--entrypoint", "sh", "backup", "-c")
    assert private_key not in compose(*shell, "env")
    with pytest.raises(AssertionError, match="identit"):
        compose(*shell, f"age --decrypt /backups/{backup.name}")
    with pytest.raises(AssertionError, match="permission denied"):
        compose(*shell, "psql -c 'delete from documents'")


def test_no_backup_is_made_without_a_key(stack, private_key):
    existing = sorted((DIR / "backups").iterdir())
    settings = ENV_FILE.read_text()
    try:
        ENV_FILE.write_text(f"{settings}AURORA_BACKUP_PUBLIC_KEY=\n")
        with pytest.raises(AssertionError, match="make backup-key"):
            run_script("backup.sh")
    finally:
        ENV_FILE.write_text(settings)
    assert sorted((DIR / "backups").iterdir()) == existing
