# Signing in with a company account

**Status:** planned and [decided](#decisions) on 2026-12-14. [Step 1](#step-1-the-api), the API, and [step 2](#step-2-the-web-app), the web app, were built the same day. Step 3, Keycloak, is on hold (decided 2026-12-14), so it hasn't been tried with a real provider yet.

## The problem

- AURORA has its own passwords. A company wants its people to use the account they already have, and to lose access everywhere when they leave.
- There is no second factor. A stolen password is enough to read documents such as medical certificates.

[ADR 0008](../adr/0008-authentication-and-document-authorization.md) put both off until a sign-in provider is connected. The usual standard for that is OpenID Connect (OIDC). Microsoft Entra ID, Okta, Google and Keycloak all speak it.

## What changes and what doesn't

The provider answers one question: **who is this?** It checks the password and the second factor, and AURORA never sees either.

Everything after that stays as it is. AURORA issues its own 60-minute session, reloads the user on every request, checks role and access group, and writes the audit log. So signing out, *End sessions* and deactivation keep working unchanged, and API keys for integration clients aren't affected.

## How a sign-in works

1. *Sign in with company account* calls `POST /api/v1/auth/oidc/start`. The API makes three random values: `state`, `nonce` and a PKCE verifier. It stores them in an encrypted, `httpOnly` cookie that lasts 10 minutes, and answers with the provider's address.
2. The browser goes there. The user signs in, with the second factor.
3. The provider sends the browser back to `/signed-in` with a one-time code in the address. The web server doesn't log this page. A code alone would be useless anyway: it works once, and only together with the cookie and the client secret.
4. The page removes the code from the address and sends it with `state` to `POST /api/v1/auth/oidc/finish`.
5. The API compares `state` with the cookie and exchanges the code for an ID token, directly with the provider, using its client secret and the PKCE verifier. It then checks the token's signature, issuer, audience, expiry and `nonce`.
6. It finds the AURORA user and answers as `POST /auth/token` does today.

The cookie ties the answer to the browser that asked. Without it, somebody could make a victim sign in to the attacker's account and upload documents there.

## Finding the user

A provider names each person with a permanent id (`sub`). AURORA stores it with the provider's address in two new columns of `users`.

- **First sign-in:** the email must match an existing AURORA user without a company account, and the provider must say that it verified the address (`email_verified`). AURORA then stores the id.
- **Later:** only the id counts. A changed email doesn't matter, and an address given to a new employee doesn't open the old account.
- **No match:** refused with a text that says to ask an administrator. The attempt is audited.

Not every provider says whether an address is verified. Microsoft advises against using the email address to decide who somebody is in Entra ID and recommends the permanent object id (`oid`) instead ([claims reference](https://learn.microsoft.com/en-us/entra/identity-platform/optional-claims-reference)). For such a provider an administrator enters the id in AURORA, and a setting names the claim it is in. Which settings each provider needs hasn't been checked yet; that was meant for step 3.

## Decisions

All three were decided on 2026-12-14 as recommended.

### 1. Who decides what a person may see?

| | AURORA (chosen) | The provider |
|---|---|---|
| New person | an administrator creates the user, as today | created at the first sign-in |
| Role and access groups | set in AURORA | read from the provider's groups at each sign-in |
| Risk | one more step per person | a wrong group in another system opens medical certificates |

AURORA decides, because the access groups protect sensitive documents and changes to them are audited here. Reading groups can be added later without undoing anything.

### 2. What happens to passwords?

A setting decides, `AURORA_PASSWORD_SIGN_IN`:

- `all` (default): as today. The company button appears in addition when a provider is configured.
- `admins`: only administrators can still use a password, for the day the provider is down.
- `none`: company accounts only.

A user who has linked a company account can't use the AURORA password any more. Otherwise the password would be a way around the second factor. With `admins`, an unlinked administrator account is that emergency entrance; it needs a long password, and its use is audited.

### 3. Which provider for demos and tests?

**Keycloak**: open source, runs locally, and can enforce a second factor. It will be an optional Compose profile (`--profile sso`) with invented users, so the normal setup stays as small as it is. It means a new image to download, and one more service while it is in use.

Most tests don't need it. They use a small stand-in inside the test suite that signs its own tokens, because the wrong tokens AURORA must refuse can't be ordered from a real provider.

## What can go wrong

| Risk | Answer |
|---|---|
| A forged, expired or foreign token | signature, issuer, audience and expiry checked; only asymmetric algorithms accepted, never `none` or `HS256` |
| A stolen or replayed code | works once, and only with the PKCE verifier from the cookie and the client secret |
| A sign-in pushed onto another browser | `state` and the cookie |
| Taking over an account through an email address | verified addresses only, and only for the first sign-in |
| The provider is down | nobody can sign in with it; running sessions go on, and decision 2 keeps an emergency entrance |
| Somebody leaves the company | the provider refuses the next sign-in; a running session ends after 60 minutes at most, or at once with *End sessions* |
| Somebody skips the second factor | the provider enforces it; AURORA can also insist on it with the token's `acr` value (a setting) |
| The client secret leaks | stored like the other secrets in `.env`, given only to the API, and refused if it is a placeholder |

## Steps

1. **The API** ([built](#step-1-the-api)). Migration 0008, both endpoints, all checks, the audit entries, the password setting, and the tests with the stand-in provider. Needs the package `cryptography`, which is already in the [experiments lock](../../constraints-experiments.txt), to check the signatures.
2. **The web app** ([built](#step-2-the-web-app)). The button, the `/signed-in` page, error texts, *Company account* in the user administration, and screen tests.
3. **Keycloak** (on hold since 2026-12-14). The Compose profile with a prepared setup, an end-to-end test with a second factor, and instructions for connecting a real provider.

Steps 1 and 2 change nothing for anyone until a provider is configured.

## Step 1: the API

Built on 2026-12-14. The exchange with the provider is in `app/identity/oidc.py`; who gets in is decided in `app/identity/service.py`.

| Address | Purpose |
|---|---|
| `GET /auth/options` | who may use a password, and whether company accounts are on, for the sign-in page |
| `POST /auth/oidc/start`, `POST /auth/oidc/finish` | the two halves of a sign-in |
| `POST /admin/users/{id}/company-account` | an administrator connects a user by id, or disconnects them |

| Setting | Meaning |
|---|---|
| `AURORA_OIDC_ISSUER` | the provider's address, exactly as the provider writes it. Empty: off |
| `AURORA_OIDC_CLIENT_ID`, `AURORA_OIDC_CLIENT_SECRET` | what the provider gave AURORA when it was registered there |
| `AURORA_OIDC_REDIRECT_URL` | AURORA's own address for the way back, `https://<host>/signed-in` |
| `AURORA_OIDC_SUBJECT_CLAIM` | the claim with the permanent id (`sub`) |
| `AURORA_OIDC_REQUIRED_ACR` | refuse sign-ins with another `acr` (off) |
| `AURORA_PASSWORD_SIGN_IN` | `all`, `admins` or `none` |

The API refuses to start when one of them is missing or can't work: an address without HTTPS (except on the same machine), a placeholder as the secret, or passwords turned off without a provider.

What the plan left open:

- **Connecting or disconnecting a company account ends the user's sessions,** so one begun with a password doesn't outlive the change.
- **A connected user who types the right password** gets the same answer as for a wrong one. The audit log gives the reason.
- **An address that belongs to a connected user never connects a second person.** It is refused like an unknown one.
- **When the company moves to another provider,** users are matched by their verified address once more. The old ids mean nothing there.
- **When company sign-in is turned off again,** connected users can use their password, if they have one.
- **A new user needs no password** once a provider is configured.
- **A slow provider doesn't stop the API.** The API talks to it before it takes a database connection, waits 5 seconds at most for each answer, and lets 10 sign-ins wait at once. Further ones get a 503.
- **The client secret never follows a redirect** to another address.
- **The audit log** records every sign-in, every refused person and every connected or disconnected account. A refused code or token is only in the API's log, with the reason, because nobody is known at that point.

### The emergency entrance

An administrator who signs in with the company account is connected too, and can't use the password from then on. So with `admins`, keep one administrator account that nobody uses with the company sign-in. Otherwise nobody gets in while the provider is down, and the way back is to empty `AURORA_OIDC_ISSUER` and set `AURORA_PASSWORD_SIGN_IN=all` on the server.

### Tests

`tests/integration/test_company_sign_in.py` uses a small provider that signs its own tokens, so it can also hand out wrong ones. 22 deliberate mistakes in the checks were tried one at a time. The tests caught 21. The missed one removed the `state` comparison: the PKCE verifier and the `nonce` still refused every case. A test for `state` alone catches it now.

## Step 2: the web app

Built on 2026-12-14.

- **The sign-in page** asks the API which ways to sign in exist.

  | Setting | What people see |
  |---|---|
  | no provider | the form, as before |
  | `all` | the company button, then the form with a note that the password works only until the company account is first used |
  | `admins` | the company button, and a small button that opens the form for administrators |
  | `none` | the company button only |

  If the API doesn't answer, the form is shown, and using it shows what is wrong.
- **The way back,** `/signed-in`, takes the code out of the address and the browser's history before it sends the code. Then it opens the page that was asked for at the beginning. The tab remembers that page while the person is at the provider.
- **When it fails,** the page shows AURORA's reason and a way back to the sign-in page. A text from the provider is never shown: anybody could put one into a link.
- **User administration:** connected users are marked. *Company account* connects a user by id, changes the id, or disconnects them. A new user's password is optional once a provider is configured.
- **The web server** logs no codes: since the search work it has logged addresses only up to the "?". It now also sends `Referrer-Policy: no-referrer` with the pages themselves. It was meant to before, but nginx drops such a header where a block sets others of its own.

**A bug found on the way:** when a session ended while the sign-in page was still asking for the ways to sign in, that page would have stayed on the loading circle. An older test caught it before it was committed.

**Tests.** 15 new screen tests with a simulated API, and one for the bug. Of 14 deliberate mistakes in the web app, 12 were caught at first and all 14 after two tests were improved. The whole way was also tried once with a script in a real browser, with the real API, a throwaway database and the stand-in provider on another site: two sign-ins worked, the cookie came along and was removed afterwards, and a code opened in another browser was refused. Step 3 would make this a permanent end-to-end test.

## Left out

- **Signing out of the provider too.** Signing out of AURORA leaves the company account signed in, so the next sign-in may need no password. On shared computers that matters; it could follow as a step 4.
- **The provider ending AURORA's sessions at once** (back-channel logout). It needs an address of AURORA that the provider can reach. Until then the 60 minutes apply.
- **Several providers at the same time,** and SAML, the older standard.

## Alternatives

- **A second factor inside AURORA** (codes from an app). Smaller, but people would still have one more password, and AURORA would have to handle lost phones and recovery codes.
- **A sign-in proxy in front of AURORA** (oauth2-proxy). Little code, but AURORA would have to trust a header for who somebody is, and it wouldn't cover the API by itself.
- **Letting the web app talk to the provider itself.** No cookie needed, but the provider's tokens would be in the browser, and the web server's security policy would have to allow another address.
