# Plan: encrypted, automatic backups

**Status: the open questions are decided (2026-12-13); all three steps are done.** How to use it is in the [runbook](runbook.md#backup-and-restore); "today" below means before step 1.

## Goal

AURORA backs itself up every day without anyone thinking of it. A copy that falls into the wrong hands is useless, and a restore is known to work, also on an empty machine.

## Why

- **Backups only happen when someone runs `make backup`.** On 2026-12-13 the only recent one was deleted to free disk space, and nothing pointed out that none was left.
- **They aren't encrypted.** A backup holds every document, the extracted values, the audit trail and the password hashes. It can't be put on a shared drive or in cloud storage as it is.
- **They are on the same disk as AURORA,** so a broken disk takes both.
- **The script uses the root accounts** of the database and the object storage.
- **It copies too much.** It takes every bucket, including the ones the automated tests leave behind: the same deployment's backup was 484 MB with them and 29 MB without.

## Recommendation

A small `backup` service in `docker-compose.yml` that writes one encrypted file per day.

| Question | Choice | Why |
|---|---|---|
| Encryption | [age](https://age-encryption.org) with a key pair | The service holds only the public key. It can make backups but can't read one, and neither can anyone who takes it over. The private key is needed only for a restore |
| When | Every 10 minutes (planned: every hour) it checks whether the newest backup is older than 24 h | A fixed time is missed whenever the computer is off or asleep |
| Content | The database and AURORA's three buckets | No test buckets, and not `.env`: a restore works with a new one |
| Accounts | `aurora_backup`, read-only in the database and in the object storage | No root credentials in a service that runs all the time |
| Where | `AURORA_BACKUP_DIR`, by default `backups/` | Point it to another disk or a synced folder; encryption makes that acceptable |
| How long | 7 daily and 4 weekly backups; never the newest one | A deleted document is gone from the backups too after about five weeks |
| Noticing failures | The service turns unhealthy, and an alert fires, when the newest backup is over 36 h old | A backup that silently stopped is worse than none |

**The private key is the critical part.** `make backup-key` creates the pair once, writes the public key to `.env` and shows the private key once, to be kept in a password manager. **Without it no backup can be restored, and nobody can recover it.** If the public key is missing, the service doesn't write an unencrypted backup: it stays idle and an alert says that backups are off. (Planned was that it stops with an error, but then `make up` would fail on every installation without a key.)

## Checked so far

- **A read-only account is enough** (2026-12-13, in a throwaway container without network). With PostgreSQL's built-in role `pg_read_all_data`, `pg_dump` took 0.08 s. The restored copy was identical to the original, and deleting a document was refused. Step 1 grants reading AURORA's own tables instead, because the built-in role also shows the password hashes of all database accounts.
- **No download from unknown sources:** Debian 13, which the images already use, packages both `age` (1.2.1) and the PostgreSQL 17 client.

## Risks

| Risk | Handling |
|---|---|
| The private key is lost | `make backup-key` says so clearly and asks for the saved key before it changes anything. The runbook advises a second copy on paper |
| Backups look fine but can't be restored | A test restores one into an empty stack and compares every table and file |
| Two backups get mixed up, or one is cut off | The file gets its final name only when it is complete. `age` detects any change or missing end while decrypting |
| Someone replaces a backup with one of their own. The public key isn't secret, so `age` can't detect that | A restore is started by hand, from a folder only the owner can write to. Not covered beyond that |
| The disk fills up | Old backups are removed only after a new one succeeded. A failed one leaves no partial file |
| A long break or a new machine: the first new backup, perhaps of an empty system, makes all the old ones look expired | The newest seven always stay, however old |
| The container can't write to the folder (another user on Linux, a disk that Colima doesn't share) | It refuses to write to a folder without the marker file that `make backup` puts there, logs a clear error, turns unhealthy and tries again |
| A restore brings back documents that were deleted | As today: the next retention run deletes expired ones again; others must be deleted again by hand |

## Steps

Each step is its own commit.

1. **The encrypted backup and its restore (done 2026-12-13).** The read-only accounts, `make backup-key`, a command that writes one encrypted file, and `scripts/restore.sh` for the new files. The old folders can still be restored. With a test that makes a backup on the disposable stack, empties it, restores and compares.
   - **Bug found by that test, older than the encryption:** restoring on a new machine left every new document failing. A fresh installation trains its own model, and the storage client kept that file, because it had the same size as the one in the backup and was newer. Its checksum then didn't match the restored database, so AURORA refused to load it. The restore now copies every file, whatever is there.
2. **The daily service:** the schedule, removing old backups, the health check, the metric and the alert. With tests for a missed day, a failed backup and a full or read-only folder. **(Done 2026-12-13.)**
   - The folder needs a marker file. When a disk isn't connected, Docker gives the container an empty folder that it can write to, and the backups would disappear inside Docker's virtual machine.
   - **Found on the way:** Prometheus didn't read changed alert rules after `make up`, because Docker doesn't restart a container when only a mounted file changes. The running deployment still had the rules from before the alert emails, without the text that the emails show. Prometheus now notices changes itself.
3. **Switch the deployment:** create the key, set the folder, make the first backup and try to restore it on the disposable stack. Then delete the unencrypted ones, if the owner agrees.
   - **Switched and tried on 2026-12-13.** The owner created the key and keeps the private half. The service made its first backup two seconds after it started: 228 files, 29.8 MB.
   - **The trial restore was identical:** the owner restored that backup into an empty disposable stack with the saved private key. All 16 tables (6,960 rows) and the contents of all 228 files matched the running deployment.
   - **The two unencrypted backups are deleted,** with the owner's approval.

## Done when

- A backup made by the service restores into an empty stack, and all documents, files and audit events match.
- The service's own credentials can't change any data or open any backup. A test tries both.
- A missed or failed backup shows up as unhealthy within 36 h.
- No service needs the root accounts for backups.

## Alternatives

- **restic.** It encrypts, removes old backups and stores only what changed. But the service would hold the password that opens all earlier backups, and they would need its own storage format. At 29 MB per backup the saved space doesn't matter. It becomes the better choice at many gigabytes.
- **A scheduled job on the Mac** (launchd). It needs no new service, but works only on this computer and needs the root accounts.
- **Only rely on disk encryption.** FileVault protects this disk, not a copy anywhere else.

## Not included

- **Continuous backup** (point-in-time recovery). Up to a day of work can be lost, or more while the computer is off.
- **Uploading to a cloud provider.** A synced folder does that without credentials in AURORA.
- **Its own message when the alert fires.** It goes out like the other alerts, as an [email](runbook.md#alert-emails) once a mail server is set.

## Decided

By the project owner on 2026-12-13:

- **The backups go to `backups/` for now.** That covers a mistake, a bad update or a lost Docker volume, but **not a broken or lost disk**. `AURORA_BACKUP_DIR` moves them to another disk or a synced folder later, without a code change.
- **7 daily and 4 weekly backups are kept,** so a deleted document is gone from the backups too after about five weeks. After a break of weeks it takes up to seven backups longer, because the newest seven always stay.
