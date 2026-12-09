# Kubernetes (not implemented)

This directory is intentionally empty. AURORA runs on Docker Compose. The spec ([06 §7](../../docs/06-infrastructure-operations.md)) allows Kubernetes only once there is a concrete deployment or scaling reason, and there is none yet. The services are stateless apart from PostgreSQL, Redis and MinIO, and every service has health checks, so a later migration would mostly be packaging.
