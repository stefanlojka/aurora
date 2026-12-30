---
title: AURORA
emoji: 📄
colorFrom: blue
colorTo: indigo
sdk: static
pinned: false
license: mit
short_description: Document AI with human review, on sample documents
---

# AURORA demo

AURORA reads documents, recognises their type, extracts the values, checks them, and asks a person about anything it isn't sure of. Here you are that person: take the one-minute tour, or look around yourself. Correct an invalid IBAN, enter the supplier's name that a poor scan hides, approve the invoice, tell AURORA that a document is a receipt, and see the audit trail and the data another system would receive.

- **The documents are synthetic.** AURORA processed these thirteen samples once; this page replays the recorded results in AURORA's own web interface.
- **The language model's suggestions are recorded too.** In AURORA, connecting one is optional and off by default, and you choose it: a local model on your own computer or one from a provider, as long as it has the common "chat completions" interface. Claude from Anthropic was used only to record this demo. A model may only suggest: a value must stand on the page, and a person decides about each.
- **There is no server.** You can't upload documents, and what you enter stays in your browser tab.
- **Not shown:** the sign-in, the OCR and inference workers, the database and the monitoring. The search is simpler than AURORA's.

The full system, its documentation and its measurements: [github.com/stefanlojka/aurora](https://github.com/stefanlojka/aurora). The licences of the packages in this page are in `LICENSES.md`.
