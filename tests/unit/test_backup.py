"""What a backup contains, and that a failed one leaves nothing behind (workers/backup/create.py).

`cat` takes the place of age here; the failure tests use the real one.
"""

from __future__ import annotations

import hashlib
import sys
import tarfile
import time

import pytest

from app.core.storage import Buckets, StorageError, StorageUnreachable
from workers.backup import create as backup
from workers.backup import folder

KEY = "age1" + "q" * 58
CAT = ("sh", "-c", "cat")  # ignores the key, which follows as $0


class FakeStorage:
    buckets = Buckets("originals", "derived", "models")

    def __init__(self, objects: dict[str, bytes | Exception], listed: tuple[str, ...] = ()):
        self.objects = objects
        self.listed = [*objects, *listed]

    def keys(self, bucket, prefix):
        return (name.split("/", 1)[1] for name in self.listed if name.startswith(f"{bucket}/{prefix}"))

    def get(self, bucket, key):
        data = self.objects.get(f"{bucket}/{key}", StorageError("gone"))
        if isinstance(data, Exception):
            raise data
        return data

    def exists(self, bucket, key):
        return f"{bucket}/{key}" in self.objects


def dump_of(data: bytes, code: int = 0) -> tuple[str, ...]:
    return (sys.executable, "-c", f"import sys; sys.stdout.buffer.write({data!r}); sys.stdout.flush(); sys.exit({code})")


def files_in(path) -> dict[str, bytes]:
    with tarfile.open(path) as tar:
        return {m.name: tar.extractfile(m).read() for m in tar if m.isfile()}


@pytest.fixture
def tmp_path(tmp_path):
    """A prepared backup folder (scripts/backup-folder.sh)."""
    (tmp_path / folder.MARKER).touch()
    return tmp_path


def written(target) -> list:
    return [path for path in target.iterdir() if path.name != folder.MARKER]


def make(tmp_path, storage, **options):
    return backup.create(tmp_path, options.pop("key", KEY), storage,
                         **{"dump": dump_of(b"database"), "encrypt": CAT, **options})


def test_a_backup_holds_the_dump_every_object_and_their_checksums(tmp_path, monkeypatch):
    monkeypatch.setattr(backup, "PART_BYTES", 3)
    objects = {"originals/documents/1/original/a": b"pdf", "derived/documents/1/ocr.json": b"", "models/m/1.joblib": b"model"}
    path, count = make(tmp_path, FakeStorage(dict(objects)))
    assert (count, written(tmp_path)) == (3, [path])
    assert path.name.startswith("aurora-") and path.name.endswith("Z.tar.age")
    assert path.stat().st_mode & 0o777 == 0o600
    files = files_in(path)
    sums = files.pop("SHA256SUMS").decode()
    assert files == {"postgres.dump.000000": b"dat", "postgres.dump.000001": b"aba", "postgres.dump.000002": b"se",
                     **{f"objects/{name}": data for name, data in objects.items()}}
    assert dict(reversed(line.split("  ")) for line in sums.splitlines()) == {
        name: hashlib.sha256(data).hexdigest() for name, data in files.items()}


def test_an_empty_bucket_is_in_the_backup_so_that_a_restore_empties_it(tmp_path):
    path, _ = make(tmp_path, FakeStorage({}))
    with tarfile.open(path) as tar:
        assert [m.name for m in tar if m.isdir()] == ["objects/originals", "objects/derived", "objects/models"]


def test_an_object_deleted_meanwhile_is_left_out(tmp_path):
    path, count = make(tmp_path, FakeStorage({"originals/kept": b"x"}, listed=("originals/gone",)))
    assert count == 1
    assert "objects/originals/gone" not in files_in(path)


@pytest.mark.parametrize("failure", [
    {"storage": {"originals/a": StorageUnreachable("down")}},
    {"storage": {"originals/a": StorageError("refused")}},
    {"dump": dump_of(b"half of it", code=1)},
    {"dump": dump_of(b"")},
    {"dump": ("no-such-program",)},
    {"encrypt": ("sh", "-c", "cat; exit 1")},
    {"encrypt": ("sh", "-c", "exit 0")},
    {"encrypt": ("no-such-program",)},
], ids=["storage down", "object refused", "dump fails", "dump is empty", "no pg_dump", "age fails",
        "age ends early", "no age"])
def test_a_failed_backup_leaves_nothing_behind(tmp_path, failure):
    storage = FakeStorage({"originals/big": b"x" * 2_000_000} | failure.pop("storage", {}))
    with pytest.raises((backup.BackupError, StorageError)):
        make(tmp_path, storage, **failure)
    assert written(tmp_path) == []


@pytest.mark.parametrize("key", ["", "age1short", "AGE-SECRET-KEY-1" + "Q" * 58, f"{KEY}\n", f"-o/x {KEY}"])
def test_nothing_is_written_without_a_valid_public_key(tmp_path, key):
    with pytest.raises(backup.BackupError, match="make backup-key"):
        make(tmp_path, FakeStorage({}), key=key)
    assert written(tmp_path) == []


def test_an_unfinished_backup_is_never_taken_for_a_complete_one(tmp_path):
    seen = []

    class Watching(FakeStorage):
        def get(self, bucket, key):
            seen.extend(p.name for p in written(tmp_path))
            return super().get(bucket, key)

    make(tmp_path, Watching({"originals/a": b"x"}))
    assert len(seen) == 1 and seen[0].startswith(".") and seen[0].endswith(".partial")


def test_a_read_only_folder_is_named_as_the_cause(tmp_path):
    tmp_path.chmod(0o500)
    try:
        with pytest.raises(backup.BackupError, match="can't write to the backup folder: Permission denied"):
            make(tmp_path, FakeStorage({}))
    finally:
        tmp_path.chmod(0o700)


def test_a_folder_without_its_marker_is_not_used(tmp_path):
    """What the container sees when the disk isn't connected: an empty folder it can write to."""
    (tmp_path / folder.MARKER).unlink()
    with pytest.raises(backup.BackupError, match="Is the disk connected"):
        make(tmp_path, FakeStorage({}))
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("stop", [GeneratorExit, SystemExit])
def test_a_dump_is_ended_when_nobody_reads_it_any_more(monkeypatch, stop):
    """Without this, leaving waits for pg_dump, and Docker kills the service before it cleans up."""
    monkeypatch.setattr(backup, "PART_BYTES", 1)
    slow = (sys.executable, "-c", "import sys, time; sys.stdout.write('ab'); sys.stdout.flush(); time.sleep(30)")
    started = time.monotonic()
    parts = backup.dump_parts(slow)
    assert next(parts) == b"a"
    if stop is GeneratorExit:
        parts.close()
    else:
        with pytest.raises(SystemExit):
            parts.throw(SystemExit(143))
    assert time.monotonic() - started < 10
