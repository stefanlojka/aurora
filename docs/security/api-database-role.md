# Plan: a restricted database account for the API

**Status: done (2026-12-13).** The API connects as `aurora_api`. The sections up to the steps describe the situation before the change.

## Goal

The API is the only long-running service that still connects to PostgreSQL with the owner account. It gets its own account, `aurora_api`, which can do only what the API's code does. The three workers already work this way ([ADR 0013](../adr/0013-deployment-hardening-and-supply-chain.md)).

## Why, although ADR 0013 decided against it

ADR 0013 says such an account "would exclude little beyond changing the schema", because the API uses every table. Two facts, checked on 2026-12-13, change that:

1. **The owner account is a superuser.** The PostgreSQL image creates `POSTGRES_USER` that way (`rolsuper` is true in the running database). A flaw in the API, such as an SQL injection, would therefore reach beyond AURORA's tables: a superuser can run programs in the database container, read its files and create accounts.
2. **The audit trail is protected by a trigger, and its owner can switch the trigger off.** The test suite does exactly that to clean up. For the API, "append-only" is a rule it could lift itself.

| An attacker who can run SQL through the API | Today | With `aurora_api` |
|---|---|---|
| Runs programs or reads files in the database container | yes | no |
| Changes or deletes audit events | yes, after switching off the trigger | no |
| Drops or alters tables, creates database accounts | yes | no |
| Changes a model's recorded checksum, metrics or gate results | yes | no |
| Changes the password or email of an existing user | yes | no |
| Reads documents, results and password hashes | yes | **yes** |
| Adds an admin user or an API key, or changes roles | yes | **yes**: the admin pages need it |

The last two rows stay open. An attacker who controls the whole API process also has the JWT secret and can sign tokens for any user; this plan doesn't change that.

## What the account may do

Every statement the API ran during the integration tests was recorded, by table and column, and compared with the code. Anything not listed is refused.

