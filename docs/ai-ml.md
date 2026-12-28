# AI and ML

Use the simplest reliable method for each task, and quote measured numbers only.

**Measured on synthetic data unless a source is named. Synthetic results don't predict accuracy on real documents.** Results whose file isn't in `evaluation/` any more are in the git history (commit `9d8b03b`).

## What runs

- **Classifier:** TF-IDF with logistic regression, calibrated on validation data. Production is `document-classifier` 1.1.20, trained on synthetic data only.
- **Extraction:** rules (`ml/extraction`, now `rules-1.43.0`) with typed parsers. Each value has a confidence and its place on the page. Rules can doubt their own match, and then a person is asked. 1.1.20 was measured with `rules-1.22.0`; *Models* in the app shows both.
- **Thresholds** come from validation data: type 0.971, field 0.475.
- **Text:** a PDF's own text, or Tesseract with English and Swedish.

## Results

| Question | Result |
|---|---|
| Type, 800 synthetic test documents | All right. All 225 in unseen layouts are flagged, none of the 575 in known ones |
| Fields, synthetic | Micro-F1 0.9651 on test, 0.9578 on unseen layouts; some fields are never found there |
| Reviews, 600 synthetic validation documents | 142 flagged (23.7%), 41 of them with nothing wrong; 4 have an error and no flag |
| Wrong types accepted on 3,002 documents from other sources | 0, but it accepts none of them at all |
| DocILE: 500 real invoice-like documents, 204 layouts | 77.2% recognised. Values: 27.2% right, 61.4% missing, 4.6% wrong without a flag. All go to review |
| VRDU: real US TV-station contracts | 145 of 160 values right, 2 wrong without a flag. The rules were written after a first look at this source |
| US forms in unseen layouts (900) | 67 of 2,100 values found |
| Receipts, 96 real ones (type set by a person) | 63 totals right, none wrong without a flag |
| OCR on 450 real US forms | 71.9% of the labelled values read; most misses are handwriting |

## Data

Synthetic documents come from code and a seed (`ml/datasets/synthetic.py`). Third-party data is downloaded into the git-ignored `data/external/`, pinned by SHA-256, and credited with licence and citation in `ml/datasets/sources.py`:

- **CC BY 4.0:** CUAD (contracts), FATURA (invoices), VRDU (TV-station forms), SROIE (receipts).
- **No copyright:** US federal blank forms, filled with made-up values; Swedish authorities' letters.
- **Non-commercial only:** DocILE. A model trained on it isn't published.

- **No licence to pass on:** invoices that English parish councils publish. Nothing read from them is committed, only counts.

A test split is used once per question, and rules are written on training data only.

## Real invoices of small British suppliers

**Plan, written on 2026-12-26 before anybody looked at the test invoices.** What does AURORA read on the invoices an average small business gets? English parish councils publish the invoices they pay.

- **Documents:** 220 PDFs from five councils, chosen by nothing but being invoices. At most three per supplier: 56 invoices of 38 suppliers for writing rules, 65 of 37 other suppliers for the test. Files with a quote, several invoices or no invoice are left out.
- **Right answers:** read from the page by Claude, for the test before AURORA runs on it. A field that isn't printed isn't scored. If the total and the amount still to pay differ, the total isn't scored.
- **Compared:** `rules-1.28.0` and `rules-1.29.0`, model 1.1.20, on the same readings. Once.
- **Marks for the new rules, all needed:** at least 75% of the printed values right; at most 3% wrong without a flag; more values right than with the old rules.
- **If a mark is missed:** the result is published all the same, and these invoices can't be used for another test.

**Result, 2026-12-26: all three marks met** ([new rules](evaluation/external-council-rules-1.29.0.json), [old rules](evaluation/external-council-rules-1.28.0.json)). 63 invoices of 36 suppliers with 343 printed values, 7 of them scans. Two files were left out before the run: an account statement, and an invoice whose supplier is also in the development half.

| | Mark | `rules-1.28.0` | `rules-1.29.0` |
|---|---|---|---|
| Printed values right | at least 75% | 201 (58.6%) | **310 (90.4%)** |
| Wrong without a flag | at most 3% | 14 (4.1%) | **5 (1.5%)** |
| Wrong with a flag / missing | | 18 / 110 | 8 / 20 |
| Invoices with every value right | | 3 of 63 | 36 of 63 |
| Invoices sent to review | | 63 of 63 | 60 of 63 |

New rules by field: invoice number 51 of 56, invoice date 56 of 62, due date 34 of 37, supplier 46 of 62, total 58 of 60, currency 60 of 61, IBAN 5 of 5. On the development half they get 271 of 282 (96.1%), the old ones 140; those invoices shaped the rules.

- **New risk: 2 of the 3 invoices that skipped review had a wrong supplier name.** A name printed over two lines lost its first line, without a flag. With the old rules every invoice went to review.
- **Two totals were wrong without a flag,** both from one supplier: "Invoice total" stands on two lines, and the VAT above it was taken. The old rules make the same mistake.
- **No work saved yet:** 60 of 63 still go to review, 51 of them because the model isn't sure of the type.
- **Limits:** British invoices in pounds, few scans, up to three invoices per supplier, answers read by Claude and not checked by a second person. File names and the first lines of most test files had been seen while sorting them by supplier.
- **These invoices are used up.** The mistakes were looked at after the run, so a fix needs new invoices to prove itself.

**`rules-1.30.0` corrects both mistakes; it was tested on new invoices in the second test below.** It joins a supplier name printed over two lines, or asks a person when it can't tell, and it no longer takes an amount labelled "VAT total" or "net total" as the total. On the used-up test invoices it gets 318 of 343 values (92.7%) with 5 wrong, all flagged, and none skips review with a mistake. That isn't an independent result: the rules were written with these mistakes in view. On the development half the count stays at 271 of 282.

### Second test, for the corrected rules

**Plan, written on 2026-12-26 before anybody opened the new invoices.** Do the corrections in `rules-1.30.0` hold on suppliers they weren't written on?

- **Documents:** 37 PDFs from seven other councils, chosen by file name only. At most three per supplier. Left out: suppliers of the first 220 files' two halves, and files with a quote, several invoices or no invoice.
- **Right answers:** as in the first test, written before AURORA runs on them. The rules stay as committed in `e69f81d`.
- **Compared:** `rules-1.30.0` with `rules-1.28.0`, the rules in use, on the same readings with model 1.1.20. Once. `rules-1.29.0` runs too, for information.
- **Marks for `rules-1.30.0`, all needed:** at least 75% of the printed values right; at most 3% wrong without a flag; more values right than with `rules-1.28.0`; no invoice skips review with a wrong or missing value; no cut-off supplier name and no VAT as the total without a flag.
- **If a mark is missed:** the result is published all the same, and `rules-1.30.0` doesn't go into use.

**Result, 2026-12-26: all five marks met, but the corrections themselves weren't put to the test** ([new rules](evaluation/external-council-second-rules-1.30.0.json), [rules in use](evaluation/external-council-second-rules-1.28.0.json)). 28 invoices of 20 suppliers with 143 printed values, 2 of them scans. Left out before the run: four invoices of suppliers used before, a purchase order, a quotation, a donation request, e-mails, and a fourth invoice of one supplier.

| | Mark | `rules-1.28.0` | `rules-1.30.0` |
|---|---|---|---|
| Printed values right | at least 75% | 90 (62.9%) | **120 (83.9%)** |
| Wrong without a flag | at most 3% | 4 (2.8%) | **3 (2.1%)** |
| Wrong with a flag / missing | | 4 / 45 | 3 / 17 |
| Skipped review with a wrong or missing value | none | 0 | **0** |
| Cut-off name or VAT as the total, without a flag | none | not looked at | **0** |
| Invoices with every value right | | 4 of 28 | 12 of 28 |
| Invoices sent to review | | 28 of 28 | 25 of 28 |

- **`rules-1.29.0` gets the same counts as `rules-1.30.0`.** No invoice here needed the corrections, so the test shows that they do no harm, not that they work on new suppliers.
- **The total is the weak field: 17 of 28 right.** Eight are missing, five of them on invoices that call it "Gross". Three, all from one supplier, are wrong without a flag: the amount before VAT, labelled "Invoice Value", was taken. The type was unsure, so a person was asked anyway.
- **The three that skipped review were right,** but all come from one supplier.
- **Limits:** as in the first test, and smaller. These invoices are used up too.

