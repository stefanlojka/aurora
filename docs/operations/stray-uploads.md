# Plan: uploaded files without a document

**Status: done (2026-12-14).** "Today" below means before the change.

## Goal

A failed upload leaves no file behind for more than about a day, and the cleanup can never delete the file of a real document.

## The problem

An upload first stores the file and then saves the document's record in the database. If the second part fails, the file stays, and nothing in AURORA knows about it:

- **Nobody can see or delete it.** It has no document, so it appears in no list, no audit trail and no search.
- **The retention period and deletion requests don't reach it.** AURORA promises that deleting a document removes its files. If someone uploads a medical certificate, gets an error and tries again, a second copy stays for good, also after the document is deleted.
- **It goes into every backup.**

A throwaway test (2026-12-13) lost the connection at four points of an upload and then uploaded the same file again:

| Connection lost | First answer | Second answer | Stray files |
|---|---|---|---|
| while the record is written | 503 | accepted | **1** |
| while the record is saved for good (commit) | 503 | accepted | **1** |
| after that, before the database's answer arrives | 503 | "already uploaded" | 0: **the document exists** |
| after the file is stored, before the storage's answer arrives | 503 | accepted | **1** |

A crash of the API between the two parts does the same as the first row. In practice it's rare: this project's deployment has no stray original today (60 files for 60 documents).

**The third row rules out the obvious fix,** deleting the file whenever an upload fails. The API can't tell the second row from the third, and in the third it would delete the original of a document that exists.

## Recommendation

**The upload announces its file before storing it.**

1. Save a row in a new table `pending_uploads`: the new document's id and the time. If the database is down, the upload already fails here, before any file is stored.
2. Store the file.
3. Save the document as today, and delete the row **in the same transaction**. So a stored file always has either its document or its row, and never both.

A daily job on the maintenance worker then takes every row older than one hour, deletes that document id's files and the row, and writes an audit event `upload.abandoned`.

| Question | Choice | Why |
|---|---|---|
| How old | 1 hour | The storage client gives up after three tries with timeouts of 5 s (connecting) and 30 s (waiting), so practically no upload still runs then. The case is handled anyway (see Risks) |
| When | Daily at 03:45 UTC, after the two other cleanups | A stray file stays for about 25 hours at most |
| Can it be turned off | No | Unlike retention, it never touches a document |
| What the row holds | The id and the time, no file name and no user | Nothing personal is kept about a failed upload |
| Files that neither table knows | Counted in the log, never deleted | As for the files of replaced runs ([ADR 0014](../adr/0014-scheduled-retention-and-maintenance-worker.md)): after losing the database they may be all there is |

**Cost:** one more small save per upload. On the test database it took 1.3 ms (median of 300; 95% under 2.1 ms), and deleting the row 0.8 ms. In return, the upload no longer keeps a database transaction open while it stores the file.

## Risks

| Risk | Handling |
|---|---|
| The job deletes the file of a document that exists | The row and the document can't both exist. The job also checks for the document before it deletes, and leaves the file if there is one |
| The job and a very slow upload meet, for example after the computer was asleep | Both need the row, and only one gets it. If the job was first, the upload finds no row, saves no document, deletes the file it stored and reports an error |
| The job stops halfway | Files go first, then the row. The next run finishes |
| A backup is made during an upload | The backup can hold the row and the file, but not the document. After a restore the job removes that one file; the document was never in the backup |
| A restore of an older database without its files | Files that this database never announced are only counted |

## Steps

Each step is its own commit.

1. **The announcement (done 2026-12-13):** the table (migration 0005), the upload, and the database rights. The API may read, add and delete rows, the maintenance worker may read and delete them, the other workers get nothing. With tests for the four rows above and for an upload while the database is down.
   - **Two uploads of the same file at once:** the slower one already deleted its file. If the storage fails at that moment, the announcement now stays, so step 2 finds the file.
2. **The job (done 2026-12-14):** the cleanup, its schedule, the audit event, the count of unknown files and a command with `--dry-run`, like the other two cleanups. With tests for an old row, a new one, a row whose document exists, a job that stops halfway, a job that meets an upload, and an unknown file that stays. Then update ADR 0014, the runbook, the threat model and the list of database rights.
   - **The audit event is about an `upload`, not a `document`.** The audit page links every document event to its document, and here there never was one.
   - **The job records an event even if no file was stored,** with `objects_removed: 0`. An upload refused because the storage is down leaves such an announcement.

## Done when

- Each of the four cases above ends with no stray file after the job has run, and the document of the third case keeps its original.
- The job deletes nothing that the database didn't announce.
- Neither the job nor the API needs new rights in the file storage.

## Alternatives

- **Delete the file when the upload fails.** The smallest change, but unsafe, as the third row shows. It also misses a crash.
- **Compare all files with the database and delete the unknown ones.** It needs no table, but after a lost or wrongly restored database it would delete everything. ADR 0014 already ruled that out.
- **The same, but only report them.** Safe, but someone has to look at each file and decide, with no record of where it came from.
- **Save the document first, as "uploading", and store the file afterwards.** It needs no table either, but adds a state that every list, count, search and permission check has to know about.

## Not included

- **Stray files from before the change.** The job only counts them. This project's deployment has none.
- **Page images and OCR files.** The cleanup of replaced runs already covers those of known documents.
