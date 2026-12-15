"""S3-compatible object storage adapter (MinIO locally).

Buckets:
* originals - uploaded documents; written once, never overwritten (immutability)
* derived   - OCR artifacts and page renderings, keyed by processing run
* models    - packaged model artifacts referenced by the model registry
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass
from functools import lru_cache

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError, HTTPClientError
from botocore.exceptions import ConnectionError as BotoConnectionError

from app.core.config import Settings, get_settings

log = logging.getLogger(__name__)


class StorageError(RuntimeError):
    """Object storage is unavailable or an operation failed."""


class StorageUnreachable(StorageError):
    """Storage can't be reached or isn't ready: waiting helps, unlike for a missing object."""


class ObjectAlreadyExists(StorageError):
    pass


# Server errors S3 clients treat as temporary. MinIO answers 503 while it starts.
_TEMPORARY = {500, 502, 503, 504}


def _failure(message: str, exc: ClientError | BotoCoreError) -> StorageError:
    if isinstance(exc, ClientError):
        status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
        unreachable = status in _TEMPORARY
    else:
        unreachable = isinstance(exc, BotoConnectionError | HTTPClientError)
    return (StorageUnreachable if unreachable else StorageError)(message)


@dataclass(frozen=True)
class Buckets:
    originals: str
    derived: str
    models: str


class ObjectStorage:
    def __init__(self, settings: Settings) -> None:
        self.buckets = Buckets(
            settings.s3_bucket_originals, settings.s3_bucket_derived, settings.s3_bucket_models
        )
        self._client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url,
            region_name=settings.s3_region,
            aws_access_key_id=settings.s3_access_key,
            aws_secret_access_key=settings.s3_secret_key,
            config=Config(
                connect_timeout=settings.s3_connect_timeout_s,
                read_timeout=settings.s3_read_timeout_s,
                retries={"max_attempts": 3, "mode": "standard"},
                s3={"addressing_style": "path"},
                signature_version="s3v4",
            ),
        )

    # -- lifecycle -----------------------------------------------------------
    def ensure_buckets(self) -> None:
        for bucket in (self.buckets.originals, self.buckets.derived, self.buckets.models):
            try:
                self._client.head_bucket(Bucket=bucket)
            except ClientError:
                self._client.create_bucket(Bucket=bucket)
                log.info("created bucket", extra={"bucket": bucket})

    def ping(self) -> bool:
        try:
            self._client.head_bucket(Bucket=self.buckets.originals)
            return True
        except (ClientError, BotoCoreError):
            return False

    # -- objects -------------------------------------------------------------
    def put(
        self,
        bucket: str,
        key: str,
        data: bytes,
        content_type: str = "application/octet-stream",
        *,
        immutable: bool = False,
    ) -> None:
        """Write an object. With `immutable=True` an existing object is never replaced."""
        try:
            if immutable and self.exists(bucket, key):
                raise ObjectAlreadyExists(f"{bucket}/{key} already exists")
            self._client.put_object(Bucket=bucket, Key=key, Body=data, ContentType=content_type)
        except (ClientError, BotoCoreError) as exc:
            raise _failure(f"put failed for {bucket}/{key}", exc) from exc

    def get(self, bucket: str, key: str) -> bytes:
        try:
            # Closed also when reading fails: the connection goes back to the pool.
            with closing(self._client.get_object(Bucket=bucket, Key=key)["Body"]) as body:
                return body.read()
        except (ClientError, BotoCoreError) as exc:
            raise _failure(f"get failed for {bucket}/{key}", exc) from exc

    def exists(self, bucket: str, key: str) -> bool:
        try:
            self._client.head_object(Bucket=bucket, Key=key)
            return True
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in {"404", "NoSuchKey", "NotFound"}:
                return False
            raise _failure(f"head failed for {bucket}/{key}", exc) from exc
        except BotoCoreError as exc:
            raise _failure(f"head failed for {bucket}/{key}", exc) from exc

    def keys(self, bucket: str, prefix: str) -> Iterator[str]:
        try:
            paginator = self._client.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
                yield from (o["Key"] for o in page.get("Contents", []))
        except (ClientError, BotoCoreError) as exc:
            raise _failure(f"list failed for {bucket}/{prefix}", exc) from exc

    def delete_prefix(self, bucket: str, prefix: str) -> int:
        deleted = 0
        try:
            paginator = self._client.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
                keys = [{"Key": o["Key"]} for o in page.get("Contents", [])]
                if keys:
                    answer = self._client.delete_objects(Bucket=bucket, Delete={"Objects": keys})
                    # The request succeeds even when some objects couldn't be deleted.
                    if errors := answer.get("Errors"):
                        codes = ", ".join(sorted({e.get("Code", "unknown") for e in errors}))
                        raise StorageError(f"delete failed for {len(errors)} object(s) under "
                                           f"{bucket}/{prefix}: {codes}")
                    deleted += len(keys)
        except (ClientError, BotoCoreError) as exc:
            raise _failure(f"delete failed for {bucket}/{prefix}", exc) from exc
        return deleted


@lru_cache
def get_storage() -> ObjectStorage:
    return ObjectStorage(get_settings())


_UUID = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"


# Key conventions live in one place so that deletion covers everything.
def original_key(document_id: str, sha256: str) -> str:
    return f"documents/{document_id}/original/{sha256}"


def derived_prefix(document_id: str) -> str:
    return f"documents/{document_id}/"


def document_of_key(key: str) -> str | None:
    match = re.match(rf"documents/({_UUID})/", key)
    return match[1] if match else None


def run_prefix(document_id: str, run_id: str) -> str:
    return f"documents/{document_id}/runs/{run_id}/"


def run_of_key(key: str) -> tuple[str, str] | None:
    """(document id, run id) of a key under `run_prefix`."""
    match = re.match(rf"documents/({_UUID})/runs/({_UUID})/", key)
    return (match[1], match[2]) if match else None


def ocr_artifact_key(document_id: str, run_id: str) -> str:
    return f"{run_prefix(document_id, run_id)}ocr.json"


def page_image_key(document_id: str, run_id: str, page: int) -> str:
    return f"{run_prefix(document_id, run_id)}pages/{page:04d}.png"
