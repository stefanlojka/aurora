# AURORA in brief

AURORA reads incoming documents, recognises their type, extracts their fields and checks them. It asks a person whenever it isn't sure, and passes only approved data on to other systems. Every value can be traced to its page, the model version that found it and the person who approved it.

The point of the project is the part around the model: when a prediction may be trusted, how work stays safe when something fails, and who decided what. The models are deliberately simple.

| Page | Contents |
|---|---|
| [Architecture](architecture.md) | Components, processing, principles |
| [Decisions](decisions.md) | Why it is built this way (ADR 0001 to 0018) |
| [AI and ML](ai-ml.md) | Models, rules, data, results, what failed |
| [Security](security.md) | Access, audit, data protection, threats |
| [API](api.md) | Sign-in, permissions, errors, integration |
| [Operations](operations.md) | Running, alerts, backup, retention, limits |
| [Testing](testing.md) | Test layers, CI, dependencies |
| [Trial plan](trial-plan.md) | Draft for a trial with a real office |
| [To do](todo.md) | Open items only |

`evaluation/` holds the measured results that tests, CI or one-time checks read. Longer plans, reports and the results of replaced models were removed on 2026-12-25. They are in the git history up to commit `9d8b03b`.

## Requirements

A fictional public-sector organisation receives applications, invoices, contracts, medical certificates and letters. AURORA must:

- take PDF, PNG, JPEG and TIFF files, check them by content, and show their status and history;
- read, classify, extract and validate them asynchronously, with page references;
- send uncertain or invalid results to a person, who confirms, corrects or rejects, with every step audited;
- publish approved results through an authenticated API, limited by role and access group;
- handle unsupported files, duplicate jobs, failures and low confidence explicitly;
- use only synthetic or suitably licensed data.

All of this is built. Not built: semantic search, question answering, Kubernetes, multi-tenancy.

**Roles:** administrator, reviewer, reader, integration client.

**Document types:** invoice, contract, application, medical certificate, correspondence. A reviewer can also choose receipt. Fields per type are in `backend/app/workflows/schemas.py`.

**Every document needs a person's approval** unless `AURORA_AUTO_APPROVE_STRAIGHT_THROUGH` is turned on (off by default).

## What isn't shown

- Nothing shows how AURORA does on the documents of an actual office. On the real invoices tried, most go to review, and a few skipped it with a wrong value.
- Extraction is rules. They fit the wording and layouts they were written for.
- Some wrong values carry no flag ([results](ai-ml.md#results)).
- It runs on one host, and no load test of the whole pipeline has been run.
