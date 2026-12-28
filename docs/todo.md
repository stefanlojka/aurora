# To do

Open items only. What was done is in the git history.

## Needs real documents or a decision

- [ ] Real, labelled documents from an intended user. The papers of small councils are the nearest so far: nothing wrong got through, but 58 of 61 went to a person ([result](ai-ml.md#an-offices-own-papers)). Next: find an office for the [trial](trial-plan.md).
- [ ] The corrections to names and totals in `rules-1.31.0` (in use since 2026-12-26) haven't been proven on new suppliers, so people keep checking totals at first ([results](ai-ml.md#second-test-for-the-corrected-rules)).
- [ ] Statements and credit notes: the test of the page's evidence had one statement and no credit note ([result](ai-ml.md#when-the-page-itself-shows-that-it-is-an-invoice)).
- [ ] Scanned invoices: on 194 new scans `rules-1.41.0` read 76.9% of the values right, 73% of the invoice numbers and 59% of the supplier names ([result](ai-ml.md#test-of-the-rules-on-scans-from-five-other-councils)). `rules-1.43.0` reads more names ([why they were missed](ai-ml.md#why-names-were-still-missed)) and still has to hold on new scans. People check nearly every scan. How AURORA does on an office's own scanner is open ([prepared](ai-ml.md#test-on-printed-and-scanned-invoices)).
- [ ] The customer taken for the supplier: a setting with the own organisation's name would prevent it. Not decided.
- [ ] Names and totals wrong without a flag: in each of the last two tests on new invoices one skipped review with a wrong supplier name ([latest](ai-ml.md#an-offices-own-papers)). `rules-1.36.0` corrects the latest and still has to hold on new ones. On invoices that are reviewed anyway, 12 values in 99 invoices are wrong without a flag, 8 of them totals.
- [ ] The rule by which an invoice confirms its supplier stays switched off: 9 and then 2 names settled, all right, but 10 were needed.
- [ ] Known suppliers: the memory, corrected on 2026-12-27, answers 37 of 50 questions about a right name on invoices used before. A test on new ones didn't contain the corrected case, so it still has to hold at an office with regular suppliers ([result](ai-ml.md#test-of-the-memory-corrected)).
- [ ] Values that are wrong without a flag: on DocILE 4.6%, two thirds of them totals.
- [ ] Unnecessary reviews: 60 of 600 synthetic validation documents.
- [ ] Letters `Å`, `Ä`, `Ö` lost in names on scans, and handwriting. Both need a better OCR engine.
- [ ] Language model suggestions: nobody has tested whether reviewers notice wrong ones ([connecting one](ai-ml.md#connecting-a-language-model)).
- [ ] Try company sign-in with a real provider before relying on it.

## Operations

- [ ] MinIO image update (Dependabot's pull request): wait until 2026-12-28, 7 days after the image was built, then merge if CI passes.
- [ ] Set up the host watch's cron job and a mail server. Nothing outside the host notices when the host stops.
- [ ] Backups are on the same disk as AURORA.

## Code

- [ ] Accepted vulnerability (2026-12-22): Pillow 13.0.0, [GHSA-rr9w-vmjp-9cg9](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9). AURORA doesn't use the affected part, and there is no fix yet. When there is: update, and remove the exception from `audit.yml`.
- [ ] No ESLint until typescript-eslint supports TypeScript 7.

## Not built

Semantic search, question answering, Kubernetes, multi-tenancy, a demo video.
