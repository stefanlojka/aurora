# Plan: rules for totals, written from receipts

**Status: approved by the product owner (2026-12-22), step 1 is next.** Written on 2026-12-22, before any receipt was opened.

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

## What it won't show

- **Receipts aren't invoices.** They are short, come from shops and are paid on the spot. Whether the rules help on invoices in many layouts stays unmeasured. FATURA and VRDU can only show that they do no harm.
- **DocILE's test documents aren't used for this.** They have been measured twice. A third time would need its own decision.
- **No Swedish receipts.** Swedish amounts are covered by invented examples only.
