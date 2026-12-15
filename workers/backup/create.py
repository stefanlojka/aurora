"""Write one encrypted backup of the database and the object storage into /backups.

A backup is a tar archive that is encrypted while it is written, so nothing readable reaches
the disk: the database dump in parts, every object, and the SHA-256 of each of them as the last
file. The service holds only the public key and read-only accounts, so it can make backups but
can't open one or change any data.

The database comes first. An object stored after that has no row in the backup, which is
harmless; one deleted after it is missing, like after a deletion.

Usage: python -m workers.backup.create     (scripts/backup.sh runs it; workers.backup.service daily)
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import os
import re
import signal
import subprocess
import sys
import tarfile
import time
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from pathlib import Path

from app.core.storage import ObjectStorage, StorageError, StorageUnreachable, get_storage
from workers.backup import folder

PUBLIC_KEY = re.compile(r"age1[02-9ac-hj-np-z]{58}")
# The database connection comes from PGHOST, PGUSER, PGPASSWORD and PGDATABASE.
DUMP = ("pg_dump", "--format=custom")
ENCRYPT = ("age", "--encrypt", "--recipient")
# A tar entry needs its size first, so the dump is split into parts that fit in memory.
PART_BYTES = 16 * 1024 * 1024


class BackupError(RuntimeError):
    """No backup was written; the message says why."""


def dump_parts(command: Sequence[str]) -> Iterator[bytes]:
    with subprocess.Popen(command, stdout=subprocess.PIPE) as dump:  # noqa: S603 - fixed command
        assert dump.stdout is not None
        try:
            while part := dump.stdout.read(PART_BYTES):
                yield part
        except BaseException:  # also SIGTERM, and a reader that gives up
            dump.kill()  # otherwise leaving this block waits until the dump is done
            raise
    if dump.returncode:
        raise BackupError(f"{command[0]} failed (exit code {dump.returncode})")


def stored_objects(storage: ObjectStorage) -> Iterator[tuple[str, bytes]]:
    buckets = storage.buckets
    for bucket in (buckets.originals, buckets.derived, buckets.models):
        for key in storage.keys(bucket, ""):
            try:
                data = storage.get(bucket, key)
            except StorageUnreachable:
                raise
            except StorageError:
                if storage.exists(bucket, key):
                    raise
                continue  # deleted since it was listed
            yield f"{bucket}/{key}", data


def write_archive(out, storage: ObjectStorage, dump: Sequence[str]) -> int:
    """Write the tar archive to a stream and return the number of objects in it."""
    sums: list[str] = []
    objects = 0
    with tarfile.open(fileobj=out, mode="w|") as tar:
        def add(name: str, data: bytes) -> None:
            entry = tarfile.TarInfo(name)
            entry.size, entry.mode, entry.mtime = len(data), 0o600, int(time.time())
            tar.addfile(entry, io.BytesIO(data))
            sums.append(f"{hashlib.sha256(data).hexdigest()}  {name}\n")

        with contextlib.closing(dump_parts(dump)) as parts:
            for number, part in enumerate(parts):
                add(f"postgres.dump.{number:06d}", part)
        if not sums:
            raise BackupError(f"{dump[0]} wrote nothing")
        # Also for an empty bucket, so that a restore empties it.
        for bucket in (storage.buckets.originals, storage.buckets.derived, storage.buckets.models):
            entry = tarfile.TarInfo(f"objects/{bucket}")
            entry.type, entry.mode = tarfile.DIRTYPE, 0o700
            tar.addfile(entry)
        for name, data in stored_objects(storage):
            add(f"objects/{name}", data)
            objects += 1
        add("SHA256SUMS", "".join(sums).encode())
    return objects


def create(target: Path, public_key: str, storage: ObjectStorage, *,
           dump: Sequence[str] = DUMP, encrypt: Sequence[str] = ENCRYPT) -> tuple[Path, int]:
    """Write one backup. It gets its final name only when it is complete."""
    if not PUBLIC_KEY.fullmatch(public_key):
        raise BackupError("AURORA_BACKUP_PUBLIC_KEY is missing or not an age public key: run "
                          "`make backup-key`. Nothing is ever backed up unencrypted.")
    if not folder.is_connected(target):
        raise BackupError("the container doesn't see the prepared backup folder. Is the disk connected, and "
                          "is the folder shared with Docker? `make backup` prepares a new folder")
    final = target / folder.name_for(datetime.now(UTC))
    partial = target / folder.partial_for(final.name)
    try:
        out = open(os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb")  # noqa: SIM115
    except OSError as exc:
        raise BackupError(f"can't write to the backup folder: {exc.strerror}") from exc
    try:
        with out:
            age = subprocess.Popen([*encrypt, public_key], stdin=subprocess.PIPE, stdout=out)  # noqa: S603
            assert age.stdin is not None
            try:
                objects = write_archive(age.stdin, storage, dump)
                age.stdin.close()
            except BaseException:
                age.kill()  # otherwise it would end the file properly, as if it were complete
                with contextlib.suppress(OSError):  # what is still buffered can't reach it any more
                    age.stdin.close()
                raise
            finally:
                age.wait()
            if age.returncode:
                raise BackupError(f"{encrypt[0]} failed (exit code {age.returncode})")
            os.fsync(out.fileno())
        partial.rename(final)
    except BrokenPipeError as exc:
        raise BackupError(f"{encrypt[0]} stopped early") from exc
    except OSError as exc:
        raise BackupError(f"can't write the backup: {exc.strerror or exc}") from exc
    finally:
        partial.unlink(missing_ok=True)
    return final, objects


def main() -> int:
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # so that `docker stop` cleans up too
    try:
        path, objects = create(folder.TARGET, os.environ.get("AURORA_BACKUP_PUBLIC_KEY", ""), get_storage())
    except (BackupError, StorageError) as exc:
        print(f"[backup] no backup was made: {exc}", file=sys.stderr)
        return 1
    print(f"[backup] {objects} objects, {path.stat().st_size / 1e6:.1f} MB", file=sys.stderr)
    print(path.name)  # for scripts/backup.sh
    return 0


if __name__ == "__main__":
    sys.exit(main())
