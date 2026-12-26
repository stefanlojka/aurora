# To do

Open items only. What was done is in the git history.

## Needs real documents or a decision

- [ ] Real, labelled documents from an intended user. Without them nothing shows how AURORA does in an office, and the rules stay fitted to what they have seen.
- [ ] Before `rules-1.29.0` goes into use: supplier names printed over two lines are cut without a flag, and two such invoices skipped review; "Invoice total" on two lines gives the VAT as the total ([result](ai-ml.md#real-invoices-of-small-british-suppliers)). Test the fix on new invoices.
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
