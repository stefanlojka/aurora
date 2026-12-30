# Operations

One host with Docker Compose. Needs Docker with Compose v2, about 4 GB of memory and 3 GB of disk. For development also Python 3.14, Node 24 and `tesseract` with English and Swedish data.

```bash
make env          # writes .env with random secrets, never overwrites it
make up           # build, start, wait until healthy; also the way to upgrade
make down         # stop, keep the data
make reset        # stop and DELETE all documents, users, models and certificates
make logs
```

`init` runs at every start: migrations, database roles, buckets, demo users, and the first model if there is none. **Before an upgrade, run `make backup`,** and upgrade while no document is in progress.

**From PostgreSQL 17 to 19** (installations from before 2026-12-30, once). Until this is done, `make up` fails and `docker compose logs postgres` says that there is older data; nothing is lost.

```bash
make backup                                 # before updating the code
scripts/upgrade-database.sh                 # after it: copies the data and compares every table
make up
scripts/upgrade-database.sh --remove-old    # later, when everything works
```

After a failure, run the script again: the old data stays until you remove it. To go back to the earlier version instead, check out its commit, run `make reset` and `make up`, and restore the backup. A backup made with 17 can be restored into 19, but not the other way round.

After the upgrade to `rules-1.37.0`, each supplier known without an IBAN is asked about once more: nobody has approved its sort code and account number yet.

## Settings

All in `.env`, prefixed `AURORA_`, checked at start. `GET /api/v1/admin/config` shows them without secrets. Every setting is in `.env.example` or `backend/app/core/config.py`; `API_PROCESSES` is in `docker-compose.yml`.

