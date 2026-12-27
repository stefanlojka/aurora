# Trial with a real office

**Draft, 2026-12-27. Not agreed with any office yet.** The numbers are proposals. They are fixed before the first document is read and not changed afterwards.

**Question:** does AURORA save an office work on its everyday incoming documents, without letting mistakes through? No test so far shows this. On the papers of small councils nothing wrong got through, but 58 of 61 went to a person ([result](ai-ml.md#an-offices-own-papers)).

## Who and what

- **One office** that receives invoices in English, mostly from regular suppliers. AURORA's rules were written for British ones.
- **People:** one or two who normally enter the documents, one who writes down the right answers, and one contact who may stop the trial.
- **Documents:** the next 200 that arrive, or four weeks' worth if that is fewer, at least 100 of them invoices. None is left out for being hard; whatever is left out is counted, with the reason. **Not used:** medical certificates, applications, payslips and other papers about private people.
- **Nothing depends on AURORA.** The office pays and files from its usual process. Automatic approval stays off, and AURORA isn't connected to the accounts.

## How it runs

1. **Practice:** 10 documents that don't count.
2. **Drawn by lot:** half the documents are entered as usual, half with AURORA. Each person does both kinds and notes the minutes for each document.
3. **Right answers:** the third person writes down type, number, date, supplier and total from the original, without seeing AURORA's reading or what the others entered.
4. **Afterwards** the first half also goes through AURORA, only to count what it reads right.

The version stays the same for the whole trial. Faults are noted and corrected later, unless they put data at risk.

## Marks

| | Proposed mark |
|---|---|
| Wrong type or value on a document AURORA has no doubt about | none |
| Wrong values left after a person's review | no larger share than in the half entered as usual |
| Time per document (median) | at least 30% less than as usual |
| Documents lost or stuck | none |

Reported besides: the share AURORA had doubts about and why, types recognised, wrong values without a warning, and PDFs and scans separately. The result is written down whether the marks are met or not.

**What 200 documents can't show:** if none is wrong, up to about 1.5% could still be (95% confidence). One office says little about others.

## Private data

- AURORA runs on a computer of the office, with an encrypted disk, reachable only in its own network. **Documents don't leave the office,** and no language model is connected.
- Everybody has their own account. The profile is `production`, which has no demo users.
- Only counts leave the office. Its name and any result are published only if it agrees in writing.
- At the end the office deletes documents, database, backups and the list of right answers, and confirms it.
- **To settle before the start:** the office is responsible for the data and checks with whoever advises it on data protection. If anybody from outside can see documents, for support for example, a written agreement is needed first.

**Stop at once** if a document is seen by somebody who may not see it, leaves the office or is lost. The contact can stop at any time without a reason.

## Before it can start

- [ ] An office agrees to this plan, the marks included.
- [x] Scanned invoices are [tested](ai-ml.md#test-of-the-rules-on-scans-from-five-other-councils), so the office knows what to expect of them: 76.9% of the values right, nearly all go to a person.
- [ ] A command that compares AURORA's readings with the list of right answers and prints only counts. `review-outcomes` shows what reviewers changed, but not what they overlooked.
- [ ] Installed on the office's computer: its own certificate, backups on another drive, the [host watch](operations.md#the-host-watch), and one backup restored as a test.
