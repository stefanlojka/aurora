# ADR 0013: Least privilege in the deployment, mandatory HTTPS & internal TLS, pinned supply chain

- **Status:** accepted (2026-12-11); extended on 2026-12-13 to a database role and credentials of its own for every worker, and then for the API. Since 2026-12-15 there is no Redis and no `scheduler` ([ADR 0015](0015-postgresql-job-queue.md)): what this says about them, in decision 5 and the consequences, is history; the job queue is limited by the database roles.

## Context

The OCR worker runs native parsers (PDFium, Tesseract) on untrusted uploads ([threat model](../security/threat-model.md) T3). Before this decision every app container ran with Docker's default capabilities and a writable root filesystem. Each connected to PostgreSQL as the owner role, and Redis accepted clients without a password. A parser exploit would therefore have reached everything: user and API-key hashes, review decisions, and the queue.

The web UI was plain HTTP only. CI used actions pinned by tag, nothing proposed updates, and the images' operating-system packages were not scanned. Tags can be moved: in March 2026 the `aquasecurity/trivy-action` tags were replaced with credential stealers (GHSA-69fq-xp46-6x23).

## Decision

1. **Containers.** Our containers (api, workers, backup, init, web) run with `cap_drop: [ALL]`, `no-new-privileges` and a read-only root filesystem, plus a 256 MB `/tmp` tmpfs. PostgreSQL keeps its image's defaults, because its entrypoint changes user at start; it only gets `no-new-privileges`. Since 2026-12-15 MinIO, Prometheus, Grafana and MLflow are restricted like ours, and every container that keeps running has a memory limit, a log limit and a health check.
2. **OCR database role.** The OCR worker connects as `aurora_ocr`. This role has `SELECT` on documents, runs and stages, and since 2026-12-15 `UPDATE` only on the columns its work changes (before, on all of them, so it could have moved a document to another access group); `SELECT`/`INSERT`/`DELETE` on document pages; and `INSERT` on audit events, where it can read back only the new id. `init` creates the role and re-applies its grants on every start (`python -m app.cli ensure-db-roles`, `app/core/db_roles.py`), revoking everything first. Tables added later stay closed to the role until they are listed. **Since 2026-12-13 the other workers have roles too:**
   - `aurora_inference` works on documents, runs and stages, reads page text and the model registry, and writes predictions, fields and validation results. It can publish an approved result only while `AURORA_AUTO_APPROVE_STRAIGHT_THROUGH` is on: `init` adds those grants with the setting and removes them without it.
     Since 2026-12-14 it may also call `aurora_supplier_approvals`, which runs with the owner's rights and returns only how many invoices with a given vendor and IBAN people approved in a document's access group. Since 2026-12-16 it may also call `aurora_supplier_iban_is_new`, which returns only whether people approved invoices of this vendor there, but none with this IBAN. The worker still can't read approved results. No other role may call either. `init` closes them to everyone else on every start, because PostgreSQL opens new functions to all roles and a restore leaves access rights out.
   - `aurora_maintenance` recovers stuck runs, and for expired documents deletes the content and redacts the review decisions. It also reads and deletes the announcements of failed uploads.
   - Neither can read users or API keys, read or change past audit events, or change the model registry.

   **The API has one too, `aurora_api` (same day, [plan and results](../security/api-database-role.md)).** It uses every table, but changes only the columns its code changes. It can't reach beyond AURORA's tables, change the schema or past audit events, or change an existing user's password or email or a model's recorded checksum, metrics and gates. Only `init` and the database container itself use the owner role, which is a superuser.

   **Backups have `aurora_backup` (same day, [plan](../operations/backups.md)).** It reads every table and changes nothing, and the storage user `aurora-backup` likewise reads all three buckets. Both exist only once their passwords are set. The container that makes backups holds these two accounts and the public key, so it can't open a backup. It runs all the time to make one a day, as the owner of the backup folder instead of uid 10001.
3. **Tesseract's lifetime.** On Linux, Tesseract runs under `setpriv --pdeathsig KILL`, so a worker child killed at its hard time limit takes it along. Since 2026-12-15 the containers run with `init: true`, which collects the ended process.
4. **Credentials per service** (added the same day). The OCR worker gets no `.env`: it gets its own database and object-storage credentials and every non-secret setting by name. It gets no JWT secret; in demo and production a process without one can't sign or check tokens, and the API refuses to start without one. Each service has a MinIO user limited by a policy in `infrastructure/minio/policies/`. A one-shot `storage-users` job applies the policies before `init` on every start, with `mc` from the pinned MinIO image, so there is no new Python dependency. The root key stays with MinIO, `init` (buckets, model registration) and that job. **Since 2026-12-13 no long-running service gets `.env`:** each gets the non-secret settings by name (`x-settings` in `docker-compose.yml`) and only the credentials it uses. The JWT secret goes to the API alone. `tests/unit/test_compose_secrets.py` lists which services may hold each credential and fails for a new one that isn't listed.
5. **Redis password** (until 2026-12-15). Redis requires a password (`requirepass`), and the strict profiles refuse a Redis URL without one.
   **Since 2026-12-13 each service has its own Redis user** ([plan and results](../security/redis-accounts.md)), limited to the queues it adds to or takes from. The users are part of the Redis command in `docker-compose.yml`, not a mounted file: `make up` then recreates Redis when a right changes, and no file with passwords is needed. `REDIS_PASSWORD` is left to Redis itself, `init` and host tools.
