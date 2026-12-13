# Plan: a Redis account per service

**Status: accepted (2026-12-13). Step 1 is done: the workers ignore remote commands. The accounts (step 2) aren't built yet,** so all services still share one password. A prototype was tried on the disposable stack ([below](#the-prototype)).

## Goal

Every service signs in to Redis as its own user and can do only what its part of the queue needs. Today the API, the three workers and the scheduler share one password with full rights. The database and the object storage already work per service ([ADR 0013](../adr/0013-deployment-hardening-and-supply-chain.md)).

## Why

Messages carry only a run id, and the workers read everything else from PostgreSQL, so Redis holds no document data. The risk is control over the other services. The OCR worker matters most, because it parses untrusted files.

Tried on 2026-12-13 from inside the OCR worker of a disposable stack, with only that worker's own credentials. The row about messages wasn't tried for "today"; it follows from the password's full rights. The last column is the prototype's result.

| From the OCR worker | Today | With this plan |
|---|---|---|
| Tell the other workers to stop taking work. They accepted it and were still reported healthy a minute later | yes | no |
| Shut down all workers (Docker restarted them) | yes | no |
| Start the retention job ahead of schedule (it deletes only documents that have expired anyway) | yes | no |
| Empty Redis, change its configuration, list all keys | yes | no |
| Read, take or delete another worker's messages | yes | no |
| Add jobs to the inference queue | yes | **yes**: handing over finished pages is its job |

The first two rows don't come from AURORA's code. They are Celery's remote control: every worker listens for commands from anyone who can sign in to Redis, and AURORA never uses it.

## Recommendation

1. **Switch off what AURORA doesn't use:** the remote control and the status messages between workers. This closes the first two rows without any new password, and it removes most of the Redis commands the workers send.
2. **Then give each service its own Redis user** (an ACL, built into Redis), limited to its queues.

| User | Adds jobs to | Takes jobs from | Also |
|---|---|---|---|
| `aurora-api` | `ocr` | | reads the length of all queues, for the metrics |
| `aurora-ocr` | `inference`, `ocr` (retries) | `ocr` | |
| `aurora-inference` | `inference` (retries) | `inference` | |
| `aurora-maintenance` | `ocr`, `inference` (lost jobs) | `maintenance` | |
| `aurora-scheduler` | `maintenance` | | |
| `default` (today's password) | | | everything; only the Redis container, `init` and tools on the host |

- **Whoever adds jobs to a queue may also read its length.** Celery asks for it before sending.
- **Each worker gets its own list of open messages.** Celery keeps messages that are being worked on in one shared place (`unacked`), where any worker could read or delete another's. The names can be set per service.
- **All workers can write to Celery's list of queue names** (`_kombu.binding.*`). AURORA's messages are sent straight to a queue and don't use it.

## The prototype

Tried on the disposable stack, with the users above and the remote control off:

- All nine sample documents were processed, and all 8 failure tests passed.
- As the OCR worker, 14 forbidden commands were refused. Its own two, adding jobs to `inference` and `ocr`, worked.
- Redis logged no refused command, neither while the samples were processed nor during the failure tests after the queue outage. That outage restarts Redis, which empties the log, so the real check must also look before it.

It also went wrong twice, and both belong in the real version:

1. **A missing right is silent.** The first try lacked the right to read the length of the inference queue. Every document stopped after the OCR, without an error in the UI: AURORA treats a failed hand-over as a lost message and tries again later, which failed the same way. Redis keeps a log of refused commands (`ACL LOG`), so the tests must check that it is empty.
2. **The Redis container didn't survive a restart,** because the start script couldn't overwrite the file with the users. The failure tests caught it.

## Found on the way

**One useless message a day.** Celery's scheduler adds its own cleanup job every night, in a queue named `celery` that no worker reads. A running deployment held four of them. They are tiny, but they never go away. Step 1 switches the job off. The [runbook](../operations/runbook.md#start-stop-upgrade) has the command that removes the old messages.

## Risks

| Risk | Handling |
|---|---|
| A missing right stops documents without a visible error | The browser and failure tests run with the new users, followed by a check that `ACL LOG` is empty |
| A Celery update needs a new Redis command | The same check. Python updates are manual and go through the tests |
| Jobs in progress during the upgrade, because the list of open messages changes its name | The reconciler sends them again, as after a crash. The runbook already advises letting the queue run empty first |
| Without remote control, `celery inspect` no longer works | Nothing in AURORA uses it. Logs, metrics and *Admin → Failed runs* show the same |
| An existing `.env` lacks the five passwords | Compose stops and names the missing one. The runbook gets the command |

## Steps

Each step is its own commit.

1. **Switch off the remote control, the status messages and the cleanup job** (done 2026-12-13, [result](#result-of-step-1)). With a test that the workers ignore remote commands and that only AURORA's two scheduled jobs exist.
2. **A user per service:** a start script for Redis that writes the users from `.env`, the new passwords in `docker-compose.yml` and `.env.example`, and the test that lists who holds which credential. A script tries what each user may and may not do, like `scripts/check-storage-users.sh`, and CI runs it. Then an upgrade on the disposable stack, the browser and failure tests with an empty `ACL LOG`, and updates to ADR 0002 and 0013, the [threat model](threat-model.md) (T6), the [runbook](../operations/runbook.md) and the [to-do list](../todo.md).

### Result of step 1

- Only settings and start options changed (`app/core/queue.py`, `workers/start-prefork.sh`). There are no new passwords.
- `tests/failures/test_remote_commands.py` sends the commands from the OCR worker of the disposable stack. No worker answers or restarts, and a new document is processed. With the old code the test fails, because the workers shut down.
- All 9 failure tests passed, in 10 min 37 s.
- The first two rows of the table above are closed. The others stay open until step 2.

## Done when

- Every "no" in the first table is proven by a test that tries it.
- The browser and failure tests pass, and Redis refused none of the services' commands.
- `REDIS_PASSWORD` is held only by `redis` and `init`.
- An upgrade from the previous version works with the runbook's command.

## Alternatives

- **Only step 1.** It is small and closes the two worst rows. A taken-over worker could still empty the queues or read and delete messages. The reconciler would repair that, so this is a reasonable place to stop.
- **PostgreSQL as the queue,** without Redis. It would remove the password and a service, and the [to-do list](../todo.md) already names it as the most debatable choice. But it replaces Celery's delivery, retries and scheduling ([ADR 0002](../adr/0002-asynchronous-processing-and-job-lifecycle.md)), which is far more work than this plan. Nothing here makes it harder later.
- **Signed messages.** They would stop forged jobs, but not deleted ones or an emptied Redis.

## Not included

- **Encryption between the services and Redis.** Traffic stays plaintext inside the compose network, as for the database and the object storage.
- **Flooding.** A taken-over worker can still fill the queues it may write to.
