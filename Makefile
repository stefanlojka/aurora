# AURORA developer and reviewer commands. Run `make help` for the list.
SHELL := /bin/bash
PY ?= .venv/bin/python
COMPOSE ?= docker compose

.DEFAULT_GOAL := help

help: ## List commands
	@grep -hE '^[a-z0-9-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

# ---------------------------------------------------------------- run the system
env: ## Create .env with freshly generated secrets (never overwrites)
	./scripts/init-env.sh

up: ## Build and start the full stack; waits until healthy (first run trains the bootstrap model)
	profile="$$(./scripts/language-model.sh)" && $(COMPOSE) $$profile up -d --build --wait --wait-timeout 600 --remove-orphans
	@./scripts/ca-certificate.sh
	@echo "Web UI:      https://localhost:8443  (a warning at first: see the runbook, HTTPS; demo users: see README; password: grep DEMO_PASSWORD .env)"
	@echo "API docs:    https://localhost:8443/api/v1/docs"
	@echo "Grafana:     http://localhost:3000   Prometheus: http://localhost:9090"
	@grep -q "^AURORA_BACKUP_PUBLIC_KEY=." .env || echo "Backups:     off; switch them on with: make backup-key"

down: ## Stop the stack (data volumes are kept)
	$(COMPOSE) --profile llm down

reset: ## Stop the stack and DELETE all local data volumes
	$(COMPOSE) --profile llm down -v

ps: ## Service status
	$(COMPOSE) ps

logs: ## Follow application logs (JSON)
	$(COMPOSE) logs -f --tail 50 api worker-ocr worker-inference worker-maintenance backup

demo: ## Upload all sample documents through the API (stack must be running)
	$(PY) scripts/demo_upload.py

backup-key: ## Create the key for encrypted backups; shows the private key once
	@./scripts/backup-key.sh

backup: ## Make an encrypted backup now, besides the daily one
	./scripts/backup.sh

watch-host: ## Check once that Docker, Prometheus and Grafana run; emails after two failures in a row (meant for cron, see the runbook)
	@./scripts/watch-host.sh

# ---------------------------------------------------------------- development
install: ## Create .venv with all Python extras (versions and checksums from constraints.txt) and install frontend packages
	python3.14 -m venv .venv && $(PY) scripts/install.py --editable dev
	cd frontend/web-app && npm ci

lock: ## Re-resolve both constraints files (exact version and checksums of every Python package) in python:3.14-slim; needs Docker
	./scripts/lock_dependencies.sh

infra: ## Start only PostgreSQL and MinIO (for local development and tests)
	$(COMPOSE) up -d --wait postgres minio
	@./scripts/ca-certificate.sh

