# ADR 0008: Local authentication, role permissions and document-level access groups

- **Status:** accepted (2026-12-09)
- **Related:** [threat model](../security/threat-model.md), [API: authorization](../api/README.md#authorization)

## Context

Users are admins, reviewers and read-only staff, and integration clients are machines. Documents belong to organizational areas, such as finance and social services, and medical certificates must not be visible to finance staff. Authorization must also hold for search, lists, counts and exports, not only for direct fetches.

## Decision

- **Users:** local accounts with Argon2id password hashes. Login returns a short-lived **JWT** (HS256, issuer and audience checked, 60 min). Failed logins return a generic message and are audited.
- **Integration clients:** an `integration` role that **can't log in with a password**. They use random API keys sent in `X-API-Key`. Only a lookup prefix and a SHA-256 hash are stored, and a key is shown once.
- **Two checks on every document operation:**
  1. Role → permission, from a static matrix in `app/identity/policy.py`.
  2. The document's `access_group` must be one of the principal's groups. Admins see all groups.
- **Enforced in the data-access layer.** `access.visible_documents(principal)` is the base of every list, search, queue and overview query, and `access.get_document_for` handles single fetches.
- **An invisible document returns 404**, exactly like a missing one.
- The integration API returns only `APPROVED` results within the client's groups. Every read is audited.

## Alternatives considered

- **External IdP (Keycloak or OIDC):** the right choice for production SSO and MFA. It adds a stateful service and realm configuration, so it was deferred. The `Principal` abstraction (id, role, groups) means an OIDC adapter would replace only token verification and group mapping.
- **Row-level security in PostgreSQL:** strong defense in depth, but it needs per-request database roles or session variables and makes the reconciler and workers more complex. The query-layer filter combined with tests was chosen. RLS remains a possible hardening step.
- **Returning 403 for other groups' documents:** reveals that the document exists. Rejected.
- **Tokens in httpOnly cookies:** protect against token theft through XSS, but require CSRF protection. A `sessionStorage` bearer token plus a strict CSP was chosen for simplicity. The trade-off is recorded in the threat model.

## Consequences

- Authorization is covered by integration tests: unauthenticated access, the role matrix, cross-group access, uploads into foreign groups, reader restrictions, download auditing, and search filtering. A Playwright test covers cross-group visibility in the UI.
- There is no rate limiting, lockout, MFA or token revocation yet. These are residual risks documented in the threat model.
- Access groups are a flat list, with no hierarchy and no per-field masking.