**`rules-1.31.0` corrects the totals; no test on new invoices had marks for that.** On the new invoices of the test further down, 23 of 35 totals are right and 3 wrong without a flag, all on scans. "Gross" is the total if net and VAT add up to it. An amount such as "Invoice Value" gives way to the total that has the VAT in it, and if none is printed, a person checks it. On all 145 invoices used so far, which isn't an independent result:

| | `rules-1.30.0` | `rules-1.31.0` |
|---|---|---|
| Development half: values right, of 282 | 271 | 271 |
| First test: values right, of 343 | 318 | 318 |
| Second test: values right, of 143 | 120 | 129 (90.2%) |
| Second test: totals right, of 28 | 17 | 26 |
| Second test: wrong without a flag | 3 | 0 |

Price: on FATURA's training sample, 2 of 616 right totals now get a flag they don't need.

### When the page itself shows that it is an invoice

The model is seldom sure of a real invoice: it learned from made-up documents. That alone was a reason to review 120 of the 145 invoices. Since `rules-1.32.0` its first choice "invoice" needs no question if the page shows it ([rule](../ml/extraction/invoice_evidence.py), ADR 0019). **All** of this must hold:

- the first page with text says "Invoice" as a heading or a label;
- the rules found a number, a date and a total, and doubt neither the number nor the total;
- the total is net plus VAT, or stands there twice;
- nothing names another kind of document (a quotation, order, credit note, statement, reminder, receipt), and there is no second invoice number and no till's "cash" or "change".

The model's confidence stays as it is, and the run and the audit record say when the page settled the type. Every other question is asked as before.

**Measured on 2026-12-26 on documents already used, so this isn't an independent result:**

| 145 invoices | `rules-1.31.0` | `rules-1.32.0` |
|---|---|---|
| Asked about the type | 120 | 54 |
| Sent to review | 140 | 128 |
| Skipped review with a wrong or missing value | 0 | 0 |

- **None of 1,501 other documents is taken for an invoice:** 277 receipts, 102 contracts, 250 letters, 300 US forms, 138 US TV-station orders and contracts, 434 synthetic documents. The model calls 530 of them invoices. Four receipts headed "Tax Invoice" passed the first draft, and the words of a till were added because of them.
- **Why most invoices still go to review:** no label names the supplier on 78 of them. That question ends after two approved invoices with the same name and account.
- **Not measured: real British quotations, statements, credit notes and orders.** They look most like invoices, and only made-up ones are in the tests.

**Plan of the test, written on 2026-12-26 before anybody looked for the documents.** Does the evidence hold on new suppliers, and on the documents that look most like invoices?

- **Documents:** PDFs from councils not used so far, chosen by file name only. At least 25 invoices, at most three per supplier, none from a supplier used before; and at least 25 other business documents (quotations, statements, credit notes, orders, reminders, receipts).
- **Right answers:** as in the first test, and the kind of every document, written before AURORA runs on them.
- **Compared:** `rules-1.32.0` with `rules-1.31.0`, model 1.1.20, on the same readings. Once.
- **Marks, all needed:** no other document is accepted as an invoice; no invoice skips review with a wrong or missing value; fewer invoices are asked about the type.
- **If a mark is missed:** the result is published all the same, and the evidence doesn't go into use.

**Result, 2026-12-26: all three marks met** ([new rules](evaluation/external-council-third-rules-1.32.0.json), [rules in use](evaluation/external-council-third-rules-1.31.0.json)). From 15 councils: 36 invoices of 24 suppliers with 177 printed values, 23 of them scans; and 49 other documents: 39 quotations and estimates, a pro forma invoice, a statement, a receipt, an order confirmation, a renewal reminder, two letters (one with a paid bill behind it) and three files of several papers. Left out: one invoice of a supplier used before.

| | Mark | `rules-1.31.0` | `rules-1.32.0` |
|---|---|---|---|
| Other documents accepted as an invoice | none | 0 of 49 | **0 of 49** |
| Skipped review with a wrong or missing value | none | 0 | **0** |
| Invoices asked about the type | fewer | 35 of 36 | **26 of 36** |
| Invoices sent to review | | 36 of 36 | 36 of 36 |
| Printed values right | | 118 (66.7%) | 118 (66.7%) |

- **The page confirms none of the 49, whatever the model says.** The model calls 12 of them invoices, the pro forma invoice and the statement among them, up to a confidence of 0.94.
- **No review is saved yet.** Every invoice still has another question, mostly about the supplier's name. So the second mark was met without being put to the test: nothing skipped review.
- **The nine invoices the page confirms all have the right total.** Three other totals are wrong without a flag, all on scans. The unsure type was one of the reasons a person saw them.
- **Scans are the weak spot:** 63 of 115 values right (54.8%), against 55 of 62 (88.7%) on PDFs with text. Several are filled in by hand, which the OCR can't read.
- **Limits:** nearly all of the other documents are quotations. There was one statement and no credit note. 35 of the 36 invoices went to two councils, 30 of them to one. The answers were read by Claude and not checked by a second person. These documents are used up.

### When the invoice itself shows who the supplier is

Few invoices have a label such as "Supplier:". AURORA then asks a person whether the name is the supplier's, and on the 181 invoices used so far this was the most common question left. Since `rules-1.33.0` it isn't asked if signs of two different kinds agree on the full name ([rule](../ml/extraction/invoice_layout.py), `shows_supplier`, ADR 0020):

