# To do

Open items only. What was done is in the git history.

## Needs real documents or a decision

- [ ] Real, labelled documents from an intended user. Without them nothing shows how AURORA does in an office, and the rules stay fitted to what they have seen.
- [ ] The corrections to names and totals in `rules-1.31.0` (in use since 2026-12-26) haven't been proven on new suppliers, so people keep checking totals at first ([results](ai-ml.md#second-test-for-the-corrected-rules)).
- [ ] Statements and credit notes: the test of the page's evidence had one statement and no credit note ([result](ai-ml.md#when-the-page-itself-shows-that-it-is-an-invoice)).
- [ ] Scanned invoices: 54.8% of the values right on 23 of them, and three totals wrong without a flag.
- [ ] **Wrong supplier names that nobody is asked about**, also with the rules in use: 4 of the 9 new invoices that skipped review ([result](ai-ml.md#when-the-invoice-itself-shows-who-the-supplier-is)). A label must not take a heading, an address line or the customer as the supplier.
- [ ] The total before VAT taken as the total, without a flag, when the scan's "TOTAL£:" is read as "TOTALE:".
- [ ] Correct the rule by which an invoice confirms its supplier (`rules-1.33.0`, missed its test), and test it on other new invoices before it goes into use.
- [ ] Compare the sort code and account number with the supplier's earlier invoices. Only the IBAN is compared, and most British invoices have none.
- [ ] Values that are wrong without a flag: on DocILE 4.6%, two thirds of them totals.
- [ ] Unnecessary reviews: 41 of 600 synthetic validation documents.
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
