# Kubernetes (not implemented)

This directory is intentionally empty. AURORA runs on Docker Compose. The [decision record](../../docs/decisions.md) (ADR 0001) allows Kubernetes only once there is a concrete deployment or scaling reason, and there is none yet. The services are stateless apart from PostgreSQL and MinIO, and every service has health checks, so a later migration would mostly be packaging.