- the money goes to it ("payable to", the account's name);
- it is the registered company;
- it stands in the letterhead, with an address under it;
- the web or e-mail address fits it.

One of the first two must be among them, unless a label names somebody else as the customer. A person is still asked if any of these signs speaks for another name, if a longer form of the name is printed, or if people approved this supplier with another IBAN before.

**Measured on 2026-12-26 on invoices already used, so this isn't an independent result:**

| 181 invoices | `rules-1.32.0` | `rules-1.33.0` |
|---|---|---|
| Sent to review | 164 | 147 |
| Skipped review with a wrong or missing value | 0 | 0 |

- **36 names without a label are settled this way, all of them right.** 103 are still asked about, among them all 19 wrong ones.
- **The first draft settled two cut-off names.** The short form had borrowed the signs of the whole name. Now a name needs the signs itself.
- **Little else tests it:** on 800 FATURA and 62 VRDU invoices it settles no name, right or wrong.
- **Not covered then: a changed bank account without an IBAN.** Since `rules-1.37.0` [AURORA reads British accounts too](#suppliers-people-have-already-approved).

**Plan of the test, written on 2026-12-26 before anybody looked for the invoices.** Are the settled names right on suppliers the rule wasn't written on?

- **Documents:** invoices from councils not used so far, chosen by file name only, at most three per supplier, none from a supplier used before. At least 60, because the rule settles about one name in five, and most of them PDFs with text.
- **Right answers:** as in the first test, written before AURORA runs on them.
- **Compared:** `rules-1.33.0` with `rules-1.32.0`, model 1.1.20, on the same readings. Once.
- **Marks, all needed:** at least 10 names settled, and none of them wrong; no invoice skips review with a wrong or missing value; fewer invoices sent to review.
- **If a mark is missed:** the result is published all the same, and the rule doesn't go into use.

**Result, 2026-12-26: missed, so the rule isn't in use.** 56 invoices from 36 suppliers, 14 of them scans, from 11 websites ([`rules-1.32.0`](evaluation/external-council-fourth-rules-1.32.0.json), [`rules-1.33.0`](evaluation/external-council-fourth-rules-1.33.0.json)). Of 72 files, 16 were left out before the run: 10 from suppliers used before, 5 that call themselves a quotation or a request for payment, and one that can't be opened. That is fewer than the 60 planned.

| Mark | `rules-1.32.0` | `rules-1.33.0` | |
|---|---|---|---|
| At least 10 names settled | – | 14 | met |
| None of them wrong | – | 2 scored wrong | **missed** |
| No invoice skips review with a wrong or missing value | 4 | 5 | **missed** |
| Fewer invoices sent to review | 47 | 45 | met |

- **One settled name is wrong:** the rest of the sentence "payable to … and sent to" was taken as part of the name. The other is right: the page prints "Ltd" and "Limited", and the answers written beforehand had only one of them.
- **The new rule let one more error through.** The total before VAT was taken as the total, and only the question about the name had made a person look.
- **The other four skip review with the rules in use too.** Each has a wrong supplier name that AURORA took for a labelled one, so nobody was asked: words after "Remittance Address", a heading in the payment slip (twice) and the customer. The 181 invoices before had no such case. Of the 9 invoices that skipped review here, 4 were wrong.
- **Values:** 238 of 297 right (80.1%) with both.

### Names and totals nobody was asked about

`rules-1.34.0` (2026-12-26) corrects these mistakes. The rule above is in the code but switched off (`SIGNS_CONFIRM_SUPPLIER` in `workers/inference/engine.py`).

- **Beside "Remit to":** the rest of a sentence or another heading isn't the supplier. This place had been wrong for 4 of 5 council invoices.
- **At the top of the page:** a name there needs a company form ("Ltd", "Group", "& Sons") or a second sign, such as whom to pay or the web address. Otherwise a person checks it. It had been wrong for 4 of 36: a customer, a department and two buildings.
- **"Payable to … and sent to …":** the name ends before the rest of the sentence.
- **Totals:** "Total Invoice" and a misread "TOTAL£" count as labels. A person checks the smaller of several totals, and an amount whose VAT and sum are printed too.

**Measured on invoices already used, among them those that showed the mistakes, so this isn't an independent result:**

| | `rules-1.32.0` | `rules-1.34.0` |
|---|---|---|
| 56 invoices of the last test: values right | 238 of 297 | 247 of 297 |
| Wrong without a flag | 8 | 0 |
| Skipped review with a wrong or missing value | 4 | 1 |
| Sent to review | 47 | 50 |
| 181 invoices before: sent to review | 164 | 164 |
| Skipped review with a wrong or missing value | 0 | 0 |

- **The one left** lacks its due date, which the scan's text doesn't have.
- **The price:** more needless questions. On the made-up validation documents, 60 of 600 are questioned with nothing wrong, 41 before.

**Plan of the test, written on 2026-12-26 before anybody looked for the invoices.** Do the corrections hold on suppliers they weren't written on, and may the switched-off rule go into use?

- **Documents:** invoices from websites not used so far, chosen by file name only, at most three per supplier, none from a supplier used before. At least 60, most of them PDFs with text.
  - Changed the same day after the search, before any file was opened, because few councils publish single invoices. Files from websites used before are allowed if the file and the supplier are new. A pack with several invoices is split into its invoices at the page breaks, before AURORA reads it.
- **Right answers:** written before AURORA runs on them, with every form of the supplier's name that is printed ("Ltd" and "Limited").
- **Compared:** `rules-1.32.0`, `rules-1.34.0`, and `rules-1.34.0` with the rule switched on; model 1.1.20, the same readings. Once.
- **Marks for the corrections, all needed:** no invoice skips review with a wrong supplier name or total; fewer values wrong without a flag than with `rules-1.32.0`; at least as many values right.
- **Marks for the rule, all needed:** at least 10 names settled, and none of them wrong; no more invoices skip review with a wrong or missing value than without it; fewer invoices sent to review.
- **If a mark is missed:** the result is published all the same. The rule then stays switched off.

**Result, 2026-12-26: both missed by one invoice or name, so the rule stays switched off.** 53 invoices from 43 suppliers, 24 of them scans, from 16 websites ([`rules-1.32.0`](evaluation/external-council-fifth-rules-1.32.0.json), [`rules-1.34.0`](evaluation/external-council-fifth-rules-1.34.0.json), [with the rule](evaluation/external-council-fifth-rules-1.34.0-supplier-confirmed.json)). That is fewer than the 60 planned: suppliers used before, copies of used invoices and pages that aren't invoices were left out before the run.

| Marks for the corrections | `rules-1.32.0` | `rules-1.34.0` | |
|---|---|---|---|
| No invoice skips review with a wrong supplier name or total | 2 | 1 | **missed** |
| Fewer values wrong without a flag | 7 | 6 | met |
| At least as many values right | 225 of 291 | 225 of 291 | met |

| Marks for the rule | Switched off | Switched on | |
|---|---|---|---|
| At least 10 names settled | – | 9 | **missed** |
| None of them wrong | – | 0 wrong | met |
| No more invoices skip review with a wrong or missing value | 1 | 1 | met |
| Fewer invoices sent to review | 48 | 43 | met |

- **The one that still skips review** has a payment slip with "From" and the customer's name on it, misspelt there. AURORA takes "From" for the supplier's label.
- **The corrections changed one invoice of 53.** They put the question about a line of the address taken as the supplier. So this test says little about them, for or against.
- **The other five values wrong without a flag** are on invoices that a person checks for another reason: two invoice numbers, a date and two totals. One of the totals is the balance after a payment on account; the answer is the full charge.
- **Values:** 77.3% right; 141 of 161 on PDFs with text, 84 of 130 on scans.

**Corrected in `rules-1.35.0` (2026-12-26):** on the slip that comes back with the payment, "From" names the customer, and "REMITTANCE" alone is the heading of such a slip too. On the 290 invoices already used, one changes: the one above, which a person now checks. AURORA then proposes the customer from the top of the page, flagged, because the slip spells it differently. That isn't a proof on new invoices.

### An office's own papers

**Plan, written on 2026-12-26 before anybody looked for the documents.** How does AURORA do on everything that reaches a small office, and do the corrections and the switched-off rule hold on new invoices? No intended user has given documents yet. The nearest public thing is the papers that small councils publish for their meetings. They don't replace an intended user's documents.

- **Documents:** meeting papers and packs of payments, split into single documents before AURORA reads them, and single invoices. Files used before are left out.
  - **Office:** every paper in the chosen packs that came from outside or went out: invoices, letters, contracts, statements, quotations, receipts. Not the council's own agendas, minutes and reports. At least 60, none left out for being hard.
    - Added after the download, before any page was read: the packs have 3,141 pages, too many to split them all. So the packs count from the newest back, one per office in turn, until there are 60 papers; the last pack is used whole. Invoices for the other part come from all packs, the newest first.
  - **Left out and deleted:** payslips, applications and letters from private people. The test doesn't need them.
  - **Invoices:** at least 60, at most three per supplier, none from a supplier used before. Those among the office's papers count too.
- **Right answers:** the type of every document, and the printed values of every invoice, written before AURORA runs on them.
  - Added before the run, after the pages were read by eye. AURORA had read none of them:
    - A paper outside the five types has no right type (statements, receipts, order confirmations, payment advices, pro forma invoices, guidance). If AURORA accepts any type for it, that counts as wrong. One form for buying fund shares may also pass as an application.
    - A bill without the word "invoice" is an invoice. So is a council's own claim form headed "Invoice & Worksheet"; such forms count for the office only, not among the invoices of new suppliers.
    - Invoices of suppliers used before, or beyond three per supplier, count for the office only.
    - All invoices found are used, not only the first 60. One is left out because it shares its page with a payroll summary.
- **Compared:** `rules-1.35.0` with the rule that confirms the supplier switched off and on; model 1.1.20, the same readings. Once.
- **Marks for the office, all needed:** no document gets a wrong type without review; no invoice skips review with a wrong or missing value. Reported without a mark: the share sent to review, the share of types recognised, and why people were asked.
- **Marks for the corrections:** no invoice skips review with a wrong supplier name or total.
- **Marks for the rule, all needed:** at least 10 names settled, and none of them wrong; no more invoices skip review with a wrong or missing value than without it; fewer invoices sent to review.
- **If a mark is missed:** the result is published all the same, and the rule stays switched off.

**Result, 2026-12-26: the marks for the office are met, the other two parts are missed.** 61 papers from ten packs of six small councils: 34 invoices and 27 others ([report](evaluation/external-council-office-rules-1.35.0.json), [with the rule](evaluation/external-council-office-rules-1.35.0-supplier-confirmed.json)). 99 invoices from 61 new suppliers, 24 of them also among the office's papers ([report](evaluation/external-council-sixth-rules-1.35.0.json), [with the rule](evaluation/external-council-sixth-rules-1.35.0-supplier-confirmed.json)).

| Marks | Result | |
|---|---|---|
| Office: no wrong type without review | 0 of 61 | met |
| Office: no invoice skips review with a wrong or missing value | 0 of 34 | met |
| Corrections: no invoice skips review with a wrong supplier name or total | 1 of 99 | **missed** |
| Rule: at least 10 names settled | 2, both right | **missed** |
| Rule: no more invoices skip review with something wrong | 1, and 1 without it | met |
| Rule: fewer invoices sent to review | 89, and 91 without it | met |

- **For the office AURORA was careful, but saved almost no work:** 58 of 61 papers went to a person. The three that didn't were invoices with every value right. The proposed type was right for 34 of the 40 papers that have one.
- **The biggest cause is a fault:** AURORA didn't read 17 of the 99 invoices at all, 14 of the office's 34. Each is a picture on a page that also has a printed footer with the name of the meeting. The footer has 43 or 44 characters, 40 are enough to count as the page's own text, and the picture is then left unread. A person was asked about all of them, but nothing told them that the page hadn't been read.
- **The one that skipped review** has its supplier's name on the payment slip. A due date beside it, printed slightly higher, split that line for AURORA, and the name lost its first word.
- **Values:** 61.6% right; without the 17 unread invoices 74.1% (80.9% on PDFs with text, 47.1% on scans, several of them handwritten).
- **Nine more values are wrong without a flag** on invoices that a person checks for another reason: six totals, two dates, one invoice number.
- **What it doesn't show:** councils aren't the intended user, and one person's reading made the right answers.

**Corrected on the same day.** This is measured on the papers that showed the faults, so it isn't a proof on new ones:

- **Pages with a footer:** if a page has less than 300 characters of its own and pictures cover a quarter of it, the picture is read too. That reading is used if it has more than twice as many words. In our 2,242 different test files it looks at 45 pages and uses the picture on 30. Among them are all 20 invoice pages that had only a footer. Most letters and the quotations keep their own text; a few maps and photographed forms are read badly, with a low confidence that shows it. A page with 300 characters or more of its own is still not read from its picture. If the picture can't be read, a scan keeps its own text and a person is told that nothing was compared; any other page fails, as a scan without text does.
- **Lines (`rules-1.36.0`):** a word right beside another at the same height stays on its line. On the 399 invoices of all council tests, one value changes: the name above, now right. Two invoices get one more question about a right name; a person saw them anyway.

| | Before | After |
|---|---|---|
| 99 invoices: values right | 321 of 521 (61.6%) | 385 of 521 (73.9%) |
| 99 invoices: skip review with something wrong | 1 | 0 |
| 99 invoices: wrong values without a flag | 10 | 12 |
| 99 invoices: sent to review | 91 | 91 |
| Office's 34 invoices: values right | 78 of 175 (44.6%) | 128 of 175 (73.1%) |
| Office's 61 papers: sent to review | 58 | 58 |

A person now gets the values to check instead of empty fields, but is asked as often as before, mostly because no label names the supplier or because the type isn't certain enough. The newly read pages also bring three wrong values without a flag, two totals and a name. All three invoices go to a person for other reasons, but nothing points at the wrong value. The 24 invoices in both sets are counted in each.

### Suppliers people have already approved

On the 399 invoices of all council tests, 363 go to a person, 76 of them only because no label names the supplier. 8 of those 76 names are wrong, so the question can't simply be dropped. After two approved invoices with the same name and the same account it isn't asked any more, but only 24 of the 399 print an IBAN.

Since `rules-1.37.0` (2026-12-26) AURORA also reads the British sort code and account number ([rule](../ml/extraction/bank_account.py), ADR 0021): both or neither, and nothing if a page shows two accounts. They are optional fields, and nobody is asked if they are missing.

- **Reading:** the rule was written on 54 invoices. On the 345 others it read 244 of 266 that print a sort code label. Three small corrections came after that, so today's 293 of 310 over all 399 isn't an independent result. Most of the rest have blank, covered or damaged details. The seven numbers read without a label beside them were compared with the page's text, and all are right.
- **No side effects:** no other value changes, two invoices get a question about the account, and none goes to a person only for that.
- **What the memory would save:** played through in the order of the files, as if a person had approved every invoice, it answers 21 of the 26 questions about a right name on a supplier's third or later invoice, and 8 invoices skip review. The sets hold at most four invoices per supplier, so they can't show what an office with regular suppliers gets.
- **What the warning costs:** in the same run 10 invoices show another account than the supplier's earlier ones. 8 print a different one. The other 2 look like misread digits on scans.

### Totals nobody was asked about

On the 399 invoices of all council tests 23 totals were wrong, 15 of them without a flag. `rules-1.38.0` (2026-12-27) corrects the causes that can be told from the page, and has a person check the rest:

- **Not an amount:** a time ("Total Hours:Minutes 12:00"), and eight digits or more in a row without a currency, which are a reference.
- **Labels:** "Incl Vat", "Total Charge" and "Amount of … due" name the total. "Total: Nett" and "Total Goods" name a part of it.
- **Nothing confirms it:** a person checks the total if it isn't printed twice, two amounts don't add up to it, and no amount is it without its VAT. This applies to scans, because digits are misread there, to weak labels, and to bare whole numbers ("Total: 18 HOURS"). A clearly labelled total in a PDF's own text isn't questioned.
- **Before VAT:** a person also checks an amount if the same amount with a usual VAT on it is printed.

**Measured on the invoices the rules were written on, so this proves nothing for new ones:**

| | `rules-1.37.0` | `rules-1.38.0` |
|---|---|---|
| 399 invoices: totals wrong without a flag | 15 | 0 |
| Totals wrong with a flag | 8 | 13 |
| Right totals with a flag | 19 | 45 |
| Sent to review | 363 | 363 |
| 600 synthetic documents: flagged with nothing wrong | 60 | 60 |

- **What it costs:** 26 more right totals carry a flag, all on invoices a person sees anyway. Asked on every page, the same question would have taken the synthetic documents from 60 to 129. On pictures of invoices whose amounts don't add up it asks nearly always: 575 of 620 right totals in FATURA's training sample, to catch one wrong one.

### Test of the totals, and of regular suppliers

**Plan, written on 2026-12-27 after the rules were finished and before any of the packs was opened.** Do the corrections to totals hold on new invoices, and does AURORA ask less about suppliers it knows?

- **Documents:** 115 packs that councils publish for their meetings, chosen by file name and size only. Each invoice is cut out at the page breaks before AURORA reads it. Payslips, applications and private letters are left out, and the rest of the packs is deleted after the test.
- **Part 1, totals:** every invoice in the 31 packs not used before, at most three per supplier and none that is among the 399. At least 40. Those of suppliers used before count, but are also reported apart.
  - **Compared:** `rules-1.37.0` and `rules-1.38.0`, model 1.1.20, the same readings. Once.
  - **Marks, all needed:** fewer totals wrong without a flag than before, and at most 1 in 50 invoices; at least as many totals right; no invoice skips review with a wrong total; at most 1 in 20 invoices goes to a person only because of the new question.
- **Part 2, regular suppliers:** the invoices of the 84 packs used before, with their repeats, and of the new packs of two of the four new councils. Each council is an office of its own, and its invoices arrive in the order of the packs' dates. If there are too many to read by eye, the newest packs count, back to 200 invoices.
  - **Played through:** after each invoice a person approves the right name and account. The memory is empty at the start.
  - **Marks, all needed:** the memory never lets a wrong name pass; from a supplier's third invoice on it answers at least half of the questions about a right name.
  - **Reported without a mark:** invoices that skip review because of it, and questions about a changed account, right and wrong.
- **Right answers:** written before AURORA runs on them: the total for part 1, the supplier's name and account for part 2, and the other printed values where time allows.
- **If a mark is missed:** the result is published all the same.

**Result (2026-12-27): totals met all their marks; regular suppliers missed one.** Run once. Reports: `evaluation/external-council-seventh-totals-rules-*.json` and `evaluation/regular-suppliers-rules-1.38.0.json`.

**Part 1:** 80 invoices of 49 suppliers, 57 of them scans.

| Mark | `rules-1.37.0` | `rules-1.38.0` | |
|---|---|---|---|
| Totals wrong without a flag: fewer, at most 1 | 2 | 0 | met |
| Totals right: at least as many | 73 | 73 | met |
| Wrong total on an invoice that skips review: none | 0 | 0 | met |
| To a person only because of the new question: at most 4 | | 0 | met |

- **Small numbers:** the new rules caught two wrong totals, and 5 more right ones carry a flag (6, now 11). 69 of 80 go to a person with either version.
- **Suppliers used before** have 34 of the 80 invoices, new ones 46. Each group had one of the two wrong totals.
- **Other values wrong without a flag:** 2 invoice numbers (a postcode, and O for 0), 1 date and 2 names, once the three below are taken off. The date and both names come from an **email's header** printed above the invoice: the sender counts as the supplier, once with the address behind the name. That one skipped review.

**Part 2:** 197 invoices of 66 suppliers at five councils.

| Mark | Result | |
|---|---|---|
| Wrong names the memory lets pass: none | 0 of 24 | met |
| Questions about a right name answered from the third invoice on: at least half | 12 of 50 | **missed** |

- **Why:** 25 of the 38 questions left have a low confidence as their reason (`field_low_confidence`): the name only stands in the letterhead, and nothing else on the page backs it. The memory doesn't settle that, even though name and account are those of two approved invoices. 23 of them are one gardener's. The other 13 have no account AURORA could compare, or one that nobody had approved under that name twice.
- **Skip review because of the memory:** 5 invoices (172 to a person without it, 167 with it). Name and account were right on all five.
- **Changed accounts:** one supplier really had a new bank account, and AURORA asked. It also asked about two that printed an account for the first time. Two others it didn't: one used another company's name and was asked about as a new supplier, one was handwritten. 5 questions were needless: 4 because the customer had been read as the supplier, 1 because of a misread digit.
- **Accounts:** 139 of 158 printed ones read right, 2 wrong, 17 not found.

**Departures from the plan.** The first two were decided before the run:

- 8 invoices in the packs of two councils were among the 399 and were left out, so two of the new packs weren't entirely new.
- Pro formas were left out, as in the earlier tests, and pages that also show somebody's pay.
- The right answers lacked a name the page prints on 3 invoices of part 1 and 1 of part 2. The reports count them as wrong; no mark depends on them.
- 63 older invoices beyond the limit were cut out too. The packs are deleted.
- 88 of part 2's 197 invoices were in earlier tests already, as the plan allowed. None of part 1's was.

### Test of the memory, corrected

**Plan, written on 2026-12-27 after the corrections and before AURORA read any of these invoices.**

- **Corrected:** two approved invoices with the same name and account now also answer the low confidence of a name without a label. Doubts about how it was read stay. `rules-1.39.0` reads none of an invoice's values from the header of an email printed above it.
- **Documents:** 33 of the 63 older invoices left over from the last test, two councils, 2022 to 2024. The other 30 are 9 that part 1 of that test had, 19 from earlier tests, a quotation, and a slip nobody can read. They are played through in the same way with an empty memory. The right names and accounts are written first. Once.
- **Marks, both needed:** the memory never lets a wrong name pass; from a supplier's third invoice on it answers at least half of the questions about a right name.
- **What it can't show:** only 9 of the 33 are a supplier's third or later invoice, and most of the suppliers were in the last test.
- **Reported without a mark:** both corrections on the invoices used before.

**Result (2026-12-27): both marks met, but the test says nothing about the correction.** Run once. Reports: `evaluation/regular-suppliers-older-rules-1.39.0.json` and, for the invoices used before, `evaluation/regular-suppliers-rules-1.39.0.json`.

- **New invoices:** the memory let no wrong name pass and answered 2 of 3 questions. The case it was corrected for didn't come up: `rules-1.38.0` with the old memory gives the same answers. The third question stayed because the account wasn't read.

**On the invoices used before, so not a proof:**

| 197 invoices of part 2 | Before | Corrected |
|---|---|---|
| Questions about a right name answered from the third invoice on | 12 of 50 | 37 of 50 |
| Skip review because of the memory | 5 | 28 |
| Wrong names the memory lets pass | 0 | 0 |

- **Those 28:** name, account, invoice number, dates and total were compared with the text of the page, and all are right. 23 are one gardener's, at three councils.
- **Email headers:** of the stored readings of real and filled-in documents, 9 documents have one. Nothing changes on the other six that matters: they aren't invoices and still go to a person. DocILE isn't stored here any more, so it wasn't looked at. Three invoices of the council tests now get the right supplier: 2 were wrong without a flag, and on the third the sender's name stood for the company's. One loses its date, which stood only in the email, and goes to a person.

### Scans: table lines and dates

All 171 scans of the council tests were gone through, 879 printed values. 621 were right. Of the other 258, the OCR had lost 121 and the rules had missed 137 that were in the text.

- **Upright lines:** Tesseract skips words in narrow table cells, such as the number and date in an invoice's box. Thin upright lines are now erased before a page is read (`ml/preprocessing/ocr.py`), except in dark cells with white words. In a dim photo, "dark" is measured against the paper.
- **Dates (`rules-1.40.0`):** "05-OCT-23", "28/Sep/2025", "2026 Sep 08", "23rd April" with the "rd" read as marks, and one date for "Invoice date / Delivery date". A postcode beside "Invoice Number" isn't the number.

| 171 scans, used before, so not a proof | `rules-1.39.0` | With both |
|---|---|---|
| Values right | 621 of 879 (70.6%) | 668 (76.0%) |
| Invoice dates right | 107 of 167 | 131 |
| Totals right | 132 of 168 | 138 |
| Supplier names right | 88 of 165 | 87 |
| Values wrong without a flag | 11 | 8 |
| Sent to review | 160 | 160 |

- **PDFs with text:** 17 more dates right on the 308 invoices, none worse.
- **Other documents, samples:** 25 Swedish letters read the same. 38 US forms have 3 more values right and none worse, after two form rules learned that cells are now read as rows. 40 receipts: one total better, one worse. 40 generated invoices: one name worse.
- **Tried and dropped:** 300 instead of 200 dpi, Tesseract's other page modes, English only, and erasing the lines across as well. Each read fewer values, or more of them wrong without a flag.
- **Still lost:** handwriting, very small pictures, and most names that stand only in a logo.

### Test of the scans

**Plan, written on 2026-12-27 after the correction was finished and before any of the packs was opened.** Does the correction hold on scans AURORA has never seen?

- **Documents:** 97 packs that six British councils and an American fire station publish for their meetings, chosen by search excerpt, file name and size. No website used before. Each scanned invoice is cut out at the page breaks before AURORA reads it, at most three per supplier. A scan is a page whose words are a picture, also if a scanner has put its own text behind it. Payslips, applications and private letters are left out, and the rest of the packs is deleted after the test.
- **How many:** at least 40 British scans. If there are fewer, the user decides before anything is read. The American bills are reported apart and have no marks.
- **Compared:** the version before (`main`, `rules-1.39.0`) and the new one (`rules-1.40.0`), each with its own reading of the same files, model 1.1.20. Once.
- **Marks, all needed, on the British scans:**
  - at least 3 percentage points more of the printed values right;
  - more invoice dates right;
  - no more values wrong without a flag;
  - totals, invoice numbers and supplier names: of each at most one fewer right;
  - no invoice that skips review with a wrong value, unless it did so before.
- **Right answers:** written before AURORA reads anything, for number, dates, supplier, total, currency and IBAN, where the page prints them.
- **If a mark is missed:** the result is published all the same.

**Result (2026-12-27): not run, too few scans.** The 97 packs, 3,958 pages, had 3 scanned invoices: 2 printed, 1 filled in by hand. Most picture pages are letters, forms, plans and photos. AURORA read none of it, so nothing is known yet about new scans. The packs are deleted; the 3 scans are kept, unread, for a later test with the same marks.

### Test on scans from three councils

**Plan, written on 2026-12-27, after the files were chosen and before AURORA read any of them.** The first page of six of them had been looked at, only to see whether they are scans. Does the correction hold on real scans AURORA has never seen?

- **Documents:** 35 bundles of paid invoices, 105 MB, that three English parish councils publish. Chosen by file name and size. Files of the same councils were used before, so some suppliers may be known; none of these files was.
- **An invoice counts** if its page is a picture (a scanner's own text behind it doesn't matter), it is a bill with a number, a date or a total, and it wasn't used before, also not as another copy. At most three per supplier, the first ones in the order of the files. Payslips, private people's letters and claims, statements, receipts and order confirmations are left out. Pages are cut out as they are, not straightened or turned.
- **How many:** at least 40. If there are fewer, nothing is read.
- **Compared:** `rules-1.39.0` (commit `1671042`) and `rules-1.40.1`, each with its own reading, model 1.1.20. Once.
- **Marks:** the five of the [test of the scans](#test-of-the-scans), unchanged.
- **Right answers:** written before AURORA reads anything, from the picture alone. Handwritten notes aren't values, but an invoice written by hand counts.
- **Reported besides:** invoices of suppliers AURORA has met before, and of new ones, apart.
- **If a mark is missed:** the result is published all the same. The pages that aren't used are deleted.

**Result (2026-12-27): all five marks met, the correction holds on new scans.** 409 of the 412 pages are pictures. 127 invoices from 73 suppliers count, 97 of them from 60 suppliers AURORA had never met.

| Values right | 1.39.0 | 1.40.1 | of |
|---|---|---|---|
| All | 434 (65.0%) | 474 (71.0%) | 668 |
| Invoice date | 69 | 89 | 124 |
| Total | 100 | 109 | 126 |
| Invoice number | 59 | 59 | 120 |
| Supplier name | 58 | 60 | 127 |
| Due date | 40 | 42 | 49 |
| Currency | 103 | 110 | 116 |
| IBAN | 5 | 5 | 6 |

- 44 values became right and 4 were lost.
- Known suppliers went from 63.2% to 70.6%, new ones from 65.5% to 71.1%.
- 125 of the 127 went to a person (126 before). Both that skipped review have every value right. 27 invoices have every value right (22 before), and 120 were recognised as invoices, as before.
- **12 values are wrong without a flag, as many as before.** All are on invoices that a person sees anyway. 10 are invoice numbers longer than 25 characters, cut at a hyphen (made-up example: `INV-GB-1234567890-2024` instead of `INV-GB-1234567890-2024-12345`). In one more the scan lost the end of such a number. The last is an invoice date that 1.39.0 didn't find and 1.40.1 reads with a wrong year.
- Supplier names and invoice numbers stay the weak point: about half are right, and most of the others are missing or flagged.
- Left out by the plan's rules: an invoice used before, and two rent letters to private people. The right answers were written by Claude from the pictures. The small, handwritten and turned pages were checked enlarged, the others on overview sheets.
- **Corrected in `rules-1.40.2`:** numbers of up to 40 characters are read whole, longer ones not at all, and a number that ends in one hyphen or slash is flagged. On the same readings the 10 cut numbers are right and the broken one is flagged: 484 of 668 values right (72.5%), 1 wrong without a flag. These scans showed the mistake, so this is no new test, and the table stays as it came out. Nothing changes on the invoices of the earlier council tests; on 1,460 training documents from other sources one reference gets the new flag.

#### Why names and numbers were missed

118 supplier names and invoice numbers were still missed or wrong with `rules-1.40.2`. In 87 of them Tesseract had read the right value and the rules didn't take it; 31 were misread, handwritten or only in a logo. `rules-1.41.0` corrects the causes that have a label or a fixed place:

- **Supplier:** "Sold by" on a marketplace's invoice; the whole name behind "payable to" and "By BACS:", also in the next line; the column beside the invoice date, if nothing else names a supplier. A person still checks each of them: on one older invoice the text had lost a letter of the seller's name.
- **Number:** "INVOICE: 1204/26", "VAT Invoice", "Bill number", "Bill reference", "Number:" under the title. A house number beside the label isn't one. A number without such a label is only a suggestion with low confidence.
- **Not done:** names that only the letterhead has (20), because guessing there could name the customer.

| Same readings, `rules-1.40.2` → `rules-1.41.0` | These 127 scans | 692 older council invoices |
|---|---|---|
| Values right | 484 → 532 of 668 (79.6%) | 2,217 → 2,251 of 2,748 |
| Supplier names right | 60 → 86 of 127 | 24 more |
| Invoice numbers right | 69 → 91 of 120 | 10 more |
| Right values lost | 0 | 0 |
| Wrong without a flag | 1 → 1 | 12 → 12 |
| Sent to a person | 125 → 125 | 616 → 616 |

The rules were written on these scans, so 79.6% isn't a test result. Only new scans can show what they are worth.

#### Test of the rules on scans from five other councils

**Plan, written on 2026-12-27, after the files were chosen and before anybody went through their pages or AURORA read any.** Small previews of the first page of some files had been looked at, only to see whether they are scans. Are the rules of `rules-1.41.0` worth anything on invoices they weren't written on?

- **Documents:** 23 files, 122 MB, that five English and Welsh councils publish. None of these councils was used before. Chosen by file name, size and preview from the file lists of the council websites that allow automated requests.
- **An invoice counts** under the rules of the [test on three councils](#test-on-scans-from-three-councils), unchanged: a picture, a bill with a number, a date or a total, not used before, at most three per supplier, the first ones in the order of the files.
- **How many:** at least 40. If there are fewer, nothing is read.
- **Compared:** `rules-1.40.2` (commit `82e2f54`) and `rules-1.41.0` (commit `6acd440`) on the same reading by Tesseract, which didn't change between them. Model 1.1.20. Once.
- **Marks:**
  1. Supplier names and invoice numbers, taken together: at least 5 percentage points more are right.
  2. At most 2 values that were right are lost.
  3. No more values are wrong without a flag than before.
  4. Totals and invoice dates: neither has more than one right value fewer.
  5. No invoice with something wrong newly skips the review.
- **Right answers:** written before AURORA reads anything, from the picture alone. Handwritten notes aren't values, but an invoice written by hand counts.
- **Reported besides:** suppliers AURORA has met before and new ones, apart.
- **If a mark is missed:** the result is published all the same. The pages that aren't used are deleted.

**Result (2026-12-27): all five marks met, but the gain is about a third of that on the scans the rules were written on.** 194 invoices from 131 suppliers count, 185 of them from 125 suppliers AURORA had never met.

| Values right, same reading | 1.40.2 | 1.41.0 | of |
|---|---|---|---|
| All | 798 (74.7%) | 821 (76.9%) | 1,068 |
| Names and numbers together | 223 (59.6%) | 246 (65.8%) | 374 |
| Supplier name | 111 | 114 | 194 |
| Invoice number | 112 | 132 | 180 |
| Invoice date | 134 | 134 | 191 |
| Due date | 85 | 85 | 105 |
| Total | 168 | 168 | 194 |
| Currency | 179 | 179 | 191 |
| IBAN | 9 | 9 | 13 |

- **The number rules hold, the name rules hardly matter here:** 20 more numbers are right, but only 3 more names. On the scans they were written on it was 22 and 26. Names are right on 59% of the invoices.
- 23 values became right, none was lost. Two more numbers are read wrong instead of not at all, both flagged. 60 invoices have every value right (50 before).
- **17 values are wrong without a flag, as many as before.** All are on invoices that a person sees anyway. 6 are totals (3 of them lost the pence, which stand in a column of their own), 6 are invoice numbers (3 cut at a space, 3 misread by a digit or letter), 4 are supplier names and 1 is a date.
- 187 of the 194 went to a person (188 before). Of the 7 that skipped review, 4 have every value right. The other 3, of one supplier, lack the due date and have nothing wrong; both versions let them pass.
- Known suppliers: 50 of 52 values right with both. New ones: 73.6% before, 75.9% now.
- 175 were recognised as invoices with both. One, a photo of a handwritten slip, gave no text at all.
- **Limits:** 144 of the 194 come from one council. Pro-forma invoices were counted, because they ask for payment; the plan didn't say so. The right answers were written by Claude from the pictures. Before the reading, the upper part of nearly every page was compared a second time, enlarged. That corrected one invoice number.
- **Corrected in `rules-1.42.0`:** pence that stand apart from the total (made-up example: "£412 65") are read with it, if a currency stands before the amount and nothing but the pence behind it in the line. A person always checks such a total. On the same readings 5 totals become right, 3 of them wrong without a flag before: 826 of 1,068 values right (77.3%), 14 wrong without a flag. These scans showed the mistake, so this is no new test, and the table stays as it came out. Nothing changes on 860 older council invoices.
- **A wrong answer, found on 2026-12-28:** one invoice prints its payee over two lines, and only the second had been written down. AURORA was right with both versions. With the answer corrected, both columns have one supplier name more (112 and 115 of 194) and one value more (799 and 822). No mark changes. The table stays as it came out.

#### Why names were still missed

80 supplier names of these 194 scans were missing or wrong with `rules-1.42.0`:

| Cause | Invoices |
|---|---|
| Payment details in words the rules didn't know, or a name right over the sort code | 20 |
| Something else taken, or the name cut or joined | 18 |
| Not readable: handwriting, logos, misread letters | 16 |
| A sentence names the supplier: a trading name, whose property the goods are, for whom an agent sells | 15 |
| Only the letterhead has the name | 8 |
| The heading of the payment slip is read in pieces, so its "To:" looked like the customer | 2 |
| The wrong answer above | 1 |

`rules-1.43.0` reads the payment details, the sentences and the slip. Who is paid now comes before a name that only stands at the top or fits a web address. **A person checks every name found this way:** the new signs propose a name, but don't settle one.

- **Not done:** names that only the letterhead has, because guessing there could name the customer. On 5 of the 194 invoices the customer is still taken for the supplier, always flagged. A [setting](#your-own-organisation-as-the-supplier) now adds a warning that says so.

| Same readings, `rules-1.42.0` → `rules-1.43.0` | These 194 scans | 127 earlier scans | 733 older council invoices |
|---|---|---|---|
| Values right | 827 → 864 of 1,068 (80.9%) | 532 → 539 of 668 | 2,328 → 2,344 of 2,897 |
| Supplier names right | 115 → 152 of 194 | 86 → 93 of 127 | 513 → 529 |
| Right values lost | 0 | 0 | 0 |
| Wrong without a flag | 14 → 13 | 1 → 1 | 13 → 13 |
| Sent to a person | 187 → 187 | 125 → 125 | 653 → 653 |

Nothing changes on 1,000 training invoices from two other sources. The rules were written on the 194 scans, so 80.9% isn't a test result. Only new scans can show what they are worth.

### Your own organisation as the supplier

On an invoice you receive, your own name is the customer's. Set `AURORA_OWN_NAMES` in `.env`, with semicolons between several names, and run `make up`. If AURORA reads one of them as the supplier, the reviewer gets the warning "own organisation". The setting is empty by default.

- **Only a warning** (decided on 2026-12-28): the name stays, because you may issue invoices yourself. Such a document always goes to a person, also when the name has a label or belongs to a known supplier.
- **What counts as the same name:** the whole name, whatever its capitals, spaces and punctuation, with or without "The" and endings such as "Ltd". From ten letters on, one may be misread. With more, neighbours such as "East" and "West Sussex County Council" would be mixed up.
- **Measured** on the stored readings of the 1,054 council invoices, with the names of seven councils set: the warning appears on 4 of the 5 new scans where the customer was taken for the supplier, and on none of their right names. The fifth name has three misread letters and is flagged for another reason. On the 860 older invoices it appears on 9 wrong names and on 1 right one, an invoice the council issued itself.
- **Not covered:** documents processed before the setting was made, until they are processed again, and names a reviewer types or a connected language model suggests.

### Test on printed and scanned invoices

**Plan, written on 2026-12-27 before anything was printed.** No source with 40 new scanned British invoices was found that may be used. So real invoices AURORA already knows as PDFs are printed and scanned on an ordinary scanner. Does the correction hold on scans it has never seen?

- **What it can't show:** how AURORA reads suppliers it has never seen. The rules were written with some of these invoices in view, and all were read in earlier tests. New are only the paper, the printer and the scanner. A clean printout is also easier to read than much of what an office receives.
- **Documents:** 40 invoices, 46 pages, from 40 suppliers, drawn by lot (seed 20261227) from the 220 in the first six sets that are in pounds, have at most two pages, are text and not a picture, and have right answers for number, date, supplier and total. Nobody looked at how AURORA had done on them. One page whose font broke in copying and those that aren't A4 are printed from a picture at 400 dpi.
- **Scanning:** all pages, some put in slightly crooked. A page is scanned again only if it is missing or cut off, and that is decided before AURORA reads anything. If a page can't be had, its invoice is left out and the result says so.
- **Right answers:** those written for the earlier tests, unchanged.
- **Compared:** `rules-1.39.0` (commit `1671042`) and `rules-1.40.0`, each with its own reading of the same scans, model 1.1.20. Once.
- **Marks:** the five of the [test of the scans](#test-of-the-scans), unchanged. If the old version already reads the clean printouts well, there may be no room for 3 points more. The mark is then missed all the same.
- **Reported besides:** both versions on the same invoices as PDFs, to show what the paper costs.
- **If a mark is missed:** the result is published all the same.

### Simulated scans

**Plan, written on 2026-12-27 before any page was made.** The same question on computed scans, while the printed ones aren't there yet. It doesn't replace them: the damage is computed, and a real scanner also makes shadows, folds, streaks and uneven light.

- **Documents:** one invoice from each of the 109 suppliers the draw above left over, chosen by the same lot. The 40 for the printer stay unread as scans.
- **Damage:** the levels good, fair and poor that `ml/evaluation/ocr_eval.py` had long before the correction, unchanged: 200, 150 and 120 dpi in grey, turned by 0.5, 1.5 and 2.5 degrees, with specks, blur, noise and JPEG compression. Each page is a picture without text. Each invoice is read at all three levels.
- **Compared:** `rules-1.39.0` and `rules-1.40.0`, each with its own reading, and both on the PDFs themselves. Model 1.1.20. Once.
- **Marks:** the five of the [test of the scans](#test-of-the-scans), at each level. They say whether the correction helps here; the open question about real new scans stays open whatever comes out.

**Result (2026-12-27): the correction helps at every level; all marks met on good and fair scans, one missed on poor ones.** 109 invoices with 608 printed values:

| | PDF | good | fair | poor |
|---|---|---|---|---|
| Values right, `rules-1.39.0` | 88.2% | 78.0% | 58.7% | 23.7% |
| Values right, `rules-1.40.0` | 89.8% | 82.6% | 65.5% | 26.6% |
| Values better / worse | 10 / 0 | 30 / 2 | 45 / 4 | 28 / 10 |
| Invoice dates right, of 109 | 94, now 102 | 75, now 90 | 50, now 62 | 18, now 23 |
| Totals right, of 109 | 104, now 104 | 92, now 97 | 69, now 82 | 18, now 21 |
| Wrong without a flag | 0, now 0 | 4, now 4 | 4, now 4 | 6, now 4 |
| Sent to a person | 91, now 91 | 102, now 102 | 108, now 108 | 109, now 109 |

- **Missed:** on poor scans 18 more values are right, 2.96 points; 3 were needed.
- **Nothing wrong skipped review,** at any level, in either version.
- **A fault, in both versions:** 5 of the 327 scans (4 fair, 1 poor) can't be processed. The search for a supplier's name over two lines fails when the line below is only a full stop, as a speck can be. They count as failed. One more poor scan gave no text at all.
- **Corrected in `rules-1.40.1`:** the 5 are processed and go to a person. The same readings then have 66.9% right on fair scans and 27.0% on poor ones; the other 431 results are the same. The marks above stay as they came out.
- **Limits:** the invoices were known, some from writing the rules, and the damage is computed.

## Quality gates

`ml/training/quality_gates.json` holds the limits. A version that misses one, or has no result for it, can't be promoted. The most important ones allow **no wrong type to be accepted** on layouts, form families, senders or sources left out of training. The limits for calibration were changed after 1.0.0 had been measured, and several gates were added after a model showed the problem; the file says so.

To retrain on approved documents: `app.cli export-feedback`, then `train_classifier --feedback`. Nothing retrains by itself. The export holds personal data, and such a model is confidential.

## Tried and stopped

| Attempt | Why it stopped |
|---|---|
| Training on third-party data (1.2.1 to 1.6.0) | The model learns the source instead of the type: 1.2.1 accepted 400 US forms as contracts, 1.6.0 took 200 Swedish test documents for letters |
| Two fine-tuned transformers | 110 and 26 wrong types accepted on other sources; the linear model accepts none |
| Embedding guard | 320 of 400 wrong types still accepted |
| Learned layout extractors | Too many wrong values, then too few right ones; 19 forms are too few |
| Recognising receipts (1.8.0, 1.9.0) | 82 of 110 test receipts recognised, 88 needed |
| New rules for receipt totals on invoices | Wrong totals without a flag: 25 of 346, where 17 were allowed |
| Claude Opus 5.6, connected, for unknown layouts | 4.7% of the suggestions wrong; 10% allowed ([test](#claude-opus-56-as-the-connected-model)) |
| Local language model for unknown layouts | 37.3%, then 15.7% of the suggestions wrong; 10% allowed ([trial](#language-model-trial)) |
| Semantic search | Results for 5 of 20, then 4 of 20 questions nothing answers; 2 allowed |
| Replacing a scan's own text by our reading | Better on US forms, worse on Swedish letters. Differences are flagged instead |

**The transformers' pins,** fixed before their run on dataset `synthetic-1.1.0-s42-ac3c4a39eb` (`tests/ml/test_transformer.py` compares them):

- `bge-small-en-v1.5` (MIT): revision `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a`, weights `3c9f31665447c8911517620762200d2245a2518d6e7208acc78cd9db317e21ad`
- `distilbert-base-multilingual-cased` (Apache 2.0): revision `45c032ab32cc946ad88a166f7cb282f58c753c2e`, weights `fcf002be901b9ad708e0df430b8d18deaa4b3fe3519e24e9017a5ee17ca2c228`

## Connecting a language model

**Optional and off by default.** Forms in unknown layouts are where the rules find little. An operator can connect a language model of their own, and reviewers can then ask it for the document type and values (ADR 0018).

1. In `.env`, set `AURORA_LLM_URL` (with its version, such as `http://host.docker.internal:11434/v1` for Ollama on this computer), `AURORA_LLM_MODEL`, `AURORA_LLM_GROUPS` (whose documents may be sent, or `*`) and, if needed, `AURORA_LLM_API_KEY`.
2. For a service outside this computer, also set `AURORA_LLM_EXTERNAL=true`. **The whole text of a document then goes to that company.** Whether that is allowed is for the operator to settle first.
3. `make llm-check` asks the model about made-up documents and counts right and wrong types and values. **Do this before anybody relies on it:** results of one model say nothing about another.
4. `make up`.

- It needs the "chat completions" interface: `POST <address>/chat/completions`. A request holds only the model's name and the messages, because services refuse different options. Add what yours needs in `AURORA_LLM_OPTIONS`, for example `'{"temperature": 0, "max_tokens": 1024}'` for a local model.
- NuExtract models want their own form of a request: `AURORA_LLM_STYLE=nuextract`.
- **Type:** asked about when the classifier is unsure and nobody has decided. It is a question of its own, before the values. If the model names another type, the reviewer takes it over or keeps the current one, and can then ask for the values. A type can't be checked against the page.
- **Values:** asked about for fields that are missing or in doubt. A suggestion is shown only if it stands on a page as a whole, not as a part of a longer number, amount or word, and never becomes a value until a person uses it. The approved result records which model it came from.
- **Unclear dates:** if nothing on the document says whether 04/11/2023 is in April or November, the reviewer sees the date as printed and chooses. With `AURORA_DATE_ORDER=day-first` there is no question, unless the document shows the month first.
- **Lost letters:** if a second reading of a scan has "Öberg" where the page's text has "Oberg", the reviewer chooses between the two. This goes for people, companies and other words. Documents processed before this was added get the warning after reprocessing. The model isn't told.
- The document is sent twice if both type and values are asked for. `AURORA_LLM_TIMEOUT_SECONDS` counts for both together.
- A model can still pick a wrong value that is on the page: 4.7% of the suggestions in one test below, 15.7% in the other. Compare each with the page.

### Claude Opus 5.6 as the connected model

**Test on 2026-12-25: all three marks met.** `claude-opus-5-6` over Anthropic's chat completions interface, with AURORA's own requests, on the 120 made-up forms NuExtract3 had failed on. The marks were the same and set before the run. Results: `evaluation/connected-claude-opus-5-6.json`.

| Mark | Claude Opus 5.6 | NuExtract3 (trial below) |
|---|---|---|
| At least 130 of 260 right | 243 | 231 |
| At most 10% of the suggestions wrong | 12 of 255 (4.7%) | 43 of 274 (15.7%) |
| At most 10% wrong on 5 of the 6 forms | 5 forms | 2 forms |

- The type was right for all 120. 5 values were missing. 3.7 seconds per document (median, type and values).
- **None of the 12 wrong values was misread by the model.** 8 were "Oberg" for "Öberg", as in the text it was sent. 4 were dates such as 04/11/2023, which AURORA took as day first without saying so.
- **Changed because of this:** the two choices above. Counted afterwards on the same stored answers, all 12 come with the right value as the second choice, and 2 of the 243 right ones get a needless question. These forms led to the change, so this isn't an independent result. For companies and other words the number of needless questions wasn't measured.
- **What it doesn't show:** the forms are made up and of two types only (medical certificates and applications). Real documents still need a test.
- Anthropic describes this interface as meant for testing and comparing models, not as a long-term solution.

## Language model trial

**Ended on 2026-12-25: both checks failed.** NuExtract3 isn't part of AURORA; ADR 0018 later allowed operators to connect a model themselves.

NuExtract3 (4B, Apache 2.0) runs locally in llama.cpp, outside the application, and suggests values for fields the rules leave empty. Only values that stand on the page count. Results: `evaluation/language-model-*.json`.

**First check (2026-12-25): failed.** On 240 forms in 6 unseen layouts, 359 of 600 values were right and every type, but 37.3% of the suggestions were wrong where 10% was allowed. 205 of those 214 were the right person with the surname first.

**New trial,** approved by the project owner on 2026-12-25 before anything of it ran. One change, everything else stays:

- **The rule:** a suggested name is turned round if the page prints it in that order and a label before it says that the surname comes first ("Last Name" before "First Name", "Family Name" before "Given Name", "(Last, First, Middle)"). Another "name" label in between ends the earlier one. Without a label, or if labels disagree, the name stays. A surname of two words comes out wrong; the made-up names all have two words in total, so the trial can't show this.
- **Gate:** the 11 forms of `ml/datasets/layout_forms.py`, 5 copies each, 115 values. At least half right, at most 10% of the suggestions wrong. No setting changes afterwards.
- **Check, once, if the gate is passed:** the 6 forms of `ml/datasets/trial_forms.py`, 20 copies each, 260 values. All three marks are needed: at least 130 right; at most 10% of the suggestions wrong; at most 10% wrong on at least 5 of the 6 forms taken alone.
- **How values count:** a value suggested for a field the form doesn't have is wrong. The service requested isn't counted. A form without suggestions counts as rarely wrong. The dates on EOIR-42B (under the judge's signature) and DS-5504 (handwritten) are left out. Type, each form, the result without the rule and the rules alone are reported only.
- **If gate or check fails, the work with NuExtract3 ends.**

**Gate (2026-12-25): passed.** 87 of 115 right, 8 of 95 suggestions wrong (8.4%). The name rule changed nothing on these forms.

**Check (2026-12-25): failed, on two of three marks.**

| Mark | Result | |
|---|---|---|
| At least 130 of 260 right | 231 (the rules alone: 16) | passed |
| At most 10% of the suggestions wrong | 43 of 274 (15.7%) | **failed** |
| At most 10% wrong on 5 of the 6 forms | 2 forms: DS-1843 and DS-6546, with none wrong | **failed** |

- Without the name rule, 208 are right and 24.1% wrong. The rule turned 30 names right and 7 wrong: on EOIR-42B a name with a comma stands twice, one below the other, and the rule read across both.
- The other wrong ones: 14 times the form's edition ("04-2025") as application number on DS-5504, 16 dates and names on USPP 130-A, and 6 names on NPS 10-930, some with a neighbouring name or company attached.
- The type was right for all 120.
