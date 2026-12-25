# Security and governance

## Access

- Every request needs the role's permission **and** the document's access group ([table](api.md#permissions)). The filter is part of every query, search included. Admins see all groups.
- Passwords are hashed with Argon2id. 5 failures on an account or 20 from an address lock sign-in for 15 minutes. Signing out ends the session on the server.
- API keys are shown once and stored as a hash. They work only for integration clients.
- **Company sign-in (OpenID Connect)** is off until configured, and hasn't been tried with a real provider. AURORA creates no users from it. Settings: `AURORA_OIDC_ISSUER`, `_CLIENT_ID`, `_CLIENT_SECRET`, `_REDIRECT_URL` (`https://<host>/signed-in`), `_SUBJECT_CLAIM`, `_REQUIRED_ACR`, and `AURORA_PASSWORD_SIGN_IN` (`all`, `admins`, `none`). With `admins`, keep one administrator who never uses the company sign-in, for when the provider is down.

## Audit

The audit table is append-only (database trigger), and no service's role can change it. It records uploads, reading, downloads, searches, predictions, decisions, exports, deletions and administration.

- Reading a document is recorded once per person and document in 15 minutes; a search with the documents it showed, never its words.
- It holds no document text and no typed text, because it can't be corrected later.

## Data protection

- Only synthetic or suitably licensed data; never commit real personal data or secrets.
- Logs carry ids, never document text. Emails, IBANs, personal numbers and tokens are masked.
- Documents are deleted after `AURORA_RETENTION_DAYS`; the audit trail stays.
- All connections are encrypted except metrics. **Storage isn't encrypted at rest** by AURORA.
- No outside AI service is used unless the operator connects one. Then a document's whole text goes there when a reviewer asks for it. This needs `AURORA_LLM_EXTERNAL=true`, HTTPS and the document's access group in `AURORA_LLM_GROUPS`, and the audit log records who sent which document to which service and model. AURORA can't delete what the service keeps.
- A model trained on approved documents is confidential: it can hold parts of names.

## Threats

| | Threat | Main protection | What remains |
|---|---|---|---|
| T1, T2 | Reading other groups' documents | Access check in every query, 404, tests | One group per document; no masking of single fields |
| T3 | Malicious files | Type by content; 15 MB, 30 pages, 40 megapixels; parsed in a process without secrets, files or network, and by an OCR worker with its own narrow rights | A flaw in PDFium, Pillow or Tesseract could reach what the OCR worker may read and write |
| T4 | Personal data in logs | No text in logs, masking, free text only in request bodies | Unusual formats can slip through |
| T5 | Stolen credentials | Hashes, lockout, short tokens, strict start-up checks | No second factor for AURORA passwords; a script injection could read the token |
| T6 | Tampering with jobs | Queue in the database, leases, fencing, one role per service | The OCR worker can create inference work |
| T7 | Changing the audit trail | Trigger and roles | The database owner could; only `init` and the database have that password |
| T8 | Swapped or poisoned model | SHA-256 check before loading, admin-only promotion | Loading a model runs code, so the registry must be trusted |
| T9 | Unsafe exports | Approved results only, normalised values, every read audited | Receivers must treat values as data |
| T10 | Overload | Limits on size, time, attempts and requests at once | No upload quota per user |
| T11 | Instructions hidden in a document | Only a connected language model could follow them. It gets no tools, its answer must name values that stand on a page or one of AURORA's types, and a person decides about each | It can be led to a wrong type, or a wrong value that is on the page |
| T15 | The suggestions worker, which can reach outside, leaks documents | It parses no files, has no storage access, and its database role reads page texts, with the words that may have lost å, ä, ö or é, and answers questions, nothing else | It can read the page text of every document |
| T12 | Attacks on the web page | HTTPS only, strict policy headers | A first visit over HTTP, unless `AURORA_HSTS_SECONDS` is set |
| T13 | Data a deletion misses | Announced uploads, daily cleanup | A failed upload's file can stay about 25 hours, and about 5 weeks in backups |
| T14 | Text a scan hides | Its own text is compared with its picture | Hidden text in PDFs that aren't scans |
