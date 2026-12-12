# API overview

The contract of record is the generated OpenAPI document:

- Interactive: `http://localhost:8000/api/v1/docs`
- Machine-readable: `GET /api/v1/openapi.json`

This page explains the parts the schema does not capture well: authentication, authorization semantics, errors and the integration contract.

## Authentication

| Client | How | Notes |
|---|---|---|
| Users (web UI) | `POST /api/v1/auth/token` with `{"email", "password"}`, then `Authorization: Bearer <JWT>` | HS256; issuer `aurora`, audience `aurora-api`; 60 min TTL; failed logins return a generic 401 and are audited. After 5 failures on an account within 15 minutes, or 20 from one client address, sign-in returns **429** with `Retry-After` for 15 minutes, even with the right password; an unknown email locks the same way. `POST /api/v1/auth/logout` (204) ends **every** session of the user. A token also stops working when an admin ends the user's sessions or deactivates the account. |
| Integration clients | `X-API-Key: <key>` | Keys are created by an admin (`POST /admin/users/{id}/api-keys`) and shown once. Only a SHA-256 hash is stored. Integration identities can't log in with a password. |

## Authorization

A request is allowed only if both checks pass:

1. The caller's **role** has the permission. Roles are admin, reviewer, reader and integration (`app/identity/policy.py`).
2. The document's **access group** is one of the caller's groups. Admins see all groups.

A document outside your groups returns **404**, the same as a document that doesn't exist. Lists, search, the review queue and the overview counts include only visible documents.

| Permission | admin | reviewer | reader | integration |
|---|:-:|:-:|:-:|:-:|
| upload | ✓ | ✓ | | ✓ |
| read, download | ✓ | ✓ | ✓ | |
| review (field decisions, reclassify, approve, reject) | ✓ | ✓ | | |
| reprocess | ✓ | ✓ | | |
| delete | ✓ | | | |
| models: read / manage | ✓ / ✓ | ✓ / | | |
| audit, users, failed runs, config | ✓ | | | |
| approved results (integration API) | ✓ | | | ✓ |

## Errors

Every error uses one envelope. Internal details never appear in it. Quote the `request_id`: it also appears in the logs and in the `X-Request-ID` response header.

```json
{"error": "not_found", "message": "Document not found", "details": {}, "request_id": "d823482bf1f34a158d534e79b264cf91"}
```

| Status | `error` | Typical cause |
|---|---|---|
| 401 | `unauthenticated` | missing or invalid token or key |
| 403 | `forbidden` | role lacks the permission |
| 404 | `not_found` | doesn't exist *or* isn't visible to you |
| 409 | `conflict` / `invalid_state` | duplicate upload (`details.existing_document_id`); approval with unresolved flagged fields or another action not allowed in the document's current state |
| 413 / 415 / 422 | `file_too_large` / `unsupported_file` / `validation_failed` | upload rejected; `details.reason` gives the cause (for example `encrypted_pdf`, `malformed_pdf`, `too_many_pages`) |

## Main resources

| Endpoint | Purpose |
|---|---|
| `POST /documents` (multipart: `file`, `access_group`) | Upload. Returns **202** with the document and `run_id`. Processing is asynchronous. |
| `GET /documents?q=&limit=&offset=` | `{items, total}`: visible documents, newest first (`limit` up to 200, default 50). `document_type` is set once a person has decided; `predicted_type` is the model's answer for the current run. |
| `GET /documents/search?q=&limit=&offset=` | `{items, total}`: full-text search over extracted text (PostgreSQL `websearch_to_tsquery`), with highlighted snippets; `limit` up to 100, default 20 |
| `GET /documents/{id}` | Metadata and status |
| `GET /documents/{id}/results` | Current run: classification, fields with confidence, page, span and boxes, validation, routing reasons |
| `GET /documents/{id}/history` | All runs, review decisions and audit events |
| `GET /documents/{id}/pages`, `…/pages/{n}/image`, `…/content` | Page list, rendered page PNG, original file (downloads are audited) |
| `POST /documents/{id}/reprocess` | New run (for example after a model promotion or a failure) |
| `DELETE /documents/{id}?reason=` | Delete content and personal data, keep the audit trail (admin) |
| `GET /review/queue?limit=&offset=` | `{items, total}`: documents in `IN_REVIEW` with reasons, flagged first, then oldest first (`limit` up to 200, default 50) |
| `POST /documents/{id}/review/fields/{field_id}` | `{"action": "confirm" \| "correct" \| "reject", "value"?, "comment"?}` |
| `POST /documents/{id}/review/classification` | Change the document type. Fields are aligned with the new type's schema (fields it lacks are dropped, its fields are added empty for the reviewer to fill); extraction is not re-run. |
| `POST /documents/{id}/review/approve`, `…/reject` | Final decision. Approve publishes the result to the integration API, replacing an earlier one. Reject withdraws an earlier result. |
| `GET /models`, `POST /models/{id}/promote`, `POST /models/rollback/{name}` | Registry: metrics, gates, evaluation report |
| `GET /admin/audit-events`, `/admin/failed-runs`, `/admin/users`, `/admin/config` | Administration (`/admin/users` shows `locked_until` for a locked account) |
| `POST /admin/users/{id}/unlock`, `…/revoke-sessions` | Lift a sign-in lock early; end all of a user's sessions. Both audited. |
| `GET /overview` | Counts by status, review backlog, recent activity |

## Integration API (versioned: `/api/v1/integration/v1/…`)

Only **approved** results are exposed, and only for the client's access groups. Each read is audited (`results.export`).

`GET /api/v1/integration/v1/results?since=<approved_at>&limit=100` returns results ordered by approval time. Poll with the returned `next_since` to fetch only new approvals. `GET /api/v1/integration/v1/documents/{id}/result` returns a single result.

A published result can disappear: reprocessing a document keeps its approved result, but rejecting or deleting the document removes it. The single-result endpoint then returns 404 and the list no longer includes it. The `since` listing doesn't announce removals, so a client that keeps copies should ask for a document again before acting on an old one.

```json
{
  "document_id": "33fcd76f-c393-4596-b3a9-3b870900754d",
  "external_filename": "invoice-invalid-iban.pdf",
  "access_group": "finance",
  "document_type": "invoice",
  "schema_version": "1.0",
  "fields": {
    "invoice_number": "INV352486", "invoice_date": "2024-12-01", "due_date": "2024-12-31",
    "vendor_name": "Rosendal Bygg AB", "total_amount": "359760.79", "currency": "SEK",
    "iban": "SE4550000000058398257466"
  },
  "approved_at": "2026-12-09T16:23:16.709699Z",
  "approval_mode": "human",
  "provenance": {
    "model_name": "document-classifier", "model_version": "1.1.0",
    "dataset_version": "synthetic-1.1.0-s42-ac3c4a39eb", "ruleset_version": "2026.1",
    "type_corrected": false, "run_id": "3cc74765-cb37-4297-9b6e-e046c0343ebe"
  }
}
```

Values are normalized: dates in ISO-8601, amounts as decimal strings, IBANs without spaces. `fields` holds the *final* values, after reviewer corrections. `approval_mode` is `human`, or `auto` when straight-through auto-approval is enabled. Compatibility: fields are added within a schema version; removing or renaming a field bumps `schema_version` and the path version.
