# ADR 0016: The public demo is a recording in static files

- **Status:** accepted and [published](https://huggingface.co/spaces/stefanlojka/aurora) (2026-12-17)
- **Related:** [ADR 0007](0007-human-review-and-confidence-routing.md) (what a reviewer decides), [testing](../05-testing-quality.md#implementation-notes)

## Context

People should be able to try AURORA without installing it, on [Hugging Face](https://huggingface.co). The project owner decided on 2026-12-17 that the demo must be free and use the sample documents only.

AURORA needs PostgreSQL, object storage, three workers and an API. On Hugging Face, hosting with a server (a Docker Space) needs a paid plan; a static Space is free. A public server would also need protection against abuse, and somebody could upload a real document to it.

## Decision

1. **The demo is AURORA's own web app with recorded answers.** `frontend/web-app/demo` builds the same pages into static files. The app reaches the server in one place (`src/api/client.ts`, through `fetch`), and the demo answers there, in the browser. No page was changed for it.
2. **What AURORA found in the documents is recorded, not written by hand.** `make demo-record` starts a disposable stack, uploads the eleven samples and saves the API's answers and the page pictures. Then it changes each sample to every other type, as a reviewer would, and saves the fields that gives (since 2026-12-23, [design](../architecture/fields-after-a-type-change.md)). The recording script refuses a stack that holds anything but the untouched samples (compared by SHA-256), so nobody's documents can end up in the public demo.
3. **What the visitor decides is handled in the browser.** `demo/server.ts` follows `backend/app/workflows/review.py`, and `demo/rules.ts` the checks a reviewer's values must pass. It is kept in memory: nothing is sent or stored, and loading the page again starts over.
4. **The two copies of the rules are tied together** by `demo/rules-cases.json`: a Python test runs the cases against the server's code, a browser test against the demo's. Another test fails when the rule set, the result schema or the samples change without a new recording.
5. **The demo says what it is:** a bar on every page and the opening text say that the results are recorded, the documents synthetic, and what isn't shown.

## Alternatives considered

- **The whole stack in one Docker Space:** the most real, but it costs money, loses its data at each restart, and puts an upload form on the internet.
- **A small Gradio app around the classifier and the extractor:** it would show the model and not AURORA's point: the review, the checks and the audit trail. Its free hosting is limited too.
- **A video:** nothing to try.

## Consequences

- No server to run, pay for, patch or watch.
- **Visitors can't try their own documents.** That needs an installation.
- **A second copy of the review rules** has to be kept up. The shared cases cover the typed values and the validation rules. The other answers were compared with the real API by making the same decisions on both, on 2026-12-17 and, with changed types, on 2026-12-23: 29 steps on five samples gave the same answers, apart from the order of some lists and an internal model id in the approved result. No automatic test repeats that comparison. The recorder checks that every sample is as at first after its type was changed and changed back.
- **Simplified:** the search only finds the typed letters, without other forms of a word. Events carry no request id.
- **Left out:** the sign-in, administration, uploads, reprocessing, and everything behind the API.
- **Publishing is done by hand:** `npm run build:demo` in `frontend/web-app`, then upload the contents of `dist-demo` to the Space.
- After a new model or new extraction rules, the demo keeps showing the old, dated recording until somebody records and publishes again.
