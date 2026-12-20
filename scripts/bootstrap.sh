#!/bin/sh
# One-shot initialisation, safe to run on every `docker compose up`:
#  1. apply database migrations; create the services' least-privilege roles
#  2. create object-storage buckets
#  3. seed demo users (only when AURORA_SEED_DEMO_USERS=true)
#  4. if no production model exists: train, evaluate and register models
#     reproducibly from the versioned synthetic dataset.
#       0.9.0  original training layouts  -> fails its quality gates (kept as evidence)
#       1.1.19 more diverse layouts       -> passes gates, promoted to production
#     (1.0.0 and 1.1.0 to 1.1.9 were the same configuration with extractors rules-1.1.0 to
#     rules-1.11.0; they can no longer be reproduced from this code. 1.2.1 is also trained
#     on third-party data, which is never part of the image (`make train-external`). Upgrading a deployment is a manual step: see the runbook.)
set -eu
cd /app

echo "[bootstrap] migrating database"
alembic -c backend/alembic.ini upgrade head
python -m app.cli ensure-db-roles

echo "[bootstrap] preparing object storage"
python -m app.cli init-storage

echo "[bootstrap] recording the metadata hashes of models registered before migration 0014"
python -m app.cli record-model-hashes

echo "[bootstrap] seeding demo users"
python -m app.cli seed-demo-users

if python -m app.cli model-status >/dev/null 2>&1; then
    echo "[bootstrap] production model present: $(python -m app.cli model-status)"
else
    echo "[bootstrap] no production model: training bootstrap models (takes ~1-2 minutes)"
    OUT=/tmp/aurora-models
    python -m ml.training.train_classifier --version 0.9.0 --template-set v1 --out "$OUT"
    python -m ml.training.train_classifier --version 1.1.19 --template-set v2 --out "$OUT"
    python -m app.cli register-model "$OUT/document-classifier/0.9.0"
    python -m app.cli register-model "$OUT/document-classifier/1.1.19" --promote
fi
echo "[bootstrap] done"
