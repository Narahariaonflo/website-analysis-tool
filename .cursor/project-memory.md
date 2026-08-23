# ORCA project memory

Durable context for coding agents. Not a substitute for `docs/`. Do not duplicate `AGENTS.md` rules here.

Read this file when the work depends on runtime, crawl budgets, Docker, or recent scan bugs. Update it when those facts change.

Agent instructions/rules: `AGENTS.md` only. This file: decisions, state, history, constraints.

## Product invariants

- Read-only website health analyst. Findings are deterministic, not LLM-generated. `AssistiveNarrativeService` uses `llm=None` unless a valid `LlmAssistPort` is injected for summaries of already-ranked findings.
- Not in MVP: Git/PRs/patches/deploys, authenticated targets, a11y/security certification, raw evidence zips.
- Omitted `max_pages` = auto: `min(eligible, PAGE_ANALYSIS_BATCH_SIZE)` (default 20). Never default omitted to `1` or to standard `MAX_PAGES` (10). UI: empty field, omit JSON key.
- `max_pages` / `max_depth` are not “two HTTP calls.” Planning HTML-fetches same-origin hrefs up to `MAX_DISCOVERED_URLS` (200), excluding skipped non-document URLs. Playwright loads the asset graph per **planned** page. Broken-link HEAD probes scale with hrefs on scanned HTML pages (`http_probes` 250).

## Architecture decisions

- Clean Architecture + DI. Domain free of FastAPI, Playwright, Postgres, S3.
- `RUNTIME_ENVIRONMENT` `local`/`test`: API processes runs inline; SQLite + filesystem.
- Docker/staging/production: API **enqueues only**; dispatcher claims; `ThreadedJobLauncher` starts `RunScanWorker` on a daemon thread so the poll loop is not blocked; Postgres + S3/MinIO.
- Same-depth planning discovery uses `DiscoveryBatchProcessor` (`MAX_DISCOVERY_FETCHES_IN_FLIGHT`, default 8). Per-URL `discover` exceptions become empty links; siblings are kept. Event: `analysis_run.discovery_page_failed`.
- Non-document crawl candidates are skipped (`CandidateUrlSanitizer` + `NON_DOCUMENT_URL_EXTENSIONS` / `NON_DOCUMENT_QUERY_PARAMETERS`). Seed URL is not dropped by extension/query rules. Event: `analysis_run.candidate_skipped`. Target Policy still runs before remaining GETs.
- Persisted timestamps use `parse_iso_datetime` (1–6 fractional digits, `Z`). Unreadable lease fields become `lease=None`. Unreadable claim payloads are marked FAILED (`run payload unreadable`) without killing the dispatcher. Event: `dispatch.claim_payload_skipped`.
- Rejected: treating screenshot budget exhaustion as PARTIAL/FAILED (limitation; COMPLETED when otherwise successful).
- Rejected: dispatcher processing scans inline on the poll thread.

## Current state (2026-08-22)

- Local/Docker MVP path: submit → validate → plan → evidence → eight agents → HTML/Markdown.
- Compose: `orca-api` bind-mounts `./src` and `./config`. **Dispatcher does not bind-mount src** — pick up `src/` changes with `docker compose up -d --build dispatcher`.
- Dispatcher rebuilt ~2026-08-22: heartbeat is lease-column UPDATE only; `save_run` UPDATE does not overwrite `lease_*`. Fixes worker crash `ValidationError: run version conflict` when per-page coverage saves raced the heartbeat thread. Stuck inspect `fa406030-…` is not auto-repaired; submit a new inspect after deploy.
- Agent memory file: `.cursor/project-memory.md`. `.gitignore` ignores `.cursor/*` except this file.
- Fixture axe / mapping Lighthouse / unused LLM port remain.

## Completed recently

- Bounded crawl, eight agents, reports, UI, health/metrics, Postgres queue + leases, MinIO, retention, runtime CLI.
- Discovery batch processor for same-depth HTML fetches.
- Lease heartbeat vs coverage `save_run` race (Postgres + SQLite).
- Broken-link `CachedLinkCheck`: per-process memoize by normalized target URL so later pages reuse HEAD results (wave-1 races still duplicate). Dispatcher image must be rebuilt to pick this up.
- Unit coverage: `test_candidate_url_sanitizer.py`, planner skip CSS/ical, `test_analysis_run_record.py` (5-digit lease + drop garbage lease). SQLite “poisoned payload then claim next” test may still be thin vs the plan.

## Known issues / debugging

- **UI timeout vs long scans:** `home.js` waits `report_ready` for 930s (`RUN_TIMEOUT` 900 + nav 30). Dense 50-page scans (travismathew.com, sunburn.in) have taken 28–43 minutes and finished PARTIAL **after** the UI showed `Timed out waiting for analysis to finish.` Sanitizer reduces asset pages; HTML-heavy sites can still exceed 930s.
- **Worker crash (fixed in image 2026-08-22):** per-page `save_run` + heartbeat both incremented `version`. Heartbeat no longer bumps version; progress saves no longer write lease columns. API bind-mount is not enough — rebuild dispatcher.
- **Asset pages (mitigated):** `.css` / `.woff` / `?ical=1` used to consume `max_pages` and Playwright; now skipped at frontier/plan.
- Stale `orca-api` name conflicts block Compose. Postgres without `schema_migrations` needs a volume reset, not re-run of `0001`.
- Dockerfile line 1: `#` comments only.

## Still open (do not pretend done)

- Production axe-core, Lighthouse CLI, real `LlmAssistPort`.
- Kubernetes Job API launcher.
- M24 cost/release validation.
- Normalized DOC-08 Postgres schema (runs are still a JSON blob).
- UI poll vs multi-tens-of-minutes scans (not changed).

## Runtime knobs (ops)

- `RUN_TIMEOUT_SECONDS` 900. UI: `data-poll-timeout-seconds`.
- Heartbeat lease for full processing (~half of `lease_seconds`, default 300).
- Dispatcher: `BROWSER_LAUNCH_ARGS=--disable-dev-shm-usage,--no-sandbox`, `shm_size: 1gb`.
- Image: `.[production,browser]`, Playwright Chromium, `PLAYWRIGHT_BROWSERS_PATH=/ms-playwright`, `USER 10001`.
