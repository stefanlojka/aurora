# ADR 0003: PostgreSQL for metadata and state, S3-compatible object storage for files

- **Status:** accepted (2026-12-09)

## Context

The system stores two kinds of data. Binary documents are immutable, up to 15 MiB, and include derived page images. Relational data (users, runs, predictions, fields, review decisions, audit) needs transactions, constraints and authorization-filtered queries. Users also need to search the extracted text.

## Decision

- **PostgreSQL 17** holds all metadata, workflow state and the audit log. The schema is managed by Alembic, and CI checks it for drift. An append-only trigger protects `audit_events`.
- **Full-text search in PostgreSQL.** A generated `tsvector` column on `document_pages` and `websearch_to_tsquery` serve search, with `ts_headline` for snippets. Since 2026-12-14 accents are ignored, and a word also matches the beginning of other words, after it is shortened to its English and Swedish stem ([plan and measurements](../architecture/search.md)). The same query looks for the typed text in field values and file names, without an index so far. Authorization is applied in the same SQL query.
- **Object storage through the S3 API** (boto3), with three buckets:
  - `originals`: `documents/{id}/original/{sha256}`, written once.
  - `derived`: `documents/{id}/runs/{run}/…`, per processing run (page PNGs and `ocr.json` with word boxes).
  - `models`: model packages.
- **MinIO** serves S3 locally. MinIO no longer publishes community images on Docker Hub, so compose uses the **Chainguard build of the same AGPL server, pinned by digest**. Any S3-compatible store works through configuration alone (`AURORA_S3_ENDPOINT_URL`).

## Alternatives considered

- **Files in PostgreSQL (`bytea` or large objects):** one store to back up, but it bloats the database and its WAL and makes streaming downloads harder.
- **Local filesystem volume:** simplest, but not shareable between containers on several hosts and not representative of cloud deployments.
- **Elasticsearch or OpenSearch for search:** better relevance and analyzers, but another stateful service that would have to duplicate document-level authorization. Not justified at this scale.
- **`minio/minio:latest`:** unpinned and no longer maintained on Docker Hub.

## Consequences

- Backups need two coordinated steps, `pg_dump` and a bucket mirror. Both are scripted (`scripts/backup.sh`, `scripts/restore.sh`), end up in one encrypted file since 2026-12-13 ([plan](../operations/backups.md)), and a test restores them into an empty system on every push. A document without its file would break downloads, so restore always replaces both.
- A file without a document is a copy that nobody sees and no deletion reaches. An upload therefore announces its file in `pending_uploads` before storing it, and saving the document removes the announcement in the same transaction (since 2026-12-13, [plan](../operations/stray-uploads.md)). A daily job deletes the files whose announcement stayed ([ADR 0014](0014-scheduled-retention-and-maintenance-worker.md)).
- Deletion must cover both stores. `delete_document` removes the original, all derived objects and personal data in the database, and keeps the audit trail.
- The pages are indexed without any language (text search configuration `aurora`: `simple` without accents). Only the query knows word forms, so a page's language doesn't matter, but some unrelated words match too ("party" finds "partial"). Pages with the typed words come first, and quotation marks search exactly. The configuration and the extension `unaccent` are part of the database, so its backups contain them.
