# ADR 0008: Local authentication, role permissions and document-level access groups

- **Status:** accepted (2026-12-09)
- **Related:** [threat model](../security/threat-model.md), [API: authorization](../api/README.md#authorization)

## Context

Users are admins, reviewers and read-only staff, and integration clients are machines. Documents belong to organizational areas, such as finance and social services, and medical certificates must not be visible to finance staff. Authorization must also hold for search, lists, counts and exports, not only for direct fetches.

## Decision

- **Users:** local accounts with Argon2id password hashes. Login returns a short-lived **JWT** (HS256, issuer and audience checked, 60 min). Its times are checked with a tolerance of 10 seconds (added 2026-12-14): without it, a token was refused as "issued in the future" when the server's clock was set back by a fraction of a second just after the sign-in. So a token works for up to 10 seconds longer than 60 minutes; ended sessions are still refused at once. Failed logins return a generic message and are audited.
- **Login throttling** (added 2026-12-11). 5 failed sign-ins on an account within 15 minutes, or 20 from one client address, lock it for 15 minutes: sign-in returns 429 with `Retry-After`, checked before the password, so a locked account is no password oracle. An unknown email counts and locks like a real one, so a lock reveals nothing about which accounts exist. Counts live in PostgreSQL (`login_throttle`), which login needs anyway, so no other service's outage can lock everyone out; rows are keyed by an HMAC of the email or address, so neither is stored. A successful sign-in resets the account's count. Admins can unlock an account early; locks and unlocks are audited. All four numbers are settings (0 turns a limit off). nginx overwrites `X-Forwarded-For` with the address it saw, so a client can't choose the address it is counted under. Since 2026-12-15 at most 3 passwords are checked at once. Each check takes 64 MB, so without this a flood of sign-ins could use up the API's memory and all its database connections; it also means that tries sent at the same moment get at most 2 past a lock. And nginx answers 429 above 10 sign-in requests a second from one address.
- **Ending sessions** (added 2026-12-11). Every user has a `token_version`, carried in each token as `ver`; a token whose version is not the user's current one is refused. Signing out on all devices (`POST /auth/logout-everywhere`), an admin's *End sessions* and deactivation raise it, so all of that user's tokens stop working at once. Role and group changes already apply on the next request, because each request reloads the user.
- **Signing out ends one session** (added 2026-12-14, [plan](../security/sign-out.md)). Until then it ended all of them. `POST /auth/logout` saves the token's random id (`jti`) in `ended_sessions`, and a token found there is refused. The row is deleted at a later sign-out, once the token has expired. Each browser tab has its own token, so the web app leaves a note in `localStorage` when a user signs out, and the user's other tabs in that browser end their sessions too. The audit log records `auth.logout` for one session and `auth.logout_everywhere` for all; an `auth.logout` from before this change ended all.
- **Company accounts** (added 2026-12-14, [plan](../security/company-sign-in.md)). An OpenID Connect provider can check who somebody is. AURORA still decides what they may do, issues its own session, and creates no users by itself. Off until a provider is configured. Not tried with a real provider yet. A user is found by the provider's permanent id, and only the first time by an email address the provider has verified. A connected user can't use an AURORA password any more, and `AURORA_PASSWORD_SIGN_IN` limits passwords for everybody else.
- **Integration clients:** an `integration` role that **can't log in with a password**. They use random API keys sent in `X-API-Key`. Only a lookup prefix and a SHA-256 hash are stored, and a key is shown once. Since 2026-12-15 an admin can list a client's keys and revoke a single one. **People and integration clients stay apart** (same day): a key is refused for anyone but an integration client and a session for anyone but a person, and a user can't be changed from one kind to the other. Otherwise a key, which never expires, would have carried an admin's rights after such a change.
- **Two checks on every document operation:**
  1. Role → permission, from a static matrix in `app/identity/policy.py`.
  2. The document's `access_group` must be one of the principal's groups. Admins see all groups.
- **Enforced in the data-access layer.** `access.visible_documents(principal)` is the base of every list, search, queue and overview query, and `access.get_document_for` handles single fetches.
- **An invisible document returns 404**, exactly like a missing one.
- The integration API returns only `APPROVED` results within the client's groups. Every read is audited.

## Alternatives considered

- **External IdP (Keycloak or OIDC):** the right choice for production SSO and MFA. It adds a stateful service and realm configuration, so it was deferred; since 2026-12-14 one can be connected (see *Company accounts*). The `Principal` abstraction (id, role, groups) means an OIDC adapter would replace only token verification and group mapping.
- **Row-level security in PostgreSQL:** strong defense in depth, but it needs per-request database roles or session variables and makes the reconciler and workers more complex. The query-layer filter combined with tests was chosen. RLS remains a possible hardening step.
- **Returning 403 for other groups' documents:** reveals that the document exists. Rejected.
- **Tokens in httpOnly cookies:** protect against token theft through XSS, but require CSRF protection. A `sessionStorage` bearer token plus a strict CSP was chosen for simplicity. The trade-off is recorded in the threat model.

## Consequences

- Authorization is covered by integration tests: unauthenticated access, the role matrix, cross-group access, uploads into foreign groups, reader restrictions, download auditing, and search filtering. A Playwright test covers cross-group visibility in the UI.
- There is no list of a user's sessions, only of ended ones: nobody can see where they are signed in, or end one other device. That would need a row per sign-in with personal data (device, address). Every request looks up one more row by its key. Tokens issued before 2026-12-11 carry no version and are refused, so users signed in again once.
- A lock can be used to keep a known user out for 15 minutes at a time by failing on purpose. That's the cost of locking the account rather than only the address; the limits are settings.
- The API trusts `X-Forwarded-For` from whoever reaches it directly (`--forwarded-allow-ips '*'`), because the web server's address in the compose network isn't fixed. Besides the web server that is Prometheus and Grafana, and programs on the host itself, since port 8000 is published on 127.0.0.1. They can choose the address their failures are counted under; the limit per account still holds.
- There is no second factor for AURORA passwords. It comes only with a company account ([plan](../security/company-sign-in.md)). This residual risk is documented in the threat model.
- Access groups are a flat list, with no hierarchy and no per-field masking.
