# Plan: signing out only this device

**Status: done (2026-12-14).**

## Goal

Signing out ends the session on the device in front of the user and leaves the others alone. Signing out everywhere stays possible, for example after losing a phone.

## The problem

Signing out ended all of a user's sessions ([ADR 0008](../adr/0008-authentication-and-document-authorization.md)). Every user has a version number, each access token carries it, and signing out raised it. Someone who approved a document on their phone and signed out there was also signed out on their computer, in the middle of a review.

## Solution

**The server remembers which sessions have ended.** Every access token already has a random id. Signing out stores that id in a new table, `ended_sessions`, and each request checks it there. A token expires after 60 minutes anyway, so its row is deleted at the next sign-out after that and the table stays small.

| Action | Ends |
|---|---|
| **Sign out** (the button at the top) | This browser's sessions |
| **Sign out on all devices** (new, at the bottom of the menu) | All of the user's sessions, as signing out did before |
| An admin's *End sessions*, or deactivating the account | All of the user's sessions, unchanged |

**All tabs of a browser belong together.** Each tab signs in on its own and has its own token, so ending one token would leave the other tabs signed in, for example on a shared computer. The app therefore leaves a note in the browser when a user signs out. Every other tab of the same user sees the note, also when it wakes up later, and ends its own session. A tab remembers the note it found when it signed in, and only a different one counts, so a changed clock can't confuse it.

## Risks

| Risk | Handling |
|---|---|
| A sign-out doesn't reach the server | The tab forgets its token even when the request fails, as before. Since 2026-12-15 it clears the screen first and tells the server afterwards. *Sign out on all devices* shows the error and stays signed in, because the other devices would otherwise go on unnoticed. If this tab's own session had already ended, the sign-in page says that the other devices weren't signed out |
| A tab that stays asleep keeps its session | At most until its token expires (60 minutes). It checks the note as soon as it wakes up, and when it is loaded again before it shows anything |
| A stolen token | Signing out ends it too if it was copied from this session. For any other, *Sign out on all devices* |
| One more query per request | It looks up one row by its key, next to the query for the user that every request already makes |
| A restored backup forgets sessions that ended after it was made | Already true before. The tokens expire within 60 minutes |

## Steps

1. **Server.** The table (migration 0007), the check, `POST /auth/logout` for this session, `POST /auth/logout-everywhere` for all. Tests: the other session goes on, the ended one is refused at once, expired rows are deleted, an API key can't sign out, the audit log tells the two apart.
2. **App.** The new menu entry and the note between tabs. Tests: a second tab of the same user signs out too, another user's tab doesn't, a tab that was asleep checks first.

## Done when

- Signing out on one device leaves the other signed in, shown by an end-to-end test.
- [ADR 0008](../adr/0008-authentication-and-document-authorization.md), the [threat model](threat-model.md), the [API overview](../api/README.md) and the [to-do list](../todo.md) match.

## Alternatives

- **A table of all sessions,** written at each sign-in. It could show users where they are signed in, but needs a write per sign-in and more personal data (devices, addresses). An OIDC provider would bring this.
- **One session for all tabs,** with the token in `localStorage`. The token would then outlive the closed tab, which ADR 0008 decided against.
