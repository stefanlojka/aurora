# Plan: tell connected systems about withdrawn results

**Status: accepted and built (2026-12-13).** How clients use it is in the [API overview](README.md#polling-for-changes). This page keeps the reasons; "today" in it means before the change.

## Goal

A connected system that polls AURORA learns when a result it already fetched no longer counts, and why, without asking for every document again.

## The problem

An approved result stops being available in three ways:

| What happens | Does it mean the values were wrong? |
|---|---|
| A reviewer rejects the document after it was processed again | Yes |
| An admin deletes the document | Not necessarily |
| The retention period ends and AURORA deletes the document | No |

In all three the result disappears from the list without a word. A payment system that fetched an invoice yesterday goes on using it, unless it asks for that one document again and gets a 404.

**A second gap, found while preparing this:** clients poll with `since=<approval time>`. That time is set just before an approval is saved. If two approvals overlap, a poll between the two saves returns the later one and moves the client past the earlier one, which it then never gets. A throwaway test on 2026-12-13 showed it: two approved results, one delivered, and nothing on the next poll. Approvals take milliseconds to save, so this is rare, but nobody would notice it.

## Recommendation

A new list of changes that clients poll, next to the existing endpoints:

`GET /api/v1/integration/v1/changes?after=<number>&limit=100` (`limit` up to 500)

```json
{
  "items": [
    {"change": 41, "type": "approved", "document_id": "…", "changed_at": "…", "reason": null, "result": {"…": "as in /results"}},
    {"change": 42, "type": "withdrawn", "document_id": "…", "changed_at": "…", "reason": "rejected", "result": null}
  ],
  "next_after": 42,
  "has_more": false
}
```

**The client's rule is simple.** Go through the changes in order. For `approved`, store the result in place of any earlier copy. For `withdrawn`, stop using the copy; ignore it if there is none. Then remember `next_after`, and ask again at once while `has_more` is true.

| Question | Choice | Why |
|---|---|---|
| Pull or push | Clients keep polling | They do already. Nothing can get lost, and AURORA needs no access to their networks |
| Approvals and withdrawals | One list, one position | With two lists, a client could apply an old withdrawal to a newer approval |
| Position | A number that only grows, not a time | Changes are numbered one after the other, in the order they are saved, so no poll can skip one |
| What is kept | One entry per document: its latest state | A client that was away for a week gets the current state, not every step in between |
| Reasons | `rejected`, `deleted`, `retention` | The client decides what each means for its copy. The reviewer's own words aren't passed on: they may contain personal data |
| Access | The client's access groups, as today | Deleted documents need a check of their own, because the usual one hides them |
| Existing endpoints | Unchanged | Current clients keep working. Adding withdrawals to `/results` could make them take one for a result |

`withdrawn` entries hold no file name and no values, only the document's id, the time and the reason.

## Alternatives

- **AURORA calls the client (webhooks).** Faster than polling. It needs an address and a secret per client, signed messages, repeats when the client is down, and protection against addresses inside AURORA's own network. Clients would still need the list to catch up after an outage. It can be added later as a mere "there is something new" signal.
- **A separate list of withdrawals only.** Slightly smaller, but two positions to keep, the ordering problem above, and the second gap stays open.
- **Leave it and document it, as today.** Every client must ask for a document again before using its copy. Nothing makes sure that it does.

## What changes

- **Database:** a table `result_changes` with one row per document: the change number, the type, the reason and the time. The migration adds the results published today as `approved`. Withdrawals from before then aren't listed.
- **Recording:** in the same transaction as the approval, rejection or deletion, so neither can happen without the other. A short database lock, taken after all slow work, keeps the numbers in the order of saving. Approval times are then set under the same lock, which closes the gap in `/results` too.
- **Database accounts:** the API, the inference worker (automatic approval) and the maintenance worker (retention) may write to this table and nothing else new.
- **Audit:** each read is recorded as `results.export`, with the position before and after it and the number of withdrawals. The number of each withdrawal is in its `results.withdraw` event, so it can be shown which client was given it, and when.
- **Reject dialog:** it says today that systems keep their copy. It would say that they are told at their next poll.

## Risks

| Risk | Handling |
|---|---|
| A client keeps using `/results` and never hears of withdrawals | The API overview recommends `/changes`. AURORA can't force it |
| A client reads the withdrawal and ignores it | Outside AURORA. The audit trail shows that it was told |
| After a restore from a backup, the numbers start again at an older point | A position higher than the newest number in the client's access groups gets a clear error (409 `unknown_position`) that asks the client to start over. The [runbook](../operations/runbook.md#backup-and-restore) says to let all clients start over after a restore, because AURORA can't notice a number that has been used again since then |
| Backups from before the new table couldn't be restored any more: the restore script left tables alone that aren't in the backup, and this one refers to `documents` (found 2026-12-13 in step 3) | The script now replaces the whole database. A failure test restores such a backup |
| A client is given another access group later | It starts over from 0 to get that group's older results |
| The lock slows approvals down | It is held only while saving. Measured on a laptop (2026-12-13, 40 approvals each, two rounds): one at a time 20 and 21 ms with recording, 22 and 19 ms without; eight at once 106 and 112 ms with, 93 and 69 ms without |
| During the update that brings the new table, the old API still runs for a few seconds. A result approved in that moment is published but not in the list | Update when nobody is approving. Processing the document again and approving it adds it |

## Steps

1. **Record the changes (done):** table, migration, account rights, and recording in all three places. Tests: every way a result can appear or disappear, overlapping approvals, and a failed save that leaves no entry.
2. **The endpoint (done):** the list, access groups, position errors and audit. Tests include a small client that polls while documents are approved, rejected, deleted and approved again, and must end up with exactly the published results.
3. **Documentation and screen (done):** API overview, [ADR 0007](../adr/0007-human-review-and-confidence-routing.md), runbook and reject dialog.

## Not included

- Webhooks, and showing reviewers which systems have been told.
- Announcing that an approved document is being reviewed again. Its result stays valid until the new decision, as [ADR 0007](../adr/0007-human-review-and-confidence-routing.md) says.

## Decided

**All three cases are announced, each with its reason** (2026-12-13), not only rejections. Otherwise a client can't tell a deleted document from a valid one, and it may have to delete its own copy as well.