| Table | Read | Add | Delete | Change only these columns |
|---|---|---|---|---|
| `users` | yes | yes | | `role`, `access_groups`, `is_active`, `token_version`, `oidc_issuer`, `oidc_subject` (the last two since migration 0008) |
| `api_keys` | yes | yes | | `last_used_at`, `revoked_at` (since 2026-12-15, to revoke a key) |
| `ended_sessions` (added with migration 0007) | yes | yes | yes | |
| `login_throttle` | yes | yes | yes | `window_started_at`, `failures`, `locked_until` |
| `documents` | yes | yes | | `status`, `document_type`, `failure_reason`, `current_run_id`, `filename`, `deleted_at`, `deletion_reason`, `updated_at` |
| `processing_runs` | yes | yes | | `status`, `routing` (since 2026-12-15, to remove a deleted document's texts) |
| `stage_executions` | yes | yes | | |
| `document_pages` | yes | | yes | |
| `classification_predictions` | yes | | yes | |
| `extracted_fields` | yes | yes | yes | `status`, `final_value`, `reviewed_by`, `reviewed_at` |
| `type_readings` (added with migration 0017) | yes | | yes | |
| `validation_results` | yes | yes | yes (since 2026-12-15, when a document is deleted) | |
| `review_decisions` | yes | yes | | `before`, `after`, `comment` (cleared when a document is deleted) |
| `approved_results` | yes | yes | yes | `superseded_at` |
| `result_changes` (added with migration 0004) | yes | yes | | `change`, `kind`, `reason`, `changed_at` |
| `pending_uploads` (added with migration 0005) | yes | yes | yes | |
| `model_versions` | yes | | | `stage`, `promoted_at`, `promoted_by` |
| `audit_events` | yes | yes | | |

**The first recording wasn't enough.** No integration test created a user, changed a role or access groups, issued an API key over HTTP, or deleted a document that had review decisions, so those rights came from reading the code. Step 1 added these tests. With them, the recording matches this table exactly.

## Design

- **Same mechanism as the workers.** `API_GRANTS` in `app/core/db_roles.py`, with `AURORA_API_DB_PASSWORD` and the setting `api_db_role`. `init` creates the account and resets its rights on every start. No migration and no change to the API's own code are expected.
- **The owner account stays with** PostgreSQL itself, `init` (migrations, accounts, model registration) and the restore script, which runs inside the database container. Backups have a read-only role of their own since 2026-12-13. `POSTGRES_PASSWORD` leaves the API's environment.
- **The whole integration suite calls the API as `aurora_api`.** The test client gets sessions from the restricted account, while the tests' own setup keeps the owner. A new feature without its rights then fails in the tests and not in production.
- **Rights per column, not only per table.** With whole-table rights, the checksum, password and email rows above would stay open. The cost is one line in `db_roles.py` when the API starts to change a new column.

## Risks

| Risk | Handling |
|---|---|
| A missing right breaks a rarely used page with a 500 | Step 1 adds the missing tests; then the whole suite, the browser tests and the failure tests run with the account |
| **Restoring an older backup.** A restore replaces the tables together with their access rights, and a backup made before this change has none for `aurora_api`. The API would be refused everything | `init` sets the rights again after the restore: `restore.sh` starts the services with `docker compose up`, which runs `init` first. Tried with an older backup in [step 3](#result-of-step-3) |
| An existing `.env` lacks the new password | Compose stops with an error that names it, as for the workers. The runbook gets the command |
| Going back | Use the previous version; the owner account still works. The unused account does no harm |

## Steps

Each step is its own commit.

1. **Tests for the admin paths that have none** (done 2026-12-13), still with the owner account: create a user and sign in with it, change role and access groups, issue an API key and use it, delete a reviewed document.
2. **The account and its rights** (done 2026-12-13, [result](#result-of-step-2)), with the integration suite using it, and tests for what it must be refused: the rows marked "no" above, plus reading or changing `alembic_version`.
3. **Switch the deployment** (done 2026-12-13, [result](#result-of-step-3)): `docker-compose.yml`, `.env.example`, the settings and the test that lists who holds which credential. Try an upgrade from the current version and a restore of an older backup on the disposable stack (`scripts/check-stack.sh`), then run the browser and failure tests there. Update ADR 0013 (the rejected alternative and why that changed), the [threat model](threat-model.md), the [runbook](../operations/runbook.md) and the [to-do list](../todo.md).

### Result of step 2

- The API's own code didn't change. `API_GRANTS` holds the table above.
- All integration tests call the API as an account with these rights, under the test-only name `aurora_api_test`.
- 37 statements the API must not run are each tried and refused for lack of rights, not by the audit trigger (`tests/integration/test_api_db_role.py`). They cover every "no" in the first table.
- **The list holds nothing unneeded.** Each of its 57 single rights (a column counts as one) was removed in turn. Every time, at least one integration test failed with "permission denied".
- A new table needs an entry in `API_GRANTS`, or a test fails.

### Result of step 3

Tried on the disposable stack on 2026-12-13, with the version before this step and nine sample documents.

| Tried | Result |
|---|---|
| New version without the new password in `.env` | Compose refuses and names `AURORA_API_DB_PASSWORD` |
| Upgrade with the runbook's command | `init` created the account. The API connected as `aurora_api`, and documents and users were still there |
| Who holds the owner password | only `postgres` and `init` |
| Restoring a backup made before the upgrade, without rights for `aurora_api` | `init` ran again and restored the rights. The counts of documents, fields, audit events and users matched the backup |
| Restoring a backup made after the upgrade | the same |

After each of these, uploading and deleting a document and creating, changing, unlocking and signing out a user worked over HTTP, and no service logged a denied permission.

On a fresh stack, all 7 browser tests and all 8 failure tests passed with the API connected as `aurora_api`.

## Done when

- All integration, browser and failure tests pass with the API connected as `aurora_api`.
- Every "no" in the first table is proven by a test that tries it.
- Removing any single right from the list makes at least one test fail, so the list holds nothing unneeded.
- `POSTGRES_PASSWORD` is held only by `postgres` and `init`.
- An older backup restores into a working system.

## Not included

- **A separate account for user administration.** It would close the last row of the first table, but the API would need two connections and a split of its code.
- **Row-level security,** rejected in [ADR 0008](../adr/0008-authentication-and-document-authorization.md).
- **The shared Redis password.** It was the other half of the to-do item and got its own plan ([redis-accounts.md](redis-accounts.md), 2026-12-13). Redis itself went on 2026-12-15 ([ADR 0015](../adr/0015-postgresql-job-queue.md)).
- **An owner account that isn't a superuser.** After this change only `init` and the database container use it.
