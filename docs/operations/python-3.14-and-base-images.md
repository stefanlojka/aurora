# Python 3.14 and pinned base images

**Status: planned (2026-12-15), not started.** It starts after release 1.1.8, so that release isn't measured on two Python versions. The Debian packages are pinned with option A ([decision](#decision-the-debian-packages)).

## Why

- **Python 3.12 was the starting choice, not a decision.** No record gives a reason. 3.12 gets security fixes until October 2028, but no other bug fixes. 3.14 is the newest version that has had a year to mature (3.15 came out in October 2026, and libraries may not offer packages for it yet).
- **The images aren't reproducible.** Every Python image starts from `python:3.12-slim`, the web image from `node:24-slim` and `nginx:1.30-alpine`, and those tags move. Each build also upgrades all Debian packages (`apt-get upgrade`, [ADR 0013](../adr/0013-deployment-hardening-and-supply-chain.md)). So the same commit can build a different Tesseract on another day, and the measured OCR results depend on Tesseract 5.5.0 and its language data. This is the open item "Still unlocked: base image tags" in the [todo](../todo.md).

Both changes rebuild every image and need the same checks afterwards, so they are done together.

## What stays the same

- **The ML libraries.** numpy 2.5.5, scipy 1.18.1, scikit-learn 1.9.1 and joblib 1.6.0 stay as they are. A model package is a pickle that the inference worker loads only under the versions it was trained with (`ml/environment.py`). The Python version is recorded but not checked, because it doesn't change how these pickles load. So the trained models, 1.1.6 in the current deployment included, keep working without being trained again.
- **The other locked packages,** unless one has no package for 3.14 (step 1).
- **Tesseract 5.5.0 and its English and Swedish data.** Today's images are on Debian 13.8, with Tesseract `5.5.0-1+b1` and language data `1:4.1.0-2`. `python:3.14-slim` should be on the same Debian release; step 1 checks this.

## Steps

### Step 1: do the packages exist?

In `python:3.14-slim`, for both arm64 (this Mac) and amd64 (CI), try installing every version in `constraints.txt` and `constraints-experiments.txt` from ready-built packages only (`pip install --dry-run --only-binary=:all:`). Check the Debian release and the Tesseract packages in that image.

This downloads the `python:3.14-slim` image and the packages' metadata, as an image build does.

**Passes when:** the four ML libraries have 3.14 packages for both platforms at their pinned versions, and the image offers the same Tesseract and language-data packages as today.

**Otherwise stop and report.** New ML versions would mean training every model again and new model versions. That is a separate decision: scikit-learn 1.10.0 trained today's configuration to a calibration that fails the gate (ECE 0.124 against 0.067). Other packages without 3.14 packages are listed, with the nearest version that has them. The optional experiment extras (torch, MLflow) are reported but don't block.

### Step 2: pin the base images by digest

- **Dockerfiles:** `FROM python:3.14-slim@sha256:…`, `node:24-slim@sha256:…` and `nginx:1.30-alpine@sha256:…`.
- **Compose and CI:** pin the service images the same way: `postgres:17-alpine`, `redis:8.6-alpine`, `grafana/grafana:13.3.2` and `prom/prometheus:v3.16.0`, in `docker-compose.yml` and in CI's service containers. MinIO and Trivy already are.
- **Updates:** Dependabot keeps proposing updates, now as digest changes, after its 7-day cooldown. Each one is then a visible change that CI tests, not a silent one. Its rule against new Python minor versions stays.

### Step 3: pin the Debian packages that shape results

Option A, the project owner's choice ([decision](#decision-the-debian-packages)):
- the OCR image installs `tesseract-ocr=5.5.0-1+b1`, `tesseract-ocr-eng=1:4.1.0-2` and `tesseract-ocr-swe=1:4.1.0-2` exactly;
- CI checks the installed version and the language data's hashes (`ml.preprocessing.ocr.language_data`) against the values recorded with the OCR measurements;
- everything else keeps being upgraded at build time for security fixes, as ADR 0013 decided.

### Step 4: move to Python 3.14

- **Python version:** `requires-python = ">=3.14"`, ruff's `target-version = "py314"`, `actions/setup-python` in CI, `make install` (`python3.14`) and the lock script's image (`scripts/lock_dependencies.sh`).
- **The lock:** re-resolved with `scripts/lock_dependencies.sh add`, which keeps every present version. So only Python changes, apart from packages that step 1 found without 3.14 packages.
- **Local development:** `.venv` is created again with Python 3.14 (on this Mac: `brew install python@3.14`, which the project owner runs).
- **Docs:** everything that names 3.12 (README, architecture, runbook, image table in the diagrams, Dependabot comment).

### Step 5: prove nothing changed

Each must pass before the change is committed:

1. **Tests:** lint, unit and ML tests, integration tests, failure tests and the browser tests pass.
2. **The models:** `make evaluation-check` reproduces the published evaluation of 1.1.7 and 1.1.8. The registered packages load in the new inference image without a version mismatch. On synthetic validation, the old and new images give every document the same type and the same probabilities (difference under 1e-9).
3. **The OCR:** Tesseract's version and language-data hashes are the recorded ones. The samples and the 150 synthetic pages of the OCR evaluation give the same text in the old and new OCR images.
4. **Security:** Trivy finds no new fixable HIGH or CRITICAL finding.
5. **Speed:** the time per scanned page, and per inference, is no more than 10% slower than in today's images.

If one fails, report what differs before going on.

### Step 6: record it, then deploy when asked

- **Record:** add a line to ADR 0013 (base images and Debian packages), plus the decision on Python and the result of step 5. Close the todo item.
- **Deploy:** the project's own deployment changes only when the project owner asks: a backup, then `make up`, which builds the new images. The stored models keep working, because the ML libraries are the same.
- **Going back:** revert the commit and rebuild.

## Decision: the Debian packages

The project owner chose option A on 2026-12-15.


| Option | Effect | Cost |
|---|---|---|
| **A. Pin Tesseract and its language data; upgrade the rest (chosen)** | What shapes OCR results can't change by accident; security fixes for everything else still come with each build | When Debian replaces a pinned version (for a security fix), the archive drops the old one and the OCR image no longer builds. That build failure is then a deliberate Tesseract update: measure the OCR again before taking it |
| B. Everything from a fixed day (`snapshot.debian.org`) | Every build installs exactly the same packages | Security fixes only arrive when someone moves the date. That reverses ADR 0013's choice and makes Trivy findings stay until then |
| C. Leave the packages as they are; pin only the images | Simplest | Tesseract can still change in any build, which was the reason for this step |
