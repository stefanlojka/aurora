# Plan: rules for totals, written from receipts

**Status: the check fails (2026-12-22, [result](#check-2026-12-22-fails)). The rules are not shipped.** The plan was approved by the product owner and written on 2026-12-22, before any receipt was opened. A [second attempt](#second-attempt-approved-2026-12-22) is under way.

## Why

On real invoices, a total can be wrong without a warning. [DocILE](external-docile.md) showed that, but its terms leave open whether rules written from its documents may be published under AURORA's MIT license. So the rules are written from documents whose license settles that.

## The data

[SROIE](https://rrc.cvc.uab.es/?ch=13) (ICDAR 2019 competition on scanned receipts): scanned shop receipts, mostly English, each labelled with shop, date, address and total.

- **License:** CC BY 4.0, stated on the [official downloads page](https://rrc.cvc.uab.es/?ch=13&com=downloads) (read 2026-12-22). Commercial use and adapted works are allowed, with credit. Rules and models made with it can be published.
- **Training:** 626 receipts in the organizers' folder (the page says 600), some of them in several copies. **Test:** 347 receipts for the same fields. The test receipts aren't downloaded until step 5.
- **Handling:** as every source in [ADR 0011](../adr/0011-external-data-sources.md): pinned by SHA-256, git-ignored in `data/external/sroie/`, counts only in the repository. The organizers blurred some sensitive fields; no receipt text is quoted anyway.

## Who writes the rules

The assistant that works on AURORA has seen DocILE's training documents and can't forget them. So the work is divided:

- **This assistant** builds the reading, the splits and the counting, and runs the check. It proposes no rules and gives no hints about them.
- **A fresh assistant** without this conversation writes the rules. It works in a separate copy of the project without the git history and without `external-docile*`, `ml/datasets/docile.py`, `ml/evaluation/docile_eval.py`, `scripts/evaluate_docile.py`, the DocILE tests, and the passages about them in other documents. It gets the development receipts, AURORA's reading of them, the counting script and this plan without this section and the one above it.
- **Every rule needs its evidence:** the number of development receipts it corrects or flags, and the number it harms. A rule without a receipt behind it is dropped.

Both assistants are the same kind of model, so similar ideas may come up again. What counts is that each rule follows from receipts anyone may use.

## How it is measured, fixed now

- **Reading:** the production OCR on the images, as for an upload. SROIE's own transcripts aren't used.
- **Fields:** `total_amount` only, with the type given as invoice. AURORA has no type for receipts.
- **Right value:** the labelled total, if it is one unambiguous amount with two decimals. Other labels are left out and counted.
- **Rounded totals:** some shops round to the nearest coin, and a receipt may show both amounts. The labelled one is right. A value at most 0.05 away counts as wrong and is also reported on its own.
- **Outcomes:** right, right with a flag, wrong without a flag, wrong with a flag, missing, at the field threshold of 0.475.
- **Splits:** the training receipts are divided by shop into a development and a check half, by a hash of the shop's name without case, spaces, punctuation and registration numbers. Copies of the same image go to one half. No shop is in both.
- **Chains:** a few shops may have many receipts. The result is also given with every shop counting the same.

## Steps

1. **Read and count** the development half with today's rules. **Stop here** if fewer than 15 totals are wrong without a flag: then receipts don't show the problem, and there is nothing to write rules from.
2. **Write the rules** (`rules-1.24.0`, by the fresh assistant) on the development half only. The extractor's tests, including those for Swedish amounts, must pass.
3. **Check once** on the check half, today's rules and the new ones on the same reading. All must hold:
   - Wrong without a flag: at most a third of today's, and at most 5% of the labelled totals.
   - Right, flagged or not: at least as many as today.
   - At most 10% of the totals that are right without a flag today get one or are no longer read.
   - Synthetic training and validation, FATURA's training sample and VRDU's development invoices: no more wrong without a flag than today, and at most 1% fewer right.

   If one fails, the rules aren't shipped and the check half is used up.
4. **Package** model 1.1.22, the same classifier with the new rules, through every gate, with its review load.
5. **Measure once** on the 347 test receipts, and record it whatever it shows. If more totals are wrong without a flag than with today's rules, the model isn't released.

The limits aren't changed after step 1. The numbers 1.1.21 and `rules-1.23.0` belong to a withdrawn attempt and stay unused.

Committing, pushing and upgrading the deployment are asked for separately.

## Development half (2026-12-22)

277 receipts from 111 shops, all with a labelled total. The new rules (`rules-1.24.0`) read the total line by line: which total a line is, which amount belongs to it, and whether the payment confirms it. A fresh assistant wrote them as described above.

| | Right | Right, flagged | Wrong without a flag | Wrong, flagged | Missing |
|---|---|---|---|---|---|
| Rules 1.22.0 | 92 | 6 | **81** | 24 | 74 |
| Rules 1.24.0 | 169 | 18 | **9** | 30 | 51 |

The assistant divided the development shops further and estimated 3.4% wrong without a flag on shops it hadn't looked at, with an even chance of meeting the limits.

**No harm on other invoices:** wrong without a flag 3 → 0 on synthetic training and validation, 3 → 1 on FATURA's training sample and 0 → 0 on VRDU's development invoices, with 2, 2 and 1 more right.

## Check (2026-12-22): fails

On the 349 check receipts from 106 other shops, 346 with a clear total ([counts](receipt-totals.json)):

| | Right | Right, flagged | Wrong without a flag | Wrong, flagged | Missing |
|---|---|---|---|---|---|
| Rules 1.22.0 | 110 | 4 | **145** | 19 | 68 |
| Rules 1.24.0 | 216 | 30 | **25** | 25 | 50 |

| Limit | Result | |
|---|---|---|
| Wrong without a flag: at most a third of today's | 25 of 145 (17%) | holds |
| Wrong without a flag: at most 5% of the labelled totals | 25 of 346 (7.2%) | **fails** |
| Right: at least as many | 114 → 246 | holds |
| At most 10% newly flagged or not read | 5 of 110 (4.5%) | holds |

The rules help on shops they have never seen: more than twice as many totals are right, and a sixth as many are wrong without a flag. But the limit was fixed beforehand, so they aren't shipped. The check half is used up. With every shop counting the same, 8.8% are wrong without a flag (31.0% before).

The code runs `rules-1.22.0`. The 347 test receipts haven't been downloaded.

## Second attempt (approved 2026-12-22)

Written and approved by the product owner on 2026-12-22, after the check above and before anyone looked at a check receipt. Only counts of that half are known.

**What changes.** The rules may now be developed on all 626 training receipts. The one new check uses the 347 test receipts, which nobody has opened. They were meant for step 5, so no measurement on untouched receipts follows it.

**Why a rehearsal.** The first estimate for unseen shops was 3.4% wrong without a flag, and the check gave 7.2%. Half of that estimate came from shops whose receipts led to changes afterwards. This time the rules are frozen before they are rehearsed.

1. **Divide the used check half by shop** into two parts, by a hash of the shop's name, copies of an image together. The assistant that wrote the rules opens the first part and never the second. It still sees no DocILE, no git history and none of the other assistant's findings.
2. **Improve the first rules** (kept outside the repository) on the development half and the first part. Every rule needs its receipts, as before. The version stays `rules-1.24.0`, which was never released.
3. **Rehearse once** on the second part with frozen rules. All limits below must hold there. Its share of wrong totals without a flag must be at most 4%, not 5%, because the check may turn out worse again. If one fails, the test receipts stay closed and the product owner decides.
4. **Get the test receipts.** The images are in the organizers' public folder; their labels need a sign-in, so the product owner downloads them. **Only shops that aren't among the 626 count,** found by name as in the splits above. If fewer than 100 receipts or 30 shops remain, the check isn't run. That is counted from the shop labels alone, before a receipt is read.
5. **Check once,** with the limits of step 3 above, unchanged:
   - Wrong without a flag: at most a third of today's, and at most 5% of the labelled totals.
   - Right, flagged or not: at least as many as today.
   - At most 10% of the totals that are right without a flag today get one or are no longer read.
   - Synthetic training and validation, FATURA's training sample and VRDU's development invoices: no more wrong without a flag than today, and at most 1% fewer right.

   All 347 are also counted, for information only.
6. **If it passes,** model 1.1.22 is packaged through every gate and the result is published as it is. **If it fails, there is no third attempt on SROIE:** no unseen receipts are left.

**Chance.** How many receipts will count isn't known yet. With 150, the 5% limit allows 7 wrong totals, so one or two decide. Passing shows that the rules are good enough on receipts, not that exactly this share is wrong.

## What it won't show

- **Receipts aren't invoices.** They are short, come from shops and are paid on the spot. Whether the rules help on invoices in many layouts stays unmeasured. FATURA and VRDU can only show that they do no harm.
- **DocILE's test documents aren't used for this.** They have been measured twice. A third time would need its own decision.
- **No Swedish receipts.** Swedish amounts are covered by invented examples only.
