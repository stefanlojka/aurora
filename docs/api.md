# API

The full reference is generated: `https://localhost:8443/api/v1/docs` (off in production). The API answers only over HTTPS.

**Sign-in.** People: `POST /api/v1/auth/token` with `{"email", "password"}`, then `Authorization: Bearer <token>` (60 minutes). `/auth/logout` ends this session, `/auth/logout-everywhere` all of them. Integration clients: header `X-API-Key`, created by an admin.

## Permissions

| | admin | reviewer | reader | integration |
|---|:-:|:-:|:-:|:-:|
| upload | ✓ | ✓ | | ✓ |
| read, download | ✓ | ✓ | ✓ | |
| review, reprocess | ✓ | ✓ | | |
| delete; manage models; audit, users, failed runs, configuration | ✓ | | | |
| see models | ✓ | ✓ | | |
| approved results | ✓ | | | ✓ |

A document outside your access groups answers 404, like one that doesn't exist.

## Errors

```json
{"error": "not_found", "message": "Document not found", "details": {}, "request_id": "d823…"}
```

| Status | `error` |
|---|---|
| 401, 403, 404 | `unauthenticated`; `forbidden`, `no_account`; `not_found` |
| 409 | `conflict` (duplicate: `details.existing_document_id`), `invalid_state`, `unknown_position` |
| 413, 415, 422 | `file_too_large`, `unsupported_file`, `validation_failed` (`details.reason`) |
| 429 | `too_many_requests`: wait as long as `Retry-After` says |
| 503 | `overloaded`, `database_unavailable`, `storage_unavailable`, `provider_unavailable` |

**Suggestions:** `GET` and `POST /documents/{id}/review/suggestions` show and ask for a [connected language model's](ai-ml.md#connecting-a-language-model) type and values. A value with a `doubt` (`date_order` or `lost_marks`) comes with an `other` one to choose from. While `type_open` is true, `POST …/review/classification` with the suggested or the current type decides about it. `available` is false when there is none, or the document may not be sent.

Free text (search words, reasons) goes in the request body, never in the address, because web servers log addresses.

## Integration (`/api/v1/integration/v1`)

| Endpoint | Returns |
|---|---|
| `GET /changes?after=<number>&limit=100` | **Use this for polling:** approved and withdrawn results, in order |
| `GET /results?since=<approved_at>&limit=100` | Approved results only |
| `GET /documents/{id}/result` | One approved result, or 404 |

1. Start with `after=0` and go through `items` in order. `approved`: store `result` over any earlier copy. `withdrawn`: stop using the copy. `reason` is `rejected`, `deleted` or `retention`.
2. Save `next_after` and use it next time. While `has_more` is true, ask again at once.
3. Each document appears once, with its latest change. Starting over from `after=0` is always safe; then stop using copies that weren't listed as `approved`.
4. Start over when your access groups change, after AURORA was restored from a backup, and on 409 `unknown_position`.

### A result

```json
{"document_id": "33fc…", "external_filename": "invoice.pdf", "access_group": "finance",
 "document_type": "invoice", "schema_version": "1.1",
 "fields": {"invoice_number": "INV352486", "invoice_date": "2024-12-01", "total_amount": "359760.79", "currency": "SEK"},
 "approved_at": "2026-12-09T16:23:16Z", "approval_mode": "human",
 "provenance": {"model_name": "document-classifier", "model_version": "1.1.20", "type_corrected": false, "run_id": "3cc7…"}}
```

Values are normalised: ISO dates, amounts as decimal strings, IBANs without spaces, sort codes as `10-20-30`. New fields can appear at any time. A new document type raises the number after the point in `schema_version`; a removed or renamed field raises the one before it, and the path version. **Set results of types you don't know aside** instead of failing.
