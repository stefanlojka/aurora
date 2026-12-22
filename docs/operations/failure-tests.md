# Plan: automated failure tests

**Status: all four steps are built (2026-12-13): `make failure-test` runs all eight scenarios, a ninth since 2026-12-15, and CI runs them on every push.** The trial run below describes the system before step 1. [A storage outage](#decision-storage-outages): documents wait for up to 1 hour.

## Goal

The recovery rules ([runbook](runbook.md#failure-handling-how-the-pipeline-recovers-by-itself), [ADR 0002](../adr/0002-asynchronous-processing-and-job-lifecycle.md)) are tested inside one process, where a "crash" is a changed database row. Nothing in CI stops a real worker, database, queue or file store while a document is being processed. These tests will do that on the full Docker Compose stack.

They close three items in [todo](../todo.md#testing-gaps): worker crashes, database and storage outages, and the OCR time limits.

## What a trial run showed

Every fault was tried by hand on 2026-12-13, on a temporary copy of the stack, with a 12-page scan (about 10 s of OCR). Two waiting times were shortened: the lease to 15 s (normally 300 s) and the stuck-run limit to 1 min (normally 10 min). Each case was tried once, so the times are a guide and not a guarantee.

| Fault during OCR | Result | Ready after the fault |
|---|---|---|
| Child process killed | recovered, attempt 2 | 28 s |
| Whole worker killed, started again after 5 s | recovered, attempt 2 | 57 s |
| Worker frozen for 100 s, then woken | recovered, attempt 2; the late result was discarded | 113 s |
| Child process frozen, 20 s limit | recovered, attempt 2; the frozen process was killed at 80 s | 64 s |
| Task limit of 2 s | `FAILED` after 3 attempts, with the reason; reprocessing worked | 21 s |
| Database down 60 s | recovered, attempt 2 | 101 s |
| Queue down 60 s | recovered; an upload made meanwhile was accepted and processed | 109 s |
| Storage down 8 s | recovered on the last attempt | 25 s |
| **Storage down 30 s and 60 s** | **`FAILED`; someone has to reprocess the document** | - |

In the four cases where a worker or child process was killed or frozen, the document ended with one run, one prediction, 12 pages and one prediction event in the audit log: nothing was lost or stored twice.

The trial found three things the existing tests couldn't show, and reading the code for step 1 a fourth:

1. **A short storage outage fails documents for good.** The three attempts are spent about 15 s after the first error (waits of 5 s and 10 s). Every document a worker picks up during the outage is affected, and documents can only be reprocessed one at a time.
2. **An upload during a database outage gets a 500** (`internal_error`), where a storage outage gives a 503 (`storage_unavailable`). A client can't tell that trying again later makes sense.
3. **When the queue came back, the OCR worker crashed inside Celery** (`Unrecoverable error: AttributeError`). It only recovered because Docker restarts it. The other workers reconnected by themselves.
4. **Inference didn't wait for storage at all.** It went on without the OCR artifact, so the result had no boxes, and fields the OCR was unsure of weren't flagged.

## Decision: storage outages

The project owner chose option A on 2026-12-13.

| Option | Effect | Cost |
|---|---|---|
| **A. Wait for storage (chosen)** | While storage can't be reached, the stage is tried again after 5 s, 10 s and so on up to every 5 min, for at most 1 hour after storage first failed. Then it fails as today. | A small change in `stages.py` and `storage.py`, and an ADR 0002 update |
| B. Keep it and document it | The test expects `FAILED` with a clear reason, and that reprocessing works. | None now; manual work after each outage |

For A, only "storage can't be reached" may wait. A missing file or a refused login must still fail after three attempts, because waiting doesn't fix them. Attempt numbers must keep rising, since they protect against late results, so an outage raises the limit of that stage instead of not counting the attempt.

## Scenarios

| # | Fault | Passes when |
|---|---|---|
| 1 | Child process killed during OCR | ready for review on attempt 2 |
| 2 | Whole OCR worker killed, then started | ready for review on attempt 2 |
| 3 | OCR worker frozen until its lease has passed, then woken | ready for review; the late result is discarded |
| 4 | Child process frozen, with a 35 s limit (20 s for the OCR, which stops 15 s before the limit; 20 s until 2026-12-17) | ready for review; the frozen process is killed |
| 5 | Task limit too short | `FAILED` after 3 attempts with the reason (the OCR's own time budget, Tesseract's timeout or the stage's limit, whichever comes first); reprocessing works |
| 6 | Database down 30 s | ready for review; an upload meanwhile gets a 503 and leaves no document behind |
| 7 | Queue down 30 s | ready for review; an upload meanwhile is accepted and processed |
| 8 | Storage down 60 s (planned: 30 s) | ready for review after more than three attempts. An upload meanwhile gets a 503 and leaves no document behind |
| 9 | Every second reading of a scanned page fails (language data the worker doesn't have; added 2026-12-15) | ready for review on attempt 1 with the first reading; the failures are logged and counted in `aurora_ocr_second_readings_total` |
| 10 | The picture of a scan with its own text can't be read (language data the worker doesn't have; added 2026-12-22) | ready for review on attempt 1 with the text it brought; the failure is logged and counted in `aurora_ocr_text_layer_checks_total` |

`test_restore.py` (added 2026-12-13) tests the backups with the real scripts: the daily service after two missed days, a read-only folder, a full disk, and [the restores](runbook.md#backup-and-restore).

After **every** scenario, the same checks run:

- the document has the expected number of runs (one, or two if it was reprocessed), one prediction and one `prediction.recorded` event;
- each page is stored once;
- no stage is left `running` or `pending` in a run that is finished, apart from the stage after a failed one;
- a new document is processed normally within 60 s, so the system itself has recovered.

## Design

- **Where:** `tests/failures/`, written in pytest. They use the HTTP API, `docker compose`, and read-only database queries for the checks. `make test` doesn't run them.
- **Never on a real stack.** The tests kill services. `scripts/check-stack.sh` starts a separate stack (project `aurora-check`, own ports, volumes, image tags and generated secrets) and removes it afterwards. The tests can reach only that stack: every command goes through the script, which sets the project name and refuses to start if a port or image would be shared. It also ignores settings exported in the caller's environment. `make failure-test` does all of it.
- **Hit the right moment.** The test waits until OCR is running, then injects the fault, and repeats the attempt until a busy process was really hit. One trial run missed because it struck between two pages. A test whose fault didn't hit must fail, not pass.
- **No automatic retries in CI.** A test that fails now and then is either a bug in the test or in AURORA.
- **CI:** a separate job next to the end-to-end job, so neither slows the other. When a test fails, the logs of all services, the unfinished stages and the queue lengths are saved at that moment to `artifacts/failure-logs/`, because later tests recreate containers and their logs go with them. CI prints the workers' part and keeps everything as the download `failure-test-logs` (since 2026-12-14). `make failure-test` also saves the logs at the end to `artifacts/failure-test.log`.

**Cost:** about 10 min for the scenarios. In the first CI run (2026-12-13, commit `1d618af`) all eight passed in 9 min 51 s and the whole job took 13.1 min. CI took 22 min in total; without this job it would have been done after about 13.

## Steps

1. **Fix what the trial found** (done 2026-12-13, [result](#result-of-step-1)): the storage decision above, and a 503 when the database is unreachable. With unit and integration tests, and updates to ADR 0002 and the runbook. The Celery crash gets a runbook entry; scenario 7 watches it.
2. **The separate stack and scenarios 1 to 5** (worker faults; done 2026-12-13, [result](#result-of-step-2)).
3. **Scenarios 6 to 8** (outages; done 2026-12-13, [result](#result-of-step-3)).
4. **The CI job,** then update the runbook, [testing](../05-testing-quality.md), the case study's claim that this was only tried by hand, and the to-do list.

Each step is its own commit.

### Result of step 1

- Documents wait for storage, inference included, and an unreachable database gives a 503 ([ADR 0002](../adr/0002-asynchronous-processing-and-job-lifecycle.md), [runbook](runbook.md#failure-handling-how-the-pipeline-recovers-by-itself)). The hour is counted from the first storage error and not from the start of the run, so a document that queued for a long time also gets it. This needed a new column (migration 0003).
- `tests/integration/test_outages.py` covers it. Ten changes that break it on purpose were each caught.
- Tried again on a temporary copy of the stack, once: with storage down for 60 s, the 6 documents in progress or queued were all ready for review 34 s after it came back, with one run and one prediction each. Before, such documents failed.

### Result of step 2

- Scenarios 1 to 5 passed 5 times in a row on one machine (2026-12-13), in 5.5 to 6.3 min per run. Building and starting the stack took about 1 min more with a warm build cache.
- Each of these changes, made on purpose in the separate stack, was caught:

  | Change | Scenarios run | Failed |
  |---|---|---|
  | No reconciler | 1, 2, 3 | all three: the document was never recovered |
  | No check for late results | 3 | 3: the late result wasn't discarded |
  | No hard time limit | 4 | 4: the frozen process was never killed |
  | No retry after an error | 5 | 5: one attempt instead of three |

- The containers of the normal stack were the same before and after. The first run downloaded `postgres:17-alpine`, whose tag was missing on that machine. The two stacks share such third-party images, and `stop` removes only AURORA's own `:check` images.
- The very first run failed in scenarios 4 and 5 because of the tests themselves: the test suite's bucket names reached the restarted worker through the environment. The script now ignores the caller's settings.

### Result of step 3

- All 8 scenarios passed 5 times in a row on one machine (2026-12-13), in 9.6 to 10.1 min per run.
- Each of these changes, made on purpose in the separate stack, was caught:

  | Change | Scenarios run | Failed |
  |---|---|---|
  | No waiting for storage | 8 | 8: the document failed |
  | A database outage gives a 500 again | 6 | 6: 500 instead of 503 |
  | No reconciler | 6, 7 | both: the document was never recovered |

- Storage is down for 60 s instead of 30 s. The three ordinary attempts are over about 15 s after the OCR is done, so on a slow machine a 30 s outage could end before the fourth attempt, and the test wouldn't show the waiting.
- **A slow machine broke the database test, not AURORA.** With the OCR worker limited to half a CPU, scenario 6 failed once: the OCR of 12 pages outlasted the outage, so the worker never needed the database while it was down. The three outage tests now use 6 pages. They then passed 3 times in a row at half speed and once at normal speed.
- The OCR worker's crash in Celery when the queue comes back was seen again, once. Docker restarted the worker and nothing was lost. The test doesn't require the crash, so it will keep passing if Celery fixes it.

**Added later:** `test_redis_access.py` (2026-12-13) had three tests of Redis: workers ignore remote commands, the OCR worker can't reach the others' jobs, and a worker can put unfinished messages back ([plan](../security/redis-accounts.md)). After every test, Redis also had to have refused none of the services' commands.

**Since 2026-12-15 there is no Redis** ([ADR 0015](../adr/0015-postgresql-job-queue.md)): the queue is in the database. `test_redis_access.py` and the queue outage scenario went; the database outage scenario now also covers the queue. The crash inside Celery when the queue came back can't happen any more. The restore test leaves `scheduled_jobs` out of its row-by-row comparison, because the reconciler updates its row every minute, and checks that the four jobs come back instead.

## Done when

- All scenarios pass 5 times in a row locally, and then in CI.
- The tests notice broken recovery. Each of these changes, made on purpose, fails at least one scenario: no reconciler, no check for late results, no retry after an error.
- The user's own stack is untouched by `make failure-test`: same containers and images before and after.

## Not included

- **Losing data** (a deleted volume, a full disk): that is what [backups](runbook.md#backup-and-restore) are for.
- **Faults during inference.** It takes milliseconds, so it can't be hit reliably, and it uses the same recovery code. The existing integration tests cover it.
- **Network faults** such as slow or broken connections between services: they need an extra tool. Stopping a service covers the more common case.
- **The normal waiting times.** The tests use a 15 s lease and a 1 min stuck-run limit; the real values are 300 s and 10 min. The logic is the same, the waiting isn't.
