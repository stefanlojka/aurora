# Encrypted connections between the services

**Status: built (2026-12-16).** The main steps were tried in throwaway containers ([results](#what-the-trial-showed)).

## The gap

Before this, HTTPS was optional and ended at the web server. Behind it, everything crossed Docker's networks unencrypted: database passwords, extracted values, sign-in tokens and whole documents. No service checked either that it talked to the real database or storage.

**What encryption adds here.** On one machine the gain is small. Reading that traffic needs administrator rights in Docker's virtual machine, and whoever has those can read the data itself. It matters once services run on several machines, or where a rule demands encryption in transit. It doesn't protect stored data: on this Mac FileVault does, and encryption of the volumes stays a separate open item.

## The plan

**One small certificate authority (CA) for AURORA.** A one-shot service `certs` creates it on the first start, and a certificate for each server. The clients trust only this CA and check the server's name.

| Decision | Choice | Why |
|---|---|---|
| Where the keys are | One Docker volume per server, readable only by that server's user. The CA's key is in a volume that only `certs` sees | PostgreSQL refuses a key that another user could read, so a folder of the Mac doesn't work. A taken-over service can't make certificates |
| How `certs` runs | Without network, with the single right to change a file's group | It holds the most valuable key |
| Renewal | CA 10 years, servers 2 years. Every `make up` renews a certificate with less than a year left; the server uses it from its next start | The CA stays, so services that keep running still accept the renewed ones. The old certificate is good for up to another year, so nothing has to restart at once |
| What the CA may sign | Only the servers' names, `localhost` and this computer's own addresses | Somebody who tells their browser to trust it isn't at risk from a false certificate for another website |
| Unencrypted connections | Refused by the database and the storage, not only avoided by the clients | Otherwise a wrong setting would go unnoticed |
| Clients | Settings only: `PGSSLMODE=verify-full`, `PGSSLROOTCERT`, `AWS_CA_BUNDLE` | No change to the Python code |

## Steps

Each is useful alone, with its own tests and commit.

1. **PostgreSQL.** The `certs` service; the database accepts only TLS 1.3 from the network; every client checks it, `pg_dump` included. Carries the most sensitive values.
   - Files: `docker-compose.yml`, a new `infrastructure/certs/`, a new `pg_hba.conf`, `tests/unit/test_compose_networks.py` and a new test, the runbook, ADR 0013.
   - Programs on the Mac keep working on `localhost:5432`: they encrypt by default, without checking the certificate.
2. **MinIO.** It then speaks only HTTPS.
   - Files: `docker-compose.yml`, `infrastructure/minio/storage-users.sh`, `scripts/restore.sh`, `scripts/check-storage-users.sh`, `tests/failures/test_restore.py`, the integration tests' settings.
   - The tests on the Mac need `https://localhost:9000` and a copy of the CA's certificate, which `make infra` puts in `artifacts/`.
3. **The API,** for the web server and Prometheus.
   - Files: `docker-compose.yml`, `scripts/start-api.sh`, `infrastructure/docker/nginx/app.conf`, the Prometheus configuration, `scripts/check-web-tls.sh`, `tests/failures/stack.py`, the README.
   - **Decided 2026-12-16 by the user:** the API answers only over HTTPS. So the web server always serves HTTPS too, port 8000 is no longer published, and port 8080 only sends browsers on ([runbook](../operations/runbook.md#https)).
4. **Expiry.** An alert 30 days before a certificate ends, for a system that nobody restarts for a year.
   - The API asks every server, every ten minutes, which certificate it shows, and reports the end as `aurora_certificate_expiry_timestamp_seconds`. Looking at the files instead would miss a server that still uses its old certificate. It covers a certificate of your own in `infrastructure/tls/` too, and the CA.

**Left out:** the workers' metrics and Grafana's connection to Prometheus. They carry counts and times, no document data and no passwords.

## Risks

- **A mistake stops AURORA from starting.** So each step is tried on the disposable stack first, with the browser tests and the failure tests, and the deployment is updated only after a backup.
- **An existing installation changes over in one `make up`.** The step is tested on a stack made by the version before it, not only on a new one.
- **A server keeps its old certificate until it restarts.** Step 4's alert looks at the certificate a server really uses, not at the file.

## What the trial showed

2026-12-16, with the images AURORA uses:

- The API image's database and storage clients and the backup image's `pg_dump` connected with settings alone (TLS 1.3 for the database).
- **Refused, for both the database and the storage:** no encryption, a certificate from another CA, the right server under another name.
- **MinIO's present health check never succeeds over HTTPS.** It needs the address `https://localhost:9000` and the CA.
- **Cost.** The range of median times, from three runs for the database and two for the storage:

  | | Unencrypted | Encrypted |
  |---|---|---|
  | Query on an open connection | 0.06–0.09 ms | 0.08–0.10 ms |
  | New database connection | 4.3–6.2 ms | 6.5–8.7 ms |
  | Write 5 MB to the storage | 26–40 ms | 36–44 ms |
  | Read 5 MB from the storage | 8–16 ms | 12–14 ms |

  The services keep their database connections open, and processing a document takes seconds, so this shouldn't be noticeable. The whole pipeline wasn't measured.

## Alternatives considered

- **Encrypting the network instead** (WireGuard, or Docker Swarm's encrypted networks). Less to change, but no service could check whom it talks to, and Docker Compose on one machine doesn't offer it.
- **A service mesh.** Made for Kubernetes; far too much for nine services.
- **Client certificates instead of passwords.** Every service already has an account of its own with a long random password, which encryption then protects.
