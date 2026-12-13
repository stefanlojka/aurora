"""What a backup contains, and that a failed one leaves nothing behind (workers/backup/create.py).

`cat` takes the place of age here; the failure tests use the real one.
"""

from __future__ import annotations

import hashlib
import sys
import tarfile

import pytest

from app.core.storage import Buckets, StorageError, StorageUnreachable
from workers.backup import create as backup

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


def make(tmp_path, storage, **options):
    return backup.create(tmp_path, options.pop("key", KEY), storage,
                         **{"dump": dump_of(b"database"), "encrypt": CAT, **options})


def test_a_backup_holds_the_dump_every_object_and_their_checksums(tmp_path, monkeypatch):
    monkeypatch.setattr(backup, "PART_BYTES", 3)
    objects = {"originals/documents/1/original/a": b"pdf", "derived/documents/1/ocr.json": b"", "models/m/1.joblib": b"model"}
    path, count = make(tmp_path, FakeStorage(dict(objects)))
    assert (count, list(tmp_path.iterdir())) == (3, [path])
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
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("key", ["", "age1short", "AGE-SECRET-KEY-1" + "Q" * 58, f"{KEY}\n", f"-o/x {KEY}"])
def test_nothing_is_written_without_a_valid_public_key(tmp_path, key):
    with pytest.raises(backup.BackupError, match="make backup-key"):
        make(tmp_path, FakeStorage({}), key=key)
    assert list(tmp_path.iterdir()) == []


def test_an_unfinished_backup_is_never_taken_for_a_complete_one(tmp_path):
    seen = []

    class Watching(FakeStorage):
        def get(self, bucket, key):
            seen.extend(p.name for p in tmp_path.iterdir())
            return super().get(bucket, key)

    make(tmp_path, Watching({"originals/a": b"x"}))
    assert len(seen) == 1 and seen[0].startswith(".") and seen[0].endswith(".partial")


def test_a_folder_it_cannot_write_to_is_named_as_the_cause(tmp_path):
    with pytest.raises(backup.BackupError, match="backup folder"):
        make(tmp_path / "missing", FakeStorage({}))

