# API overview

The contract of record is the generated OpenAPI document:

- To read: `https://localhost:8443/api/v1/docs`
- Machine-readable: `GET /api/v1/openapi.json`

The API answers only over HTTPS ([certificate](../operations/runbook.md#https)). Over HTTP it gives **403** and no data, whatever the request.

This page explains the parts the schema does not capture well: authentication, authorization semantics, errors and the integration contract.

## Authentication

| Client | How | Notes |
|---|---|---|
| Users (web UI) | `POST /api/v1/auth/token` with `{"email", "password"}`, then `Authorization: Bearer <JWT>` | HS256; issuer `aurora`, audience `aurora-api`; 60 min TTL; failed logins return a generic 401 and are audited. After 5 failures on an account within 15 minutes, or 20 from one client address, sign-in returns **429** with `Retry-After` for 15 minutes, even with the right password; an unknown email locks the same way. `POST /api/v1/auth/logout` (204) ends this session, the token it is called with; `POST /api/v1/auth/logout-everywhere` (204) ends **every** session of the user. A token also stops working when an admin ends the user's sessions or deactivates the account. |
| Users with a company account | `POST /api/v1/auth/oidc/start` answers with the provider's address (`url`) and sets a cookie. `POST /api/v1/auth/oidc/finish` with `{"code", "state"}` from the way back answers like `/auth/token` | 404 unless a provider is configured; `GET /api/v1/auth/options` says whether one is, and who may use a password (`all`, `admins`, `none`). [Details](../security/company-sign-in.md) |
| Integration clients | `X-API-Key: <key>` | Keys are created by an admin (`POST /admin/users/{id}/api-keys`) and shown once. A key works only for an integration client, and an admin can revoke it. Only a SHA-256 hash is stored. Integration identities can't log in with a password. |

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

Every error uses one envelope. Internal details never appear in it. Quote the `request_id`: it also appears in the logs and in the `X-Request-ID` response header. You can send your own in that header: up to 64 letters, digits, `.`, `_` and `-`. Anything else is replaced.

```json
{"error": "not_found", "message": "Document not found", "details": {}, "request_id": "d823482bf1f34a158d534e79b264cf91"}
```

| Status | `error` | Typical cause |
|---|---|---|
| 401 | `unauthenticated` | missing or invalid token or key |
| 403 | `forbidden` | role lacks the permission, or passwords are turned off |
| 403 | `no_account` | signed in with the company, but no active AURORA user belongs to that account |
| 404 | `not_found` | doesn't exist *or* isn't visible to you |
| 409 | `unknown_position` | `after` is higher than the newest change ([start over](#polling-for-changes)) |
| 409 | `conflict` / `invalid_state` | duplicate upload (`details.existing_document_id`); approval with unresolved flagged fields or another action not allowed in the document's current state |
| 413 / 415 / 422 | `file_too_large` / `unsupported_file` / `validation_failed` | upload rejected; `details.reason` gives the cause (for example `encrypted_pdf`, `malformed_pdf`, `too_many_pages`) |
| 429 | `too_many_requests` | sign-in is locked for a while; `Retry-After` says how long. The web server also answers 429, without this envelope, when one address sends more than 10 sign-in requests a second |
| 503 | `overloaded` / `database_unavailable` | too many requests at once (wait as long as `Retry-After` says), or the database can't be reached |
| 503 | `provider_unavailable` | the company's sign-in provider can't be reached or is set up wrong (the API's log says why) |

## Main resources

| Endpoint | Purpose |
|---|---|
| `POST /documents` (multipart: `file`, `access_group`) | Upload. Returns **202** with the document and `run_id`. Processing is asynchronous. |
| `GET /documents?status=&document_type=&limit=&offset=` | `{items, total}`: visible documents, newest first (`limit` up to 200, default 50). `document_type` is set once a person has decided; `predicted_type` is the model's answer for the current run. |
| `POST /documents/search` | `{"q", "limit"?, "offset"?}`, answered with `{items, total}`: search in page texts (PostgreSQL `websearch_to_tsquery`, with highlighted snippets), field values and file names. `fields` and `in_filename` say where the typed text was found as part of a value or the file name (from 4 characters on, without spaces); those results come first. `page_number` is null when the match isn't on a page. In page texts the search also finds other forms of the words and ignores accents; text in quotation marks must match exactly, apart from accents. Pages with the words as typed come first, then by `rank`. `q` has 2 to 200 characters, `limit` up to 100, default 20. A POST, so that the search text stays out of addresses, which web servers log |
| `GET /documents/{id}` | Metadata and status |
| `GET /documents/{id}/results` | Current run: classification, fields with confidence, page, span and boxes, validation, routing reasons. A field with the reason `field_likely_missed` has no value; its page, span and boxes are its label's |
| `GET /documents/{id}/history` | All runs, review decisions and audit events |
| `GET /documents/{id}/pages`, `…/pages/{n}/image`, `…/content` | Page list, rendered page PNG, original file (downloads are audited) |
| `POST /documents/{id}/reprocess` | New run (for example after a model promotion or a failure) |
| `POST /documents/{id}/delete` | `{"reason"}` (3 to 500 characters): delete content and personal data, keep the audit trail and the reason (admin). A POST for the same cause as the search: the reason is free text |
| `GET /review/queue?limit=&offset=` | `{items, total}`: documents in `IN_REVIEW` with reasons, flagged first, then oldest first (`limit` up to 200, default 50) |
| `POST /documents/{id}/review/fields/{field_id}` | `{"action": "confirm" \| "correct" \| "reject", "value"?, "comment"?}` |
| `POST /documents/{id}/review/classification` | Change the document type. The fields become those the new type's rules read while the document was processed, with their places and flags; a field someone has already decided keeps that decision if the new type has it ([details](../architecture/fields-after-a-type-change.md)). A receipt's shop can come from an earlier approved receipt instead, with the reason `shop_from_earlier_receipt` and no confidence; `raw_value` is what the page reads ([details](../architecture/receipt-shop-names.md)). For a document processed before migration 0017, the new fields are empty for the reviewer to fill in. |
| `POST /documents/{id}/review/approve`, `…/reject` | Final decision. Approve publishes the result to the integration API, replacing an earlier one. Reject withdraws an earlier result, which integration clients learn from `/changes`. |
| `GET /models`, `POST /models/{id}/promote`, `POST /models/rollback/{name}` | Registry: metrics, gates, evaluation report |
| `GET /admin/audit-events`, `/admin/failed-runs`, `/admin/users`, `/admin/config` | Administration (`/admin/users` shows `locked_until` for a locked account) |
| `POST /admin/users/{id}/unlock`, `…/revoke-sessions` | Lift a sign-in lock early; end all of a user's sessions. Both audited. |
| `GET /admin/users/{id}/api-keys`, `POST /admin/api-keys/{key_id}/revoke` | A client's keys without the secret: name, prefix, created, last used, revoked. Revoking one leaves the others working; audited. |
| `POST /admin/users/{id}/company-account` | `{"subject"}`: connect the user with a company account by its permanent id, or disconnect them with `null`. Ends their sessions; audited. |
| `GET /overview` | Counts by status, review backlog, recent activity |

## Integration API (versioned: `/api/v1/integration/v1/…`)

Only **approved** results are exposed, and only for the client's access groups. Each read is audited (`results.export`).

| Endpoint | Returns |
|---|---|
| `GET …/changes?after=<number>&limit=100` | **Recommended for polling.** Approved and withdrawn results, in order (`limit` up to 500) |
| `GET …/results?since=<approved_at>&limit=100` | Approved results only, ordered by approval time (`limit` up to 500). Continue with `next_since` |
| `GET …/documents/{id}/result` | One approved result, or 404 |

### Polling for changes

A published result can be withdrawn. `/changes` says so; `/results` just no longer includes it, so a client that polls `/results` must ask for a document again before it uses an older copy.

```json
{
  "items": [
    {"change": 41, "type": "approved", "document_id": "33fc…", "changed_at": "2026-12-13T16:23:16Z", "reason": null, "result": {"…": "a result, as shown below"}},
    {"change": 42, "type": "withdrawn", "document_id": "7b1e…", "changed_at": "2026-12-13T16:25:02Z", "reason": "rejected", "result": null}
  ],
  "next_after": 42,
  "has_more": false
}
```

1. Start with `after=0`.
2. Go through `items` in order. `approved`: store `result` in place of any earlier copy. `withdrawn`: stop using the copy; ignore it if you have none.
3. Save `next_after` together with the copies, and use it as `after` next time. While `has_more` is true, ask again at once.

| `reason` | What happened |
|---|---|
| `rejected` | A reviewer rejected the document after it was processed again. Don't rely on the values |
| `deleted` | An admin deleted the document. The values weren't necessarily wrong |
| `retention` | The retention period ended and AURORA deleted the document. The values weren't wrong |

What a reason means for your copy, for example whether you must delete it too, is your decision.

- Each document appears once, with its latest change. After a long break you get the current state, not every step in between. Numbers can have gaps.
- Processing a document again withdraws nothing: its approved result stays valid until the new decision.
- **Starting over is always safe:** read everything from `after=0`, then stop using copies that weren't listed as `approved`. Do this when you switch from `/results` to `/changes`, when your access groups change, and when AURORA's operator says it was restored from a backup.
- **409 `unknown_position`** means that `after` is higher than the newest number in your access groups, probably because of such a restore: start over. A restore can't always be noticed this way, so don't rely on the error alone.

### A result

```json
{
  "document_id": "33fcd76f-c393-4596-b3a9-3b870900754d",
  "external_filename": "invoice-invalid-iban.pdf",
  "access_group": "finance",
  "document_type": "invoice",
  "schema_version": "1.1",
  "fields": {
    "invoice_number": "INV352486", "invoice_date": "2024-12-01", "due_date": "2024-12-31",
    "vendor_name": "Rosendal Bygg AB", "total_amount": "359760.79", "currency": "SEK",
    "iban": "SE4550000000058398257466"
  },
  "approved_at": "2026-12-09T16:23:16.709699Z",
  "approval_mode": "human",
  "provenance": {
    "model_name": "document-classifier", "model_version": "1.1.0",
    "dataset_version": "synthetic-1.1.0-s42-ac3c4a39eb", "ruleset_version": "2026.4",
    "type_corrected": false, "run_id": "3cc74765-cb37-4297-9b6e-e046c0343ebe"
  }
}
```

Values are normalized: dates in ISO-8601, amounts as decimal strings, IBANs without spaces. `fields` holds the *final* values, after reviewer corrections. `approval_mode` is `human`, or `auto` when straight-through auto-approval is enabled. Compatibility: fields are added within a schema version. A new document type raises the number after the point in `schema_version`. Removing or renaming a field raises the number before it and the path version.

**Expect document types you don't know,** and set such results aside instead of failing. Version 1.1 (2026-12-22) added `receipt`, with `vendor_name`, `receipt_date`, `total_amount` and `currency`. A receipt's `currency` is `null` when the receipt prints none.