| Setting | Meaning |
|---|---|
| `PROFILE` | `development`, `test`, `demo`, `production`. The last two refuse weak secrets; production has no demo users |
| `DATE_ORDER` | `day-first` stops the question whether 03/04 is in March or April. Not if American documents can arrive |
| `OWN_NAMES` | Your organisation's names, separated by semicolons. As the supplier, they get a [warning](ai-ml.md#your-own-organisation-as-the-supplier) |
| `AUTO_APPROVE_STRAIGHT_THROUGH` | Approve unflagged documents without a person (off). Needs `make up` |
| `RETENTION_DAYS`, `OLD_RUN_FILES_DAYS` | Delete documents after 365 days, files of replaced runs after 30; 0 turns it off |
| `OCR_SECOND_LANGUAGE`, `OCR_CHECK_TEXT_LAYERS` | The two extra readings that find misread names and hidden text |
| `OCR_CONCURRENCY`, `INFERENCE_CONCURRENCY`, `API_PROCESSES` | Processes per container |
| `LOGIN_…` | Sign-in limits. Behind another proxy, raise the limit per address |
| `LLM_…` | [Connecting a language model](ai-ml.md#connecting-a-language-model). Off without `LLM_URL` |
| `OIDC_…`, `PASSWORD_SIGN_IN` | [Company sign-in](security.md#access) |

## HTTPS

AURORA is at https://localhost:8443; port 8080 only redirects browsers. The certificate comes from AURORA's own authority, so browsers warn. To trust it on a Mac:

```bash
security add-trusted-cert -r trustRoot -p ssl -k ~/Library/Keychains/login.keychain-db artifacts/internal-ca.pem
```

- Programs need the same file: `curl --cacert artifacts/internal-ca.pem …`.
- For a shared installation, put `cert.pem` and `key.pem` (readable by uid 101) in `infrastructure/tls/`, set `AURORA_PUBLIC_HOST`, and restart `web`. Set `AURORA_HSTS_SECONDS` to a small number first: it can't be taken back.
- Certificates between the services are made and renewed by `make up`. To start over with a new authority: `make down`, remove the `aurora_certs-*` volumes, `make up`.

## Alerts

Grafana is at `:3000`, Prometheus at `:9090`. Logs are JSON with `request_id` or `run_id`.

| Alert | Means | First step |
|---|---|---|
| `AuroraTargetDown` | A service doesn't answer Prometheus | `docker compose ps`, its logs |
| `AuroraDependencyDown` | The API can't reach database or storage | Logs of `postgres` or `minio` |
| `AuroraCertificateEnding` | A certificate ends within 30 days | `make up`, then `docker compose restart postgres minio api web`. Your own certificate: replace the files |
| `AuroraWorkerHeartbeatStale` | A worker hangs or is dead | `docker compose restart worker-…`; no work is lost |
| `AuroraQueueBacklog` | Over 50 jobs wait for 10 minutes | `docker compose up -d --scale worker-ocr=2` |
| `AuroraStuckProcessing` | A job is over 15 minutes old | Logs of `worker-maintenance`, *Admin → Failed runs* |
| `AuroraStageFailures` | More than 3 failures in 15 minutes | *Failed runs* shows the error; fix it, reprocess |
| `AuroraSecondReadingsFailing` | Names on scans aren't checked | Logs of `worker-ocr`; reprocess scans if names matter |
| `AuroraHighServerErrorRate` | Over 5% of requests fail | API logs with `level=ERROR` |
| `AuroraReviewRateShift` | Over 60% of documents need review | Other documents than before, or a bad promotion: roll back |
| `AuroraBackupOverdue` | No backup for 36 hours | `docker compose logs backup`: disk, folder, database or storage |
| `AuroraBackupsOff` | There is no backup key | `make backup-key`, `make up` |

**Emails:** set `ALERT_EMAIL_TO`, `ALERT_EMAIL_FROM`, `ALERT_SMTP_HOST` (with port), `ALERT_SMTP_USER` and `ALERT_SMTP_PASSWORD` in `.env`, then `docker compose up -d grafana`. To test, stop `worker-maintenance` for 4 minutes.

### The host watch

`scripts/watch-host.sh` runs outside Docker and emails when Docker, the web app, Prometheus or Grafana stops. Try it with `make watch-host`, then add to `crontab -e`:

```
*/5 * * * * '/path/to/aurora/scripts/watch-host.sh' >/dev/null 2>&1
```

On a Mac, cron can't read `Documents`, `Desktop` or `Downloads` unless `/usr/sbin/cron` has Full Disk Access. `artifacts/host-watch/watch.log` must show a new line every 5 minutes. Nothing reports that the machine itself is off.

## Failures

Lost or hung work comes back by itself: the lease ends after 5 minutes and the stage is tried again, at most 3 times. While storage is down, documents wait up to 60 minutes. After that they are `FAILED`: fix the cause and choose **Reprocess** under *Admin → Failed runs*.

**No suggestions:** the review page says why. After a change in `.env`, run `make up`. If no answer comes at all, see `docker compose logs worker-suggestions`. On Linux, a model on this computer must also listen on Docker's network, not only on 127.0.0.1.

To withdraw a wrong published result, reprocess the document and reject it.

## Models

| Task | How |
|---|---|
| Promote, roll back | *Models* in the app. Refused if the current quality gates aren't passed |
| Train and register | `python -m ml.training.train_classifier --version X.Y.Z --out artifacts/models`, then `python -m app.cli register-model <package>` |
| Compare suggestions with approved values | `docker compose exec api python -m app.cli review-outcomes` |

**A rollback changes the classifier, not the extraction rules:** those are part of the worker's image. For earlier rules, check out the earlier commit and run `docker compose up -d --build worker-inference`. If a model refuses to load because of other library versions, rebuild the images or train a new version.

## Backup and restore

```bash
make backup-key   # once; shows the private key. Then `make up`: daily backups start
make backup       # one more now
scripts/restore.sh backups/aurora-<timestamp>.tar.age --yes   # REPLACES all data, asks for the private key
```

- **Without the private key no backup can be opened.** Keep it in a password manager and on paper.
- Backups hold database and files, encrypted, not `.env`. Each is kept a week, then one per week for five weeks.
- They are on the same disk unless `AURORA_BACKUP_DIR` names a folder elsewhere. Then run `make backup` once and `make up`.
- A wrong key or damaged file changes nothing: it is checked before anything stops.
- **On a new machine:** `make env`, `make up`, restore, and only then `make backup-key` and `make up`.
- **After a restore,** delete again what was deleted for legal reasons since the backup, and ask integration clients to [start over](api.md#integration-apiv1integrationv1).

## Deletion

Every night the maintenance worker deletes expired documents (03:00 UTC), files of replaced runs (03:30) and files of failed uploads (03:45). An admin can delete a document at any time. Content goes, the audit trail stays. To see what the next run would delete:

```bash
docker compose exec worker-maintenance python -m app.cli purge-expired --dry-run
docker compose exec worker-maintenance python -m app.cli remove-old-run-files --dry-run
docker compose exec worker-maintenance python -m app.cli remove-abandoned-uploads --dry-run
```

## Known limitations

- One host without replication: a crash can cost everything since the last backup.
- No encryption at rest by AURORA; metrics aren't encrypted.
- Users can't see where they are signed in.
- Documents in unknown layouts always go to review.