6. **HTTPS always** (since 2026-12-16; until then optional). At the user's request the API answers only over HTTPS. nginx uses the certificate in `infrastructure/tls/` if there is one, otherwise one from AURORA's own authority (decision 8), so there is no state without encryption. HTTP on 8080 redirects pages to the configured `AURORA_PUBLIC_HOST` (default `localhost`, refusing unknown `Host` headers with `421` to prevent permanent open redirects) and refuses the API: a redirected program would send its password or key unencrypted first, each time, and nobody would notice. The API's own port is no longer published, `/api/v1/docs` and `/api/v1/openapi.json` are disabled when `AURORA_PROFILE=production`, and API responses set `Cache-Control: no-store`. `make dev-cert` is gone.
   Before: nginx served HTTPS on 8443 when `infrastructure/tls/` holds a certificate and key, and HTTP on 8080 then redirects to it with a 308. Without them it serves HTTP. With only one of the two files it refuses to start. `make dev-cert` creates a self-signed certificate for local use. Since 2026-12-15 TLS 1.2 accepts only ciphers with forward secrecy, and `AURORA_HSTS_SECONDS` turns on HSTS, which stays off by default: a browser applies it to a host name on every port, so on `localhost` it would cut off Grafana and other local programs.
7. **Networks** (added 2026-12-15). Before, all services shared one network with a way to the internet, so an exploited OCR worker could have sent documents anywhere.

   | Network | Who | Why |
   |---|---|---|
   | `web` | web, api | the only way in; the API also reaches a company's sign-in provider through it |
   | `data` | api, the one-shot jobs, PostgreSQL, MinIO | not internal: Docker opens no published port for a container on internal networks only, and PostgreSQL and MinIO publish theirs on 127.0.0.1 for the tests and local tools |
   | `workers` | the three workers, backup, PostgreSQL, MinIO, Prometheus | `internal`: no way out to the internet |
   | `monitoring` | Prometheus, Grafana, api | Grafana sends the alert emails |
   | `mlops` | MLflow (optional) | |

   `tests/unit/test_compose_networks.py` checks that the workers have only their own network and that it stays internal.
8. **Encryption between the services** (added 2026-12-16, [design and trial](../security/internal-tls.md)). AURORA has its own certificate authority, made by the one-shot service `certs` at the first start. A server's key is in a volume that only that server mounts, the authority's key in one that only `certs` mounts. The authority is valid only for the names of AURORA's servers and `localhost`, so its key couldn't be used to imitate another website to somebody who trusts it.
   - **PostgreSQL** refuses unencrypted connections from the network, and every client checks the server's certificate and name. Clients need settings only.
   - **The API** speaks only HTTPS; nginx and Prometheus check its certificate and name.
   - **An alert** comes 30 days before the end of a certificate that a server really shows, which the API asks for.
   - **MinIO** speaks only HTTPS, its console included. The strict profiles refuse an unencrypted address for the storage, except on the same machine.