# Files whose indentation width is checked by editorconfig-checker (Python is checked by ruff,
# which understands docstrings and continuation lines).
INDENT_CHECKED := frontend/web-app/src frontend/web-app/demo/*.ts frontend/web-app/demo/*.tsx frontend/web-app/e2e frontend/web-app/tests/*.ts frontend/web-app/*.ts \
	frontend/web-app/index.html scripts/*.sh infrastructure/docker

lint: ## Ruff, architecture boundaries, indentation (4 spaces, no tabs)
	.venv/bin/ruff check .
	.venv/bin/lint-imports
	.venv/bin/ec -disable-indent-size
	.venv/bin/ec $(INDENT_CHECKED)

test: ## Unit, ML and integration tests (needs `make infra`)
	AURORA_REQUIRE_INTEGRATION=1 .venv/bin/pytest -q

failure-test: ## Kill and freeze workers and stop services on a disposable second stack, and check the recovery (about 11 min)
	@rm -rf artifacts/failure-logs; trap './scripts/check-stack.sh stop' EXIT; \
	{ ./scripts/check-stack.sh start AURORA_STAGE_LEASE_SECONDS=15 AURORA_STUCK_RUN_MINUTES=1 && \
	$(PY) -m pytest tests/failures -v --durations 0; } || \
	{ ./scripts/check-stack.sh compose logs --timestamps > artifacts/failure-test.log; \
	echo "Service logs: artifacts/failure-logs (when each test failed), artifacts/failure-test.log (at the end)"; exit 1; }

e2e: ## Playwright browser tests against the running stack
	cd frontend/web-app && AURORA_DEMO_PASSWORD="$$(grep '^AURORA_DEMO_PASSWORD=' ../../.env | cut -d= -f2-)" npx playwright test

web-test: ## Browser tests of single screens against a simulated API (no stack needed)
	cd frontend/web-app && npm run typecheck && npm test

web-build: ## Typecheck and build the frontend
	cd frontend/web-app && npm run build

# With AURORA_LLM_API_KEY in .env, or another DEMO_LLM_URL, the language model's suggestions are recorded
# anew: about 20 requests with made-up documents. Without, the ones recorded before are kept. The key goes
# into the disposable stack's .env only, which is deleted at the end. DEMO_ONLY_NEW=1 asks only about samples
# that have no earlier answer.
DEMO_LLM_URL ?= $(shell grep -q '^AURORA_LLM_API_KEY=.' .env 2>/dev/null && echo https://api.anthropic.com/v1)
DEMO_LLM_MODEL ?= claude-opus-5-6
DEMO_LLM_EXTERNAL ?= true
demo-record: ## Record the samples' results for the public demo, on a disposable second stack
	@trap './scripts/check-stack.sh stop' EXIT; \
	if [ -z "$(DEMO_LLM_URL)" ]; then ./scripts/check-stack.sh start; else \
	./scripts/check-stack.sh start AURORA_LLM_URL=$(DEMO_LLM_URL) AURORA_LLM_MODEL=$(DEMO_LLM_MODEL) \
		AURORA_LLM_EXTERNAL=$(DEMO_LLM_EXTERNAL) 'AURORA_LLM_GROUPS=*' && \
	{ grep '^AURORA_LLM_API_KEY=.' .env >> artifacts/check-stack/.env || true; } && \
	./scripts/check-stack.sh compose --profile llm up --detach --wait worker-suggestions; fi && \
	./scripts/check-stack.sh script ca-certificate.sh && \
	$(PY) artifacts/check-stack/scripts/demo_upload.py --base-url https://localhost:18443 && \
	AURORA_DEMO_PASSWORD="$$(grep '^AURORA_DEMO_PASSWORD=' artifacts/check-stack/.env | tail -1 | cut -d= -f2-)" \
	$(PY) scripts/record_demo.py --base-url https://localhost:18443 --ca artifacts/check-stack/artifacts/internal-ca.pem $(if $(DEMO_ONLY_NEW),--only-new)

demo-site: ## Build the public demo into frontend/web-app/dist-demo and show it on http://localhost:4175
	cd frontend/web-app && npm run build:demo && npx vite preview -c vite.demo.config.ts --port 4175 --strictPort

# ---------------------------------------------------------------- ML
samples: ## Regenerate the deterministic sample documents in samples/
	$(PY) scripts/generate_samples.py

train: ## Train + evaluate the release model configuration (synthetic data only) into artifacts/models
	$(PY) -m ml.training.train_classifier --version 1.1.20 --template-set v2 --out artifacts/models

train-external: ## Train + evaluate model 1.2.1 on synthetic data plus CUAD's and FATURA's training splits; run fetch-data and external-ocr first
	$(PY) -m ml.training.train_classifier --version 1.2.1 --template-set v2 --external cuad,fatura --out artifacts/models

train-forms: ## Train + evaluate model 1.4.0 on synthetic data plus CUAD's, FATURA's and the filled forms' training splits (1.3.0 was trained on fewer application forms); run fetch-data, external-ocr and external-forms first
	$(PY) -m ml.training.train_classifier --version 1.4.0 --template-set v2 --external cuad,fatura,us-medical-forms,us-application-forms --out artifacts/models --report-dir docs/evaluation

train-letters: ## Train + evaluate model 1.6.0 on synthetic data plus the Swedish authorities' training letters; run fetch-data, external-ocr, external-forms, fetch-letters and external-letters-ocr (both splits) first
	$(PY) -m ml.training.train_classifier --version 1.6.0 --template-set v2 --external letters --out artifacts/models --report-dir docs/evaluation

ocr-eval: ## Measure OCR accuracy (CER/WER) and rewrite docs/evaluation/ocr-tesseract.*; needs the tesseract binary with English and Swedish data, takes several minutes
	$(PY) scripts/evaluate_ocr.py

fetch-data: ## Download and verify the pinned third-party datasets into data/external (git-ignored)
	$(PY) scripts/fetch_datasets.py cuad
	$(PY) scripts/fetch_datasets.py fatura
	$(PY) scripts/fetch_datasets.py vrdu

fetch-letters: ## Fetch Swedish authorities' consultation responses from regeringen.se into data/external/letters (git-ignored; about an hour at 1 request a second, resumes)
	$(PY) -I scripts/fetch_letters.py

# Reads files from third parties: without a network, and with nothing of the project but the code.
OCR_RUN = docker run --rm --network none --cap-drop ALL --security-opt no-new-privileges:true \
	-v "$(CURDIR)/ml:/src/ml:ro" -v "$(CURDIR)/scripts:/src/scripts:ro" \
	-v "$(CURDIR)/data/external:/src/data/external" -w /src

external-ocr: ## Read FATURA's test images and training sample with the production OCR (worker-ocr image); run fetch-data first
	$(COMPOSE) build worker-ocr
	$(OCR_RUN) \
		--entrypoint python aurora/worker-ocr:local -I scripts/ocr_external.py fatura --split test --split train

word-list: ## Rebuild ml/extraction/dictionary/words.txt.gz from the OCR's pinned English and Swedish dictionaries (worker-ocr image)
	$(COMPOSE) build worker-ocr
	docker run --rm --network none --cap-drop ALL --security-opt no-new-privileges:true \
		-v "$(CURDIR)/scripts:/src/scripts:ro" -v "$(CURDIR)/ml/extraction/dictionary:/out" -w /src \
		--entrypoint python aurora/worker-ocr:local -I scripts/build_word_list.py --out /out/words.txt.gz

external-vrdu-ocr: ## Read VRDU's development and test documents with the production OCR (worker-ocr image); run fetch-data first
	$(COMPOSE) build worker-ocr
	$(OCR_RUN) \
		--entrypoint python aurora/worker-ocr:local -I scripts/ocr_external.py vrdu --split test --split train

external-letters-ocr: ## Read the authorities' letters with the production OCR (worker-ocr image; SPLIT=train for the training letters); run fetch-letters first
	$(COMPOSE) build worker-ocr
	$(OCR_RUN) \
		--entrypoint python aurora/worker-ocr:local -I scripts/ocr_external.py letters --split $(or $(SPLIT),test)

external-docile-ocr: ## Read DocILE's 500 test invoices as an upload is read (worker-ocr image, WORKERS=4); DocILE's zip file comes on request (docs/ai-ml.md)
	$(COMPOSE) build worker-ocr
	$(OCR_RUN) \
		--entrypoint python aurora/worker-ocr:local -I scripts/ocr_external.py docile --workers $(or $(WORKERS),4)

external-docile-eval: ## Measure the production model 1.1.20 once on DocILE's test invoices (docs/evaluation/external-docile-1.1.20.*, counts only); run external-docile-ocr first
	$(PY) scripts/evaluate_docile.py

external-receipts-ocr: ## Read half of SROIE's training receipts with the production OCR (worker-ocr image, SPLIT=development or check; docs/ai-ml.md)
	$(COMPOSE) build worker-ocr
	$(OCR_RUN) \
		--entrypoint python aurora/worker-ocr:local -I scripts/ocr_external.py sroie --split $(or $(SPLIT),development) --workers $(or $(WORKERS),4)

external-registration-ocr: ## Read 450 of VRDU's real registration forms with the production OCR (worker-ocr image, WORKERS=4), only to measure the OCR once (docs/ai-ml.md)
	$(COMPOSE) build worker-ocr
	$(OCR_RUN) \
		--entrypoint python aurora/worker-ocr:local -I scripts/ocr_external.py vrdu-registration --workers $(or $(WORKERS),4)

external-registration-eval: ## Compare that reading with VRDU's labelled values and rewrite docs/evaluation/ocr-real-scans.json (counts only); run external-registration-ocr first
	$(PY) scripts/evaluate_ocr_real.py

language-model-try: ## Ask the local language model about one copy of each training form (SETTING=named-described; ADR 0017), about 5 minutes; needs external-forms and the pinned files in data/models
	$(PY) scripts/evaluate_language_model.py try --setting $(or $(SETTING),named-described)

llm-check: ## Ask the language model connected in .env about made-up documents and count right and wrong types and values (COPIES=2 of each layout)
	$(PY) scripts/check_language_model.py --copies $(or $(COPIES),2)

hidden-layers: ## Compare the hidden text of scans with our own reading, on training documents (docs/evaluation/scans-with-text-layer.json); run fetch-data and fetch-letters first, takes about 10 minutes
	$(COMPOSE) build worker-ocr
	$(OCR_RUN) \
		--entrypoint python aurora/worker-ocr:local -I scripts/evaluate_hidden_layers.py read --workers $(or $(WORKERS),4)
	$(PY) scripts/evaluate_hidden_layers.py compare

external-vrdu-reserve-ocr: ## Read VRDU's 182 reserve documents with the production OCR (worker-ocr image), only to measure them once (docs/ai-ml.md)
	$(COMPOSE) build worker-ocr
	$(OCR_RUN) \
		--entrypoint python aurora/worker-ocr:local -I scripts/ocr_external.py vrdu --split reserve

external-forms: ## Fill the pinned US federal forms (downloaded by hand into data/external/forms) and read them with the production OCR (worker-ocr image)
	$(PY) scripts/build_forms.py
	$(COMPOSE) build worker-ocr
	for set in us-medical-forms us-application-forms; do \
		$(OCR_RUN) \
			--entrypoint python aurora/worker-ocr:local -I scripts/ocr_external.py $$set --split test --split train --split validation || exit 1; \
	done

layout-forms: ## Fill the 11 forms that are training data for a layout-aware extractor only (docs/ai-ml.md; downloaded by hand into data/external/forms) and read them with the production OCR (worker-ocr image)
	$(PY) scripts/build_forms.py us-medical-forms-layout us-application-forms-layout
	$(COMPOSE) build worker-ocr
	for set in us-medical-forms-layout us-application-forms-layout; do \
		$(OCR_RUN) \
			--entrypoint python aurora/worker-ocr:local -I scripts/ocr_external.py $$set --split train || exit 1; \
	done

trial-forms: ## Fill the 6 forms of the language model's new trial (docs/ai-ml.md; downloaded by hand into data/external/forms) and read them with the production OCR (worker-ocr image), about 7 minutes
	$(PY) scripts/build_forms.py us-medical-forms-trial us-application-forms-trial
	$(COMPOSE) build worker-ocr
	for set in us-medical-forms-trial us-application-forms-trial; do \
		$(OCR_RUN) \
			--entrypoint python aurora/worker-ocr:local -I scripts/ocr_external.py $$set --split trial || exit 1; \
	done

external-eval: ## Evaluate the 1.1.7 package on the test splits of CUAD, FATURA and the filled forms and write docs/evaluation/external-*-1.1.7.*; run fetch-data, external-ocr, external-forms and train first
	$(PY) scripts/evaluate_external.py cuad
	$(PY) scripts/evaluate_external.py fatura
	$(PY) scripts/evaluate_external.py us-medical-forms
	$(PY) scripts/evaluate_external.py us-application-forms

external-letters-eval: ## Measure the production model 1.1.19 once on the authorities' test letters (docs/evaluation/external-letters-1.1.19.*); run external-letters-ocr first
	$(PY) scripts/evaluate_external.py letters --model-dir artifacts/models/document-classifier/1.1.19

external-vrdu-eval: ## Measure 1.1.4 on VRDU's test split and rewrite docs/evaluation/external-vrdu-1.1.4.*; run fetch-data and external-vrdu-ocr first, and keep the 1.1.4 package (it can't be rebuilt from the current code)
	$(PY) scripts/evaluate_vrdu.py

external-vrdu-reserve-eval: ## Measure 1.1.15 and 1.2.1's type on VRDU's reserve, once, and write docs/evaluation/external-vrdu-reserve.*; run external-vrdu-reserve-ocr first
	$(PY) scripts/evaluate_vrdu.py --report external-vrdu-reserve

evaluation-check: train ## Verify docs/evaluation is reproduced by the current code
	$(PY) scripts/check_evaluation.py artifacts/models/document-classifier/1.1.20 docs/evaluation/document-classifier-1.1.20.json
	$(PY) scripts/measure_reviews.py artifacts/models/document-classifier/1.1.20 --check

review-load: ## Measure which documents are flagged for review and why, and rewrite docs/evaluation/review-load-1.1.20.*; run train first
	$(PY) scripts/measure_reviews.py artifacts/models/document-classifier/1.1.20

model-release: ## Build the release archive of the third-party-trained package into artifacts/releases (after evaluation-check-external)
	$(PY) scripts/build_model_release.py artifacts/models/document-classifier/1.2.1

fetch-model: ## Download a pinned pretrained package into artifacts/models (none is published since 2026-12-20, see ADR 0006)
	$(PY) scripts/fetch_model.py $(VERSION)

evaluation-check-external: train-external ## Verify the published 1.2.1 evidence is reproduced (needs the third-party data; not run in CI)
	$(PY) scripts/check_evaluation.py artifacts/models/document-classifier/1.2.1 docs/evaluation/document-classifier-1.2.1.json

.PHONY: llm-check language-model-try trial-forms help env up down reset ps logs demo backup backup-key watch-host install lock infra lint test failure-test e2e web-test web-build demo-record demo-site samples train train-external train-forms train-letters evaluation-check review-load evaluation-check-external model-release fetch-model ocr-eval fetch-data external-ocr word-list external-vrdu-ocr external-forms layout-forms external-eval external-letters-ocr external-letters-eval external-vrdu-eval external-docile-ocr external-docile-eval external-receipts-ocr external-registration-ocr external-registration-eval hidden-layers external-vrdu-reserve-ocr external-vrdu-reserve-eval
