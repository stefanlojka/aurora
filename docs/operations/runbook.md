# Operations runbook

This runbook covers the single-host Docker Compose deployment ([diagrams §7](../architecture/diagrams.md#7-deployment-docker-compose-single-host)). Requirements are in [06-infrastructure-operations.md](../06-infrastructure-operations.md).

## Prerequisites

- Docker Engine or Desktop with Compose v2. `--wait` is used, so use a recent version; tested with Compose 5.8.
- About 4 GB of RAM for the containers and 3 GB of disk for images.
- For development outside containers: Python 3.14 (Homebrew: `brew install python@3.14`), Node 24, and `tesseract` with English and Swedish language data (Debian: `tesseract-ocr-eng tesseract-ocr-swe`; Homebrew: `brew install tesseract tesseract-lang`).

## Configuration

All configuration is in environment variables, prefixed `AURORA_`. It is read by `app/core/config.py` and validated at startup: a process with invalid configuration refuses to start.

| Profile (`AURORA_PROFILE`) | Use | Secret checks | Demo users |
|---|---|---|---|
| `development` | local `uvicorn --reload` | relaxed | optional |
| `test` | pytest (separate `aurora_test` DB and `aurora-test-*` buckets) | relaxed | created by fixtures |
| `demo` | `docker compose` default in `.env.example` | strict: no placeholders, JWT secret ≥ 32 characters | seeded if `AURORA_SEED_DEMO_USERS=true` |
| `production` | | strict | refused |

- `make env` (`scripts/init-env.sh`) writes `.env` with random secrets and never overwrites an existing file.
- The effective, secret-free configuration is visible to admins at `GET /api/v1/admin/config`.
- Notable settings:
  - Thresholds: `AURORA_CLASSIFICATION_THRESHOLD_OVERRIDE` and `AURORA_FIELD_THRESHOLD_OVERRIDE`. By default, the model's validated thresholds apply.
  - `AURORA_DATE_ORDER` (default `unknown`). `day-first` says that no month-first (American) documents arrive here, and ends the question whether `03/04/2026` is in March or April. It takes effect with `make up`, for documents processed from then on.
    - AURORA still asks when a document shows a month-first date as well, and reads the dates as month first when it shows nothing else.
    - **Don't use it if American documents can arrive.** On American forms in the training data it would have silenced 27 of 34 correct warnings ([measurement](../evaluation/unnecessary-reviews.md#step-2-now-a-setting-for-the-operator-built-2026-12-14)).
    - Each run records which dates the setting settled (`dates_settled_by_setting` in its routing and in the audit event `routing.decided`).
    - With either value AURORA doesn't ask when only day first is possible, because month first the document would be due before it was issued, for example, or dated after its upload (`dates_settled_by_elimination`), or when only day first fits the payment terms or a contract of whole years (`dates_settled_by_terms`), or, on an invoice that states no terms, only day first makes it due after a usual number of days (`dates_settled_by_usual_terms`).
  - `AURORA_AUTO_APPROVE_STRAIGHT_THROUGH` (default off).
- **Known suppliers:** after two approved invoices with the same vendor name and IBAN in the same access group, AURORA stops asking whether the company is the vendor.
  - It doesn't ask either when the name stands alone in the first three lines of the invoice, unless approved invoices with this name all have another IBAN. Then it asks, and the new bank details should be checked with the supplier.
  - It remembers a supplier only as long as it keeps the approved invoices (`AURORA_RETENTION_DAYS`). After that it asks again.
  - If a wrong company was approved as the vendor twice, reprocess those invoices and correct or reject them. The question then comes back.
  - `AURORA_STAGE_MAX_ATTEMPTS`, `AURORA_STAGE_LEASE_SECONDS` and `AURORA_STAGE_MAX_RUNTIME_SECONDS`.
  - `AURORA_OCR_TIMEOUT_SECONDS` (one Tesseract call) and `AURORA_OCR_TASK_TIMEOUT_SECONDS` (a whole OCR task; it plus 60 s must stay below `AURORA_STAGE_MAX_RUNTIME_SECONDS`, which startup validation enforces). `AURORA_INFERENCE_TIMEOUT_SECONDS` is the same budget for an inference task (default 60 s, same rule). `AURORA_OCR_CONCURRENCY` and `AURORA_INFERENCE_CONCURRENCY` set the number of worker processes per container (default 2 each).
  - `AURORA_OCR_SECOND_LANGUAGE` (default `swe`): scanned pages are read a second time with this language data, and a person's name that reads differently gets a warning on the review screen ([ADR 0004](../adr/0004-ocr-engine.md)). Empty turns the second reading off. A second reading that fails leaves the page's first reading; the worker logs `second reading failed` and counts it in `aurora_ocr_second_readings_total{outcome="failed"}`.
  - `AURORA_OCR_CHECK_TEXT_LAYERS` (default `true`): a scan that brings its own text is also read from its picture, and a value that differs there goes to review ([ADR 0004](../adr/0004-ocr-engine.md)). `false` turns it off: values from text that nobody sees are then accepted unchecked. Turn it off only if too many right values are flagged and you trust where the documents come from. Scans without a text and born-digital PDFs aren't affected.
  - `AURORA_STORAGE_OUTAGE_WAIT_MINUTES` (60): how long documents wait for unreachable object storage.
  - `AURORA_RETENTION_DAYS`.
  - Login throttling: `AURORA_LOGIN_MAX_FAILURES_PER_ACCOUNT` (5), `AURORA_LOGIN_MAX_FAILURES_PER_ADDRESS` (20), `AURORA_LOGIN_FAILURE_WINDOW_MINUTES` (15) and `AURORA_LOGIN_LOCKOUT_MINUTES` (15); 0 turns a limit off. A locked user is unlocked early under *Admin → Users* (an address lock only expires). Every lock is audited as `auth.locked`. The address is the one nginx saw: behind another proxy all clients share its address, so raise or turn off the address limit there.
  - Signing in with a company account: `AURORA_OIDC_…` and `AURORA_PASSWORD_SIGN_IN` ([settings](../security/company-sign-in.md#step-1-the-api)). Off by default. Not tried with a real provider yet.
- **Known shops:** when a document's type is changed to receipt, a shop's name that was misread or not found is filled in from an earlier approved receipt of the same access group, always with a warning. If a misspelled name was approved, it is offered again: correct it on the next receipt, or reprocess the old one and approve it with the right name.

## Start, stop, upgrade

```bash
make up                         # docker compose up -d --build --wait
make down                       # stop; volumes kept
make reset                      # stop and delete volumes (all documents, users, models, certificates)
docker compose logs init        # bootstrap output: migrations, users, training, gate results
```

The `init` job is idempotent and runs on every `up`:

1. `alembic upgrade head`, then create the services' database roles and reset their rights
2. Create buckets.
3. Seed demo users if enabled.
4. If there is no production model, train and register the bootstrap models.

Application services start only after `init` exits successfully. An upgrade is therefore `git pull && make up`. Migrations run before new code serves traffic.

**Upgrading from before 2026-12-23 (migration 0017, readings by type).** It adds an empty table, so it takes no time. Documents already waiting for review have no readings: if their type is changed, the new fields are empty, as before. Processing such a document again fills them in.

**Upgrading from before 2026-12-14 (migration 0006, search).** The migration computes the search column of every page again. Pages can't be read or written meanwhile: about a second for 20,000 pages.

**Upgrading from before 2026-12-13 (migration 0004, changes of published results).** Upgrade while nobody is approving documents: the old API runs for a few seconds after the migration, and a result approved then is published but missing from `/changes` until the document is processed and approved again.

**Upgrading a `.env` made before 2026-12-11.** The OCR worker now connects as its own database role, and each service has its own object-storage user, so add those secrets too:

```bash
for k in AURORA_OCR_DB_PASSWORD AURORA_API_S3_SECRET_KEY AURORA_OCR_S3_SECRET_KEY AURORA_INFERENCE_S3_SECRET_KEY AURORA_MAINTENANCE_S3_SECRET_KEY; do
    printf '%s=%s\n' "$k" "$(LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c 40)" >> .env
done
```

On the next `make up`, `init` creates the `aurora_ocr` role and `storage-users` creates the MinIO users. Both reset the passwords from `.env` on every start, so rotating one is an edit to `.env` and a `make up`. The same upgrade signs everyone out once: tokens issued before it carry no version (ADR 0008).

**Upgrading a `.env` made before 2026-12-13.** The API and the inference and maintenance workers now have database roles too. Add the passwords that are missing:

```bash
for k in AURORA_API_DB_PASSWORD AURORA_INFERENCE_DB_PASSWORD AURORA_MAINTENANCE_DB_PASSWORD; do
    grep -q "^$k=" .env || printf '%s=%s\n' "$k" "$(LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c 40)" >> .env
done
```

**Database roles.** The API and the workers each connect as a role that may do only what its code does (`backend/app/core/db_roles.py`). The owner (`POSTGRES_USER`) is a superuser, and only `init` and the database container have its password. A new feature that uses a table or column in a new way fails with `permission denied` until it is listed there.

Turning `AURORA_AUTO_APPROVE_STRAIGHT_THROUGH` on or off needs a `make up`, not only a restart: `init` adds or removes the inference worker's right to publish approved results.

**Infrastructure image upgrades (2026-12-11): Grafana 11.4 → 13.3.2, Prometheus 3.1 → 3.16.** Grafana converts its volume on first start, so going back means removing `grafana-data`. Little lives there: its dashboard and data source are provisioned from the repository.

**Upgrading to the separate networks (2026-12-15, [ADR 0013](../adr/0013-deployment-hardening-and-supply-chain.md)).** Make the backup before `git pull`. With the new `docker-compose.yml`, `make backup` can't find the database until `make up` has created the new networks. `make up` recreates every container once; the data stays.

**Upgrading from before 2026-12-15: no more Redis or `scheduler`** ([ADR 0015](../adr/0015-postgresql-job-queue.md)). The queue is in the database (migrations 0010 and 0011), and the maintenance worker runs its timetable itself. Upgrade while no document is in progress (the *Overview* shows none): the migration makes waiting stages ready, but a stage that an old worker was running is recovered only when its lease expires.

- `make up` removes the old `redis` and `scheduler` containers (`--remove-orphans`). With plain `docker compose up`, add that option once.
- The `redis-data` volume and the Redis lines in `.env` (`REDIS_PASSWORD`, `AURORA_REDIS_URL` and the five `AURORA_*_REDIS_PASSWORD`) are no longer used, and are ignored. Remove them when you choose: `docker volume ls | grep redis-data`, then `docker volume rm` with that name.

**Object-storage users.** Only MinIO, `init` and the one-shot `storage-users` job hold the root key. The API, the OCR worker, the inference worker and the maintenance worker each have a MinIO user limited by `infrastructure/minio/policies/`. The maintenance worker's may list and delete, but not read or write: it deletes a document's files by prefix. A new feature that touches a bucket in a new way fails with `AccessDenied` until its policy allows it. `scripts/check-storage-users.sh` tries what each user may and may not do against the running stack; CI runs it. The policies name the default buckets; the job puts in the names from the settings.

**Upgrading to encrypted connections (2026-12-16).** One `make up` after a backup changes everything over: it makes the certificates, then restarts the database, the storage and every service that uses them. The data stays. Make the backup before `git pull`: afterwards `make backup` speaks to the storage over HTTPS, which the old one doesn't offer. In the `demo` and `production` profiles, storage somewhere else must have an `https://` address too.

Afterwards AURORA is at **https://localhost:8443**, with a [warning at first](#https). Programs that called `http://localhost:8000` or `http://localhost:8080/api` must use `https://localhost:8443/api` and know the CA. For a company sign-in, change `AURORA_OIDC_REDIRECT_URL` and the address registered with the provider if they begin with `http://`. An `AURORA_CORS_ORIGINS` line in an old `.env` does no harm.

**Networks** ([ADR 0013](../adr/0013-deployment-hardening-and-supply-chain.md)). The workers and the backup can't reach the internet, the API or Grafana. A new service needs the networks of what it calls. The first `make up` after 2026-12-15 recreates all containers for this; the data stays.

**Hardened containers.** All containers except PostgreSQL run read-only with no Linux capabilities (`certs`, which runs for a second, may change a file's group) and `no-new-privileges`; only `/tmp` (256 MB, in memory) is writable. Something that must write elsewhere fails with "Read-only file system": give it a path under `/tmp`, or another `tmpfs` entry in `docker-compose.yml`.

## HTTPS

AURORA is served only over HTTPS, at https://localhost:8443. Port 8080 sends browsers there and refuses requests to the API, so that no program keeps sending its password or key unencrypted. The API has no port of its own on this computer.

- **On this computer** the certificate comes from AURORA's own authority (CA), which a browser doesn't know, so it warns. Either accept the warning, or make your Mac trust the CA, once and only for your user:

  ```bash
  security add-trusted-cert -r trustRoot -p ssl -k ~/Library/Keychains/login.keychain-db artifacts/internal-ca.pem
  ```

  `make up` leaves the file there. The CA can vouch only for AURORA's servers and `localhost`, not for any website. `make reset` and a new installation make a new CA: trust that one then, and delete the old one. To undo it, delete "AURORA internal CA" in the program Keychain Access. Firefox has a list of its own (Settings → Certificates).
- **Programs** need the same file: `curl --cacert artifacts/internal-ca.pem https://localhost:8443/api/v1/…`.
- **Shared deployment:** put a certificate from a CA your users trust, with its chain, in `infrastructure/tls/cert.pem`, and its key in `key.pem` (the directory is git-ignored), then `docker compose restart web`. It replaces the one above. nginx runs as uid 101 in the container, so the key must be readable by that user: `chown 101 key.pem && chmod 600 key.pem`. With only one of the two files the web server refuses to start. Set `AURORA_PUBLIC_HOST` (default `localhost`) and `AURORA_HTTPS_PORT` (default `8443`); the port-8080 redirect uses only the configured host and port, and refuses unknown `Host` headers with `421`.
- TLS 1.2 and 1.3 only, with forward secrecy. No HSTS by default: on `localhost` it would apply to every local port. For a host name of its own, set `AURORA_HSTS_SECONDS` in `.env`, first to a small number such as 300: browsers refuse plain HTTP for that name until the time is over, and you can't take it back.
- `scripts/check-web-tls.sh` checks all this, the headers and the limit on sign-ins against the image (CI runs it).
- **The API's documentation** (`/api/v1/docs` and `/api/v1/openapi.json`) is disabled when `AURORA_PROFILE=production`. In non-production profiles `/api/v1/docs` loads its scripts from a public website and runs in a sandboxed origin, so it can't read the app's sign-in and can't send requests ("Try it out" is gone). API responses set `Cache-Control: no-store`.
- **Not covered:** an API that a developer starts on their own machine with `uvicorn --reload` speaks HTTP, on `localhost` only.

## Encryption between the services

The API, the database and the object storage accept only encrypted connections from the network, and every service checks that it talks to the real one: the web server and Prometheus for the API too ([design](../security/internal-tls.md)). Nothing has to be set up: the one-shot service `certs` runs at each `make up`, makes AURORA's own certificate authority (CA) and the servers' certificates, and renews a certificate with less than a year left.

- **Where things are:** Docker volumes. `certs-ca` holds the CA's key and is mounted only by `certs`; `certs-<server>` holds one server's key; `certs-public` holds the CA's certificate, which is no secret. None is in a backup: a new installation makes its own.
- **A server uses a renewed certificate from its next start.** The old one is valid for up to a year more, so any restart in that time does it, and the alert `AuroraCertificateEnding` comes a month before it is too late: `docker compose restart postgres minio api web`.
- **See a certificate:** `docker compose run --rm --entrypoint openssl certs x509 -in /servers/postgres/public.crt -noout -subject -dates`.
- **Start over with a new CA**, for example when its key may have leaked: `docker compose down`, then `docker volume rm aurora_certs-ca aurora_certs-public aurora_certs-postgres aurora_certs-minio aurora_certs-api aurora_certs-web`, then `make up`. These volumes hold no data of AURORA's.
- **Programs on this computer.** One that uses `localhost:5432` encrypts by itself (the default of PostgreSQL's library), but checks the certificate only when told to. MinIO is at https://localhost:9000, its console at https://localhost:9001. `make up` and `make infra` leave the CA's certificate in `artifacts/internal-ca.pem`; the integration tests use it, and any other S3 client takes it from `AWS_CA_BUNDLE`.
- **"no pg_hba.conf entry … no encryption"** in a log means that a program tried to connect without encryption. "certificate verify failed" means that it doesn't know AURORA's CA: it needs the volume `certs-public` and the settings in `x-database-tls` or `x-storage-tls` in `docker-compose.yml`.

## Health

| Check | Meaning |
|---|---|
| `GET :8000/health/live` (HTTPS, inside the compose networks only) | process is up |
| `GET :8000/health/ready` | database (which is also the queue) and object storage reachable (used by the compose health check) |
| Worker heartbeat metric | each worker updates `aurora_worker_last_heartbeat_timestamp` every 15 s, independent of traffic |
| Container health of the workers and the backup service | a worker is healthy once it has started its processes (`workers/runner.py`) and while its heartbeat is under 120 s old; the backup service while the newest backup is under 36 h old, one is being written, or there is no key (`workers/healthcheck.py`, `workers/backup/healthcheck.py`). `make up` waits for all and fails if one can't start. Docker doesn't restart an unhealthy container. See why one is unhealthy with `docker inspect --format '{{json .State.Health}}' aurora-worker-ocr-1` |

## Logs

Every service logs JSON lines to stdout (`make logs`, or `docker compose logs <service>`). Each line includes `ts`, `level`, `service`, `logger` and `msg`, plus context: `request_id` for API requests (also returned in the `X-Request-ID` header and in error bodies), and `run_id`, `stage` and `attempt` for worker stages.

Document text is never logged, and neither is what people search for: the web app sends it in the request body, nginx logs addresses without the part after the `?`, and database errors are logged without their values. nginx's own error messages do contain the full address, but the API takes free text in the request body only. Emails, IBAN-like strings, personal identity numbers and bearer tokens are masked by a redaction filter. Logs rotate at 3 × 10 MB per container.

## Metrics, dashboard, alerts

Prometheus (`:9090`) scrapes the API (`/metrics`, internal only), the three workers (`:9101` to `:9103`) and the backup service (`:9104`). It notices a changed configuration or alert rule by itself within 30 seconds. The endpoints of the API and the workers add up the counters of their processes (prometheus_client multiprocess mode). Grafana (`:3000`) provisions the *AURORA operations* dashboard.

| Metric | Covers |
|---|---|
| `aurora_http_requests_total`, `aurora_http_request_duration_seconds` | API volume, latency and errors by route template |
| `aurora_documents_uploaded_total`, `aurora_uploads_rejected_total{reason}` | intake |
| `aurora_queue_depth{queue}`, `aurora_oldest_pending_job_age_seconds` | backlog and job age |
| `aurora_stage_duration_seconds{stage}`, `aurora_stage_outcomes_total{stage,outcome}` | processing time, success, retry, failure |
| `aurora_ocr_pages_total{method}`, `aurora_inference_seconds{component}` | OCR mix (text layer vs Tesseract), latency of the model (`classifier`), the rules (`extractor`) and the other types' rules (`other_types`) |
| `aurora_ocr_second_readings_total{outcome}` | Second readings of scanned pages (`read` or `failed`). A failed one leaves that page's names without the warning for a misread name |
| `aurora_ocr_text_layer_checks_total{outcome}` | Scans with a text of their own that were also read from their picture (`read` or `failed`). After a failed one, all values of the page go to review; the worker logs `the picture of a page with its own text couldn't be read` |
| `aurora_predictions_total{model_version,label}` | model version usage |
| `aurora_routing_total{decision}`, `aurora_review_actions_total{action}` | review volume (a model-monitoring proxy) |
| `aurora_documents_by_status{status}` | pipeline state |
| `aurora_certificate_expiry_timestamp_seconds{server}` | when the certificate that `postgres`, `minio`, `api` or `web` shows now ends, and the CA's (`ca`) |
| `aurora_dependency_up{dependency}` | whether the API reaches the database, the queue and the storage (1) or not (0) |
| `aurora_worker_last_heartbeat_timestamp{worker}` | worker liveness |
| `aurora_backup_last_success_timestamp_seconds`, `aurora_backup_enabled` | when the newest backup was made, by the service or by hand (0: none), and whether there is a key |

`/metrics` reads the backlog and the document counts from the database and the queue at each scrape. When one of them is down, its numbers are missing, `aurora_dependency_up` is 0 for it, and the counters are still served.

**More requests at once.** `AURORA_API_PROCESSES` in `.env` (default 1) sets how many processes serve the API and how many processor cores the container may use. The processes count together, so Prometheus still reads one sum. More processes on one core don't help. Measured with 32 clients at once on an Apple silicon Mac, listing 50 documents (2026-12-14, two rounds):

| Cores | Processes | Lists per second | Memory |
|---|---|---|---|
| 1 | 1 | 147–156 | 117 MB |
| 1 | 2 | 136–152 | 250 MB |
| 2 | 1 | 186–193 | 117 MB |
| 2 | 2 | 320–322 | 251 MB |
| 2 | 4 | 322–330 | 445–447 MB |

Each process opens up to 15 database connections: `AURORA_DB_POOL_SIZE` (default 10), plus 5 for the health check and the metrics. PostgreSQL allows 100 for everything. The container's memory limit is 768 MB.

**Too many requests at once.** Each process works on as many requests as `AURORA_DB_POOL_SIZE`; the others wait their turn. After 10 s of waiting the answer is 503 `overloaded`. Before this limit (2026-12-14), many requests at once locked each other up: some held a connection and waited for a thread, while every thread waited for a connection. Lists per second with one process on one core:

| Clients at once | Before | Now, 10 connections | 20 | 40 |
|---|---|---|---|---|
| 64 | 103 | 133 | 152 | 129 |
| 128 | 3, and 37% failed | 124 | 145 | 139 |
| 256 | not measured | 145 | 143 | 129 |

A larger pool isn't clearly faster, because the processor is the limit; the differences are within what repeated runs vary by.

| Alert (`infrastructure/monitoring/prometheus/alerts.yml`) | Fires when | First response |
|---|---|---|
| `AuroraTargetDown` | a scrape target is down for 2 min | `docker compose ps`; logs of that service |
| `AuroraDependencyDown` | the API hasn't reached the database or the storage for 2 min | `docker compose ps`; logs of `postgres` or `minio` |
| `AuroraCertificateEnding` | the certificate that a server shows now ends in less than 30 days | `make up`, then `docker compose restart postgres minio api web`: the first renews it, the second puts it to use. For `web` with a certificate of your own: replace the files in `infrastructure/tls/`, then `docker compose restart web`. For `ca` (after ten years): start over with a new CA ([how](#encryption-between-the-services)). The alert ends within 15 minutes |
| `AuroraWorkerHeartbeatStale` | no heartbeat for over 120 s | the worker is hung or dead: `docker compose restart worker-…`. Leases make this safe (see below). |
| `AuroraQueueBacklog` | a queue holds more than 50 messages for 10 min | check the worker is consuming; scale with `docker compose up -d --scale worker-ocr=2` |
| `AuroraStuckProcessing` | the oldest pending job is over 15 min old | the reconciler should recover it; check the `worker-maintenance` logs and *Admin → Failed runs*. `select * from scheduled_jobs` shows when each maintenance job last ran and how it went |
| `AuroraStageFailures` | more than 3 failed stages in 15 min | *Admin → Failed runs* shows the stage error; fix the cause, then reprocess |
| `AuroraSecondReadingsFailing` | more than 3 second readings of scanned pages failed in 15 min | Documents are still processed, but names on those pages got no warning about a misread letter. `docker compose logs worker-ocr \| grep "second reading failed"` shows the error: language data the image doesn't have (check `AURORA_OCR_SECOND_LANGUAGE`) or Tesseract timing out. After the fix, reprocess the scanned documents from that time if their names matter |
| `AuroraHighServerErrorRate` | over 5% of requests return 5xx for 5 min | API logs, filtered by `level=ERROR`; `request_id` links to client reports |
| `AuroraReviewRateShift` | over 60% of documents need review over 6 h | possible drift or a bad promotion: compare `aurora_predictions_total` by `model_version`; roll back under *Models* |
| `AuroraBackupOverdue` | the newest backup is over 36 h old, or there is none, for 30 min | `docker compose logs backup` has the reason: a full disk, a folder that isn't connected or writable, or the database or storage not reachable. It tries again every 10 minutes |
| `AuroraBackupsOff` | there is no backup key for 1 h | `make backup-key`, then `make up` ([backups](#backup-and-restore)) |

Prometheus evaluates the alerts and shows them on its *Alerts* page.

### Alert emails

Grafana sends an email when an alert starts and another when it is over, and repeats an unsolved one daily. It also reports when it can't reach Prometheus (`DatasourceError`): check `docker compose ps prometheus` and its logs. An email holds the alert's name, its severity and the affected service or queue, never document contents.

Emails are off until `.env` has an address and a mail server:

```sh
ALERT_EMAIL_TO=oncall@example.com       # several: separate them with ;
ALERT_EMAIL_FROM=alerts@example.com     # an address the mail server lets you send from
ALERT_SMTP_HOST=smtp.example.com:587    # with the port; must offer STARTTLS
ALERT_SMTP_USER=alerts@example.com
ALERT_SMTP_PASSWORD='an app password'   # not the password of your mail account
```

Apply it with `docker compose up -d grafana`. To test it, run `docker compose stop worker-maintenance`: the email comes after about 4 minutes. `docker compose start worker-maintenance` ends the alert. If nothing arrives, `docker compose logs grafana | grep -i notif` shows the mail server's answer.

**Limit:** Grafana runs on the same machine as everything else. When Docker, Prometheus or Grafana stops, only [the host watch](#the-host-watch) can tell you, and when the machine itself stops, only a check from another machine.

The alerts live in Prometheus only; a new one is emailed without further setup. Its text is the label `summary`, because Grafana can't see annotations, and must not contain a changing value. `python3 scripts/check_alert_email.py` (also in CI) tests the whole way from a failing service to the email, with a mail server in a container.

### The host watch

`scripts/watch-host.sh` runs outside Docker, as a cron job. It checks that Docker, Web (`https://127.0.0.1:${AURORA_HTTPS_PORT:-8443}/`), Prometheus and Grafana answer, sends an email when one has failed twice in a row, and another when all answer again. It uses the settings of the [alert emails](#alert-emails); without them it only logs. What it can't catch is in [its plan](host-watch.md#what-it-does-not-catch).

`make watch-host` checks once, by hand. To run it every 5 minutes:

1. In the project folder, print the line for cron: `echo "*/5 * * * * '$PWD/scripts/watch-host.sh' >/dev/null 2>&1"`.
2. Run `crontab -e`, add that line and save.
3. **On a Mac, if the project is in `Documents`, `Desktop` or `Downloads`:** cron can't read it there until `/usr/sbin/cron` is added in System Settings → Privacy & Security → Full Disk Access. That lets every cron job read all protected folders. Moving the project elsewhere avoids it.
4. After 5 minutes, `tail -3 artifacts/host-watch/watch.log` must show a new line. If it doesn't, cron can't run the script: see step 3.
5. Test the emails: `docker compose stop grafana` gives one within about 10 minutes, and `docker compose start grafana` the all-clear.

When an email arrives:

| It says | First response |
|---|---|
| Docker doesn't answer | AURORA is down. Start Docker (`colima start`, or Docker Desktop), then `docker compose ps`: the services start by themselves |
| Prometheus or Grafana doesn't answer | AURORA itself may be fine, but its alerts aren't sent. `docker compose ps`, then `docker compose logs --tail 50 prometheus grafana` |

A log line with `NOT SENT` gives the mail server's answer; the next run tries again. Before stopping AURORA on purpose for longer (`make down`), put a `#` before the line in `crontab -e`, or it reports that too.

## Failure handling: how the pipeline recovers by itself

| Situation | What happens |
|---|---|
| A stage becomes ready | It is queued in the same transaction (`stage_executions.available_at`), so it can't be lost. The worker is woken by a notification after the commit, and looks every 5 s anyway (`AURORA_QUEUE_POLL_SECONDS`). A waiting stage out of the queue for over 10 min, which nothing should leave behind, is put back by the reconciler (every 60 s). |
| Worker crashes or is restarted mid-stage | The stage stays `running` until its lease (300 s, renewed every 100 s by a live worker) expires. The reconciler then puts it back in the queue as a new attempt. |
| OCR task hangs | The soft limit (600 s) interrupts it and the normal retry path applies. If it doesn't react, the worker runner kills the child process after 60 s more and starts another; the lease lapses (≤ 300 s), and the reconciler puts the stage back in the queue. |
| Inference thread hangs (a thread can't be killed) | Lease renewal stops after `stage_max_runtime_seconds` (900 s), the lease expires, and the stage is put back in the queue. The hung thread keeps running, and its late result is discarded by the attempt fence. |
| Object storage can't be reached | Documents wait: the stage is tried again after 5 s, 10 s and so on, at most every 5 min, for up to `AURORA_STORAGE_OUTAGE_WAIT_MINUTES` (60; 0 turns waiting off). The document's history shows `waiting for storage`. After that it goes to `FAILED`. Uploads get a 503 (`storage_unavailable`). |
| Database can't be reached | Nothing moves: the queue is in the database. Running attempts are lost and recovered like a worker crash; workers look again every few seconds and carry on when it is back. API requests get a 503 (`database_unavailable`). |
| Retryable error (timeout, model temporarily unavailable) | Backoff of 5 s · 2^(n−1), capped at 300 s, for at most 3 attempts. |
| Permanent error (no text found, corrupt artifact, model integrity failure) or attempts exhausted | Run and document go to `FAILED` (dead letter) with the error recorded. |
| Several workers look for work at once | Each takes a different stage (`SELECT … FOR UPDATE SKIP LOCKED`); a stage that has succeeded or is leased is never taken. |

**Reprocessing.** Under *Admin → Failed runs*, select a run and choose **Reprocess**, or call `POST /api/v1/documents/{id}/reprocess`. Each reprocess creates a new run; earlier runs and their audit trail are kept. If the document was approved, its result stays published to integration clients until a new approval replaces it or a rejection withdraws it (`results.withdraw` in the audit log). To unpublish a wrong result: reprocess the document, then reject it. Integration clients that poll `/changes` are told at their next poll ([API](../api/README.md#polling-for-changes)).

**Manual reconciliation.** `docker compose exec worker-maintenance python -m app.cli reconcile`.

This recovery path was exercised for real during development. A thread-safety defect in PDF handling hung OCR threads (before the OCR worker moved to the prefork pool). The leases expired, the reconciler retried, the final attempt dead-lettered the documents, and after the fix an admin reprocessed them successfully. After the move to prefork, a simulated unresponsive OCR child was killed by the hard time limit and its stage was retried to completion ([ADR 0002](../adr/0002-asynchronous-processing-and-job-lifecycle.md#consequences)). Since 2026-12-15 `workers/runner.py` enforces the limits; `make failure-test` freezes and kills workers to check the same recovery.

## Model operations

All model operations are audited. Promotion and rollback are immediate: workers load the production version on their next task.

| Task | How |
|---|---|
| Status | `docker compose exec worker-inference python -m app.cli model-status`, or *Models* in the UI |
| Train and register a new version | `python -m ml.training.train_classifier --version X.Y.Z --out artifacts/models`, then `python -m app.cli register-model artifacts/models/document-classifier/X.Y.Z` (use the `ops` image) |
| Record training runs in MLflow (optional) | `docker compose --profile mlops up -d --build mlflow`, then `.venv/bin/python scripts/install.py --editable dev tracking`, and train with `MLFLOW_TRACKING_URI=http://localhost:5000`. The runs are on that page |
| Promote or roll back | *Models* in the UI (admin), or `POST /api/v1/models/{id}/promote`, `POST /api/v1/models/rollback/document-classifier`. Refused unless the version passes the current quality gates: its recorded results are re-checked against today's `ml/training/quality_gates.json`, and a gate with no result fails. The refusal names the failed gates and is audited (`model.promotion_refused`, `model.rollback_refused`). *Models* shows the current check and the package's own verdict. |
| Upgrade a deployment to 1.1.20 (from 1.0.0 or 1.1.0 to 1.1.19), or return to it from 1.2.1 | The bootstrap trains only when no production model exists, so an existing deployment keeps its model until you upgrade it. Rebuild first (`docker compose up -d --build`); the OCR worker then reads English and Swedish (`AURORA_OCR_LANGUAGE`, default `eng+swe`; documents already processed keep their text and word boxes until reprocessed) and reads scanned pages a second time with Swedish only (`AURORA_OCR_SECOND_LANGUAGE`, default `swe`; about 1.4 times the OCR time again) and checks the text that scans bring against their picture (`AURORA_OCR_CHECK_TEXT_LAYERS`, default `true`), and the inference worker runs extractor `rules-1.22.0` with the old package's field threshold (0.539 for 1.0.0, 0.475 for 1.1.0 to 1.1.19, the same as 1.1.20's). Then run `docker compose run --rm init sh -c 'python -m ml.training.train_classifier --version 1.1.20 --template-set v2 --out /tmp/m && python -m app.cli register-model /tmp/m/document-classifier/1.1.20 --promote'`. Rolling back returns to the old package's thresholds, not to its extractor or OCR language. From 1.2.1: promote 1.1.20 under *Models* if it is registered, otherwise run the same command. (On 2026-12-10 this project's deployment went from 1.2.1 back to 1.1.1 this way.) |
| Upgrade to 1.2.1 (trained on third-party data) | Never done by the bootstrap or CI. No pretrained package is published (its release was removed on 2026-12-20, [ADR 0006](../adr/0006-model-registry-and-reproducible-evaluation.md)). **Build it:** `make fetch-data external-ocr` (downloads about 710 MB, then about 7 minutes of OCR), then `make evaluation-check-external`. It compares the rebuild with 1.2.1's published report, measured with extractor `rules-1.3.0`; since `rules-1.4.0` its extraction numbers differ, so only the original build, kept on the machine that made it, matches its evidence. Register it (and try to promote it) from the one-off `init` container, with the package mounted: `docker compose run --rm -v "$PWD/artifacts/models:/models:ro" init python -m app.cli register-model /models/document-classifier/1.2.1 --promote`. Promotion (`--promote`, or *Models*) is refused unless the package passes the current quality gates (`ml/training/quality_gates.json`), checked from the results its metadata recorded. A gate it has no result for fails. The worker refuses a model trained under other ML library versions than its own (both come from `constraints.txt`). Don't install 1.2.0: its vocabulary holds people's names from CUAD. **Known risk of 1.2.1:** it auto-accepts US government forms (SSA and VA applications, DOT medical examination reports, FMLA certifications) as contracts, where 1.1.7 sends them to review ([evaluation](../evaluation/README.md#third-party-data-medical-certificates-and-applications-slice-3)); prefer 1.1.7 if such documents can arrive. 1.2.1 fails the unseen-source gate added for this: a 1.2.1 rebuilt with `make train-external` fails it, and the original build, gated before that gate and the layout gate existed, has no result for them. Since 2026-12-11 neither can be promoted: `register-model` registers it and reports the failed gates, and promotion is refused with them. A deployment that already has 1.2.1 in production keeps it until another version is promoted; a later rollback to it is refused too. |
| Publish a pretrained release | Only for a model trained on third-party data that may be published (not non-commercial data such as DocILE). None is published now. `make evaluation-check-external`, then `make model-release`: it refuses a package that failed its gates, differs from its published evidence or fails the name check, writes `artifacts/releases/<name>-<version>.tar.gz` and prints the pins. Add them to `ml/releases.py`, commit and push, then upload with `gh release create model-<name>-<version> artifacts/releases/<name>-<version>.tar.gz --target <pinned commit> --title "<name> <version>" --notes "Pretrained model package; see NOTICE.md inside for the data sources' attribution."`. Never replace an uploaded asset: a new build is a new version. |
| A run fails with "trained with other ML library versions" | The worker's scikit-learn, numpy, scipy or joblib differ from the production model's training environment, so it refuses to load the model. The message lists the differences. Rebuild the images from the lock (`docker compose up -d --build`), or train and register a version under the worker's versions. Then reprocess the failed runs. |
| Update Python dependencies | `make lock` re-resolves `constraints.txt` and `constraints-experiments.txt` (the optional MLflow and transformer packages; `scripts/lock_dependencies.sh experiments` does only these, and `scripts/lock_dependencies.sh add` only adds a package that `pyproject.toml` now needs, without updating the others). Run the tests, `make evaluation-check` and the end-to-end tests, then rebuild the images. If an ML library changed, train, register and promote a new model version as well. |
| Export reviewer corrections for retraining | `python -m app.cli export-feedback --output feedback.jsonl`, then pass `--feedback feedback.jsonl` to the training command. This is never automatic. **The file contains document text** (personal data): keep it out of the repository and delete it after training. The training report (`evaluation_report.md` in the package) says per document type how many approved documents go to review because of their type, with and without this training: check that before activating the model. **Treat the model file as confidential too.** Names are kept out of its words, but it also stores pieces of 3 to 5 letters, which can hold parts of names or a whole short one. `scripts/build_model_release.py` refuses to pack such a model. |
| See how well documents are read | `docker compose exec api python -m app.cli review-outcomes` counts, per type, how often AURORA suggested that type and was sure of it, and per version of the rules and field, how often people kept or changed what was read, and whether it had a warning. `--type invoice` shows one type, `--since 2026-12-25` only what was approved from that day on, for example to leave out samples. It prints counts only. Documents still in review, withdrawn, deleted or accepted without a person aren't counted. A changed value without a warning, or a wrong type AURORA was sure of, is an error nobody was told about. |
| Decide when to retrain for a new document layout | When about 20 documents of the layout are approved. On synthetic documents, a new layout always goes to review because of its type; with 20 examples in training 9.5% still did, and with 50 4.2%. One of 12 layouts needed more than 50 ([measurement](../evaluation/approved-documents-and-names.md#result-2026-12-14)). Real layouts vary more, so expect to need more, and compare the new model's review rate before activating it. |

## Backup and restore

```bash
make backup-key   # once: creates the key and shows the private half. Then run `make up`: daily backups start
make backup       # one more now, for example before an update
scripts/restore.sh backups/aurora-<timestamp>.tar.age --yes   # DESTRUCTIVE, asks for the private key
```

**The key.** Backups are encrypted with [age](https://age-encryption.org). `.env` holds only the public key, which can make backups but not open them. The private key is shown once, by `make backup-key`, which asks for it back before it changes anything. Keep it in a password manager, and best also on paper. **Without it no backup can be restored, and nobody can recover it.** `scripts/backup-key.sh --replace` creates a new pair; backups made before still need the old key.

**Every day.** The service `backup` looks every 10 minutes whether the newest backup is 24 hours old, and then makes one. So a backup missed while the computer was off follows soon after it starts, and a failed one is tried again at the next look. Without a key the service is idle and the alert `AuroraBackupsOff` says so; nothing is ever written unencrypted.

**How long they are kept.** Every backup for a week, then the newest of each calendar week until it is five weeks old. The newest seven always stay, so after a long break, or on a new machine that isn't restored yet, a first backup doesn't cost all the old ones. Nothing is removed while new backups fail. Other files in the folder aren't touched.

**Is it working?** `docker compose ps backup` shows `unhealthy`, and the alert `AuroraBackupOverdue` fires, when the newest backup is over 36 hours old. `docker compose logs backup` has the reason. `make up` also waits for this check, so it reports a failure when no backup can be made; the other services run anyway.

**A backup** runs online and writes one file, `aurora-<UTC timestamp>.tar.age`:

- the database (`pg_dump`, a consistent snapshot, including the audit log), then AURORA's three buckets, then the SHA-256 of everything;
- encrypted while it is written, so nothing readable reaches the disk. The file gets its final name only when it is complete;
- with accounts that can only read: the database role `aurora_backup` and the storage user `aurora-backup`.

The files are copied after the database. One written in between has no database row and is ignored, so this is harmless. `.env` isn't included: a restore works with a new one.

**Another folder:** set `AURORA_BACKUP_DIR` in `.env` to the full path of an existing folder, for example on another disk. Run `make backup` once while the disk is connected, which prepares the folder, then `make up`.

- The folder must be shared with Docker (Colima shares only the home folder by default). Otherwise, or while the disk isn't connected, the container sees an empty folder. It recognises the right one by the file `.aurora-backup-folder`, which `make backup` puts there, and refuses to write without it.
- The service runs as `AURORA_BACKUP_USER` (`<user id>:<group id>`), which `make backup-key` sets to whoever runs it. On Linux that user must be able to write to the folder.

**Restore** proceeds as follows:

1. Decrypt and extract the backup inside the hardened `backup` container (`workers.backup.extract`, validating every tar entry before writing and rejecting links, path traversal and unexpected files) into a private folder inside `backups/`, then verify `SHA256SUMS`. With a wrong key or a damaged file it ends here, before anything is stopped. The readable copy is removed at the end; only if the computer stops in the middle, delete `backups/.restore.*` by hand.
2. Stop the application services and the backup service.
3. Restore the dump directly via `pg_restore --single-transaction` into a fresh staging database (never piping SQL through `psql`), then swap it into place once `pg_restore` succeeds: the old database is renamed aside, the restored one takes its name, and only then is the old one dropped. If anything fails, the staging database is dropped and the database stays as it was; if the restored one can't take the name, the old one gets it back. A backup from before an update works too, and so does one of the unencrypted folders made until 2026-12-13.
4. Copy every file of the backup back, then remove the objects that aren't in it.
5. Restart the application services. This step runs even if an earlier step failed. `init` runs again first: it migrates an older backup and resets the rights of the services' database roles, which a backup doesn't contain.

**Tested on every push** (`tests/failures/test_restore.py`, with the real scripts): a backup the daily service made is restored into an emptied system, and every table and every file is the same as before; a backup from before an update is restored; a wrong key, a changed byte or a missing end changes nothing; and a folder the service can't write to turns it unhealthy and raises the alert until a backup works again.

Backups contain personal data, also when encrypted: include them in the retention policy. The folders made until 2026-12-13 aren't encrypted.

**On a new machine:** `make env` and `make up`, restore, and only then `make backup-key` and `make up` again. With a key from the start, the service backs up the empty system first, and that file is then the newest in the folder.

**After a restore:**

1. Delete documents again that were deleted for legal reasons after the backup was taken: the restore brought them back.
2. Then ask the operators of all integration clients to [start over](../api/README.md#polling-for-changes) with `after=0`. The change numbers continue from an older point, and AURORA notices only some of the clients whose position no longer fits. Results approved after the backup are gone and have to be approved again.

## Retention and deletion

- `POST /api/v1/documents/{id}/delete` with `{"reason": "…"}` (admin) removes:
  - the original
  - all derived objects (page images, OCR JSON)
  - OCR text and extracted values, also those read as another document type

  Review-decision values are redacted. The audit trail is kept: it records who deleted which document, when, and whether by request or by the retention policy, and contains no document content.
  - The reason is kept on the document (`documents.deletion_reason`), not in the audit trail, which can't be changed: typed text can name a person. If it does, clear it: `echo "UPDATE documents SET deletion_reason = '[removed]' WHERE id = '<id>';" | docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"'`. Deletions before 2026-12-17 (migration 0016) have the reason in the audit trail.
- **Retention runs daily at 03:00 UTC** on `worker-maintenance` ([ADR 0014](../adr/0014-scheduled-retention-and-maintenance-worker.md)). It deletes documents created more than `AURORA_RETENTION_DAYS` (default 365) days ago the same way, with the reason `retention policy (N days)`. Each run logs `retention purge finished` with how many documents expired, were deleted and failed; a failed document is retried on the next run. `AURORA_RETENTION_DAYS=0` turns it off.
- To see what the next run would delete: `docker compose exec worker-maintenance python -m app.cli purge-expired --dry-run`. Without `--dry-run` it purges now; `--days N` overrides the setting for that run.
- **Files of replaced runs go daily at 03:30 UTC.** Reprocessing makes a new set of page images and OCR files. The old set is deleted `AURORA_OLD_RUN_FILES_DAYS` (default 30; 0 keeps them) after the newer run started, unless the old run's result is still the published one. The original, and the old run's page text, predictions, fields and decisions, stay until the document itself is deleted. Each deletion is in the audit trail as `document.run_files_deleted`.
  - The same job deletes files that a worker stored after their document was deleted.
  - It only deletes what the database says isn't needed. Files of documents or runs the database doesn't know are kept and counted (`unknown` in the log line `old run files deleted`). More than a few mean that the database and the files don't belong together, for example after restoring only one of them.
  - To see what the next run would delete: `docker compose exec worker-maintenance python -m app.cli remove-old-run-files --dry-run` (also takes `--days N`).
- **Files of failed uploads go daily at 03:45 UTC** ([why](stray-uploads.md)). If an upload stored its file but its document was never saved, the job deletes the file, at the earliest one hour after the upload. The log line is `abandoned uploads removed`, and each one is in the audit trail as `upload.abandoned`. With `objects_removed: 0` the upload failed before anything was stored, for example while the storage was down.
  - A failed one is tried again the next day.
  - Originals that the database doesn't know are kept and counted (`unknown`), as above.
  - To see what the next run would delete: `docker compose exec worker-maintenance python -m app.cli remove-abandoned-uploads --dry-run`.

## Known limitations

- **Single host.** PostgreSQL and MinIO each run as one container without replication, so the RPO is the backup interval. No Kubernetes manifests: there is no concrete scaling need yet.
- **Infrastructure security.**
  - The workers' and the backup's metrics, and Grafana's connection to Prometheus, are not encrypted. They carry counts and times, no document data and no passwords. Grafana (`:3000`) and Prometheus (`:9090`) themselves answer over HTTP, on this computer only.
  - Users can't see where they are signed in. *Sign out on all devices* ends every session, but not a chosen one.
  - Per-service credentials (ADR 0013): only the one-shot `init` job gets the whole `.env`.
- **Operations gaps.**
  - Alert emails come from the same host: if the host stops, nobody is told. If only Docker, Prometheus or Grafana stops, [the host watch](#the-host-watch) tells you, once its cron job is set up.
- **Processing limits.**
  - Both workers run under `workers/runner.py`, which enforces the time limits (OCR 600 s soft, inference 60 s soft, each killed 60 s later). Startup fails if a kill time is not before `AURORA_STAGE_MAX_RUNTIME_SECONDS`.
  - A hard-killed OCR task takes its Tesseract subprocess with it (`setpriv --pdeathsig`, Linux only; tested in CI).
  - Each inference child process holds its own copy of the model (`AURORA_INFERENCE_CONCURRENCY`, default 2). Mind the container memory limit when raising it or loading a larger model.
  - OCR throughput is set by `AURORA_OCR_CONCURRENCY` processes per container and by the number of containers (`--scale worker-ocr=N`).
- **Model quality** (see [evaluation](../evaluation/README.md)):
  - Synthetic training data only.
  - On synthetic documents with known layouts, 24% are flagged for review, and on more than a quarter of those nothing is wrong, nearly always because of dates that could be day first or month first ([report](../evaluation/review-load-1.1.20.md)).
  - Documents with a layout the model hasn't seen go to review because the type's confidence is low. That is intended: the type is often wrong there.
  - Rules miss some fields on unseen layouts; those go to review as missing.