9. **Supply chain.**
   - Actions are pinned by commit SHA.
   - Trivy runs from its release image, pinned by digest, and gets each image as a tarball rather than the Docker socket. It fails CI on HIGH and CRITICAL findings that have a fix.
   - Every image upgrades its OS packages when it is built (`apt-get upgrade`, `apk upgrade`), so a security fix doesn't wait for the base image to be rebuilt. The first scan found 9 HIGH findings in each Python image and 78 (3 CRITICAL) in the web image, which was on nginx 1.27, a line no longer rebuilt. On 1.30, 6 remained in nginx itself: `nginxinc/nginx-unprivileged` hadn't been rebuilt since 2026-10-19, so it lacked two nginx security releases the official image had. The web image is now built on the official `nginx:1.30-alpine` (the stable line), with its own `nginx.conf` to run as uid 101 on a read-only filesystem.
   - **Pinned by digest since 2026-12-15:** every base image (`python:3.14-slim`, `node:24-slim`, `nginx:1.30-alpine`) and every service image (PostgreSQL, Prometheus, Grafana, and Redis while it ran; MinIO already was), in `docker-compose.yml` and CI. A unit test fails on an image without a digest.
   - **Tesseract and its language data are pinned exactly** (`tesseract-ocr` and `libtesseract5` `5.5.0-1+b1`, `tesseract-ocr-eng` and `-swe` `1:4.1.0-2`), because the OCR measurements were made with them. CI checks the engine version and the language files' SHA-256 in the built image (`scripts/check_ocr_engine.py`). Everything else is still upgraded at build time. When Debian replaces a pinned version, the OCR image stops building; that is the moment to measure the OCR again ([plan](../operations/python-3.14-and-base-images.md#decision-the-debian-packages), option A).
   - **Python 3.14 since 2026-12-15** (was 3.12, chosen without a recorded reason). Moved together with the digests, and checked against the 3.12 images: the same predictions and OCR results, no slower ([result](../operations/python-3.14-and-base-images.md#result-2026-12-15)).
   - Dependabot proposes updates for actions, npm, base images and compose images after a 7-day cooldown, as new digests too. It proposes only patch releases for nginx, and no new Python minor or Node major (see `.github/dependabot.yml`).
   - Python updates stay manual: a re-lock (`make lock`) and a model evaluation.
   - **Python packages are checked against their SHA-256 since 2026-12-15.** Until then the locks held versions only, so a file replaced on the package index would have been installed.
     - pip can check hashes or install a project from its folder, not both at once. `scripts/install.py` therefore installs the packages by name, with versions and hashes from the locks, and then AURORA without its dependencies. One lock serves every image; a hashed file per image wasn't needed.
     - It accepts only ready-built packages, because building one runs its code. The build backend, setuptools, is checked too.
     - Tried in a container: a wrong hash for a dependency of a dependency, a wrong hash for setuptools, and a package missing from the lock are each refused. Every image got the same packages as before.
     - **Not covered:** `editorconfig-checker` (development and CI only) has no ready-built package, and its build downloads a program that nothing checks. `pip-audit` and `pip-tools` are pinned by version only. The hashes show that a package is the one that was locked, not that it was harmless then.

## Alternatives considered

- **Optional HTTPS.** This was the first decision, because browsers warn about a generated certificate. The user chose HTTPS only on 2026-12-16. The warning remains until a user trusts the authority, and the browser tests ignore it for `localhost`.
- **Serving the API's documentation page as before.** It loads scripts from a public website. On its own port it was apart from the app; at the app's address those scripts could have read the sign-in token.
- **Giving `init` only the secrets it uses.** It creates the accounts of every other service, so it needs nearly all of them, and it stops after a few seconds. It keeps the whole `.env`.
- **A TLS-terminating proxy as a separate service** (Caddy, Traefik). It adds a service only to do what nginx, already the edge, can do.
- **Per-request database roles or row-level security.** This was rejected in ADR 0008 for the API. Per-service roles give most of the containment for workers without that complexity.
- **Leaving the API on the owner role.** This was the first decision, because the API serves every table and a role would exclude "little beyond changing the schema". That was wrong: the owner is a superuser, so a flaw in the API could have run programs in the database container, and it could have switched off the trigger that protects the audit trail.
- **`aquasecurity/trivy-action` or `setup-trivy`.** These are the tags that were hijacked; a digest-pinned image doesn't depend on a mutable tag.
- **Dependabot for Python.** A one-line bump in `pyproject.toml` would disagree with `constraints.txt`, and ML upgrades change the trained model. pip-audit reports known vulnerabilities weekly instead.

## Consequences

- An OCR parser exploit can no longer:
  - read credentials or review data from PostgreSQL, or change or delete audit events;
  - reach the owner database password, the JWT secret or the root storage key;
  - delete or list stored documents, or read models;
  - write to the image's filesystem or use capabilities.

  It can still change document statuses and page text, read originals and overwrite derived files. Since 2026-12-15 it has no way to the internet.
- An exploited inference or maintenance worker can't reach accounts, the signing secret, another service's credentials or the audit trail. It can still change document statuses, and the maintenance worker can delete stored documents: that is its job.
- An attacker who can run SQL through the API can still read everything in AURORA's tables, and add an admin user or an API key, because the admin pages need that. The API also holds the JWT secret. It can make stages ready in the queue, as uploads do.
- A feature that touches a table in a new way from a worker or the API fails with "permission denied" until `app/core/db_roles.py` grants it. The integration tests run the API and each worker's stages as their roles.
- Anything that writes outside `/tmp` now fails with "Read-only file system" ([runbook](../operations/runbook.md#start-stop-upgrade)).
- An existing `.env` needs `AURORA_OCR_DB_PASSWORD` and the `AURORA_*_S3_SECRET_KEY` values added, and since 2026-12-13 `AURORA_API_DB_PASSWORD`, `AURORA_INFERENCE_DB_PASSWORD` and `AURORA_MAINTENANCE_DB_PASSWORD`. (The Redis passwords it once needed are ignored since 2026-12-15.) Compose stops with an error that names the missing one.
- Between services, all database, storage and API traffic is encrypted with TLS verified against AURORA's internal CA (decision 8); only internal worker metrics endpoints (`:9101`–`:9104`) remain HTTP on the internal `workers` network. There is no HSTS by default.
- **The first `make up` after the change of networks recreates every container.** Volumes and data stay.
- A newly published, fixable HIGH or CRITICAL vulnerability in a base image turns CI red until the image is rebuilt or the finding is accepted in `.trivyignore` with a reason. The scan runs on every push, and every Monday on freshly built images (CI is scheduled weekly).
- Upgrading OS packages at build time makes images less reproducible: the same commit can build different package versions on different days. The base image tags already float, so this doesn't lose a guarantee the build had. Since 2026-12-15 the base images are pinned by digest and Tesseract exactly, so what still varies is the security-relevant rest of the Debian packages.
