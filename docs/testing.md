# Testing

| Layer | Where | Run |
|---|---|---|
| Unit | `tests/unit` | `make test` |
| Models and rules | `tests/ml` | `make test` |
| Integration, with real PostgreSQL, storage and Tesseract | `tests/integration` | `make test` |
| Single screens, simulated API, also phone size | `frontend/web-app/tests` | `make web-test` |
| Whole system in a browser | `frontend/web-app/e2e` | `make e2e` |
| Failures: workers killed or frozen, database or storage down, restore | `tests/failures` | `make failure-test` |
| Published results still reproduced | `scripts/check_evaluation.py` | `make evaluation-check` |

Integration tests use the database `aurora_test` and buckets of their own, which each run removes at the end.

**A change is done** when its tests pass, access rules and failure cases are considered, logs hold no document content, and the documentation matches.

**ML results** are measured on data held out from training. Pass marks for a trial are written before it runs, a check runs once, and its result is recorded whether it passes or fails.

## CI

`ci.yml` runs on every push and weekly: lint and import rules, migrations, all tests, retraining the production model, image builds with a vulnerability scan, the browser tests and the failure tests. `audit.yml` checks dependencies for known vulnerabilities. Outside the public repository, start both by hand.

## Dependencies

- Python packages are locked with hashes (`make lock`), actions and images are pinned.
- Dependabot proposes updates that are at least 7 days old. **That doesn't cover an image that was only rebuilt:** check its build date with `docker buildx imagetools inspect <image>@<digest> --format '{{json .Image}}'` and wait until it is 7 days old.
- A vulnerability without a fix is accepted only in `audit.yml`, with a reason and an entry in [to do](todo.md).
- After changing an ML library, train, register and promote a new model version.

**Style:** 4 spaces in Python, TypeScript, shell and Dockerfiles; 2 in YAML, JSON and Markdown.
