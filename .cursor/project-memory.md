# ORCA project memory

Durable context for coding agents. Not a substitute for `docs/`. Do not duplicate `AGENTS.md` rules here.

Read this file when the work depends on runtime, crawl budgets, Docker, or recent scan bugs. Update it when those facts change.

Agent instructions/rules: `AGENTS.md` only. This file: decisions, state, history, constraints.

## Product invariants

- Read-only website health analyst. Findings are deterministic, not LLM-generated. `AssistiveNarrativeService` uses `llm=None` unless a valid `LlmAssistPort` is injected for summaries of already-ranked findings.
- Not in MVP: Git/PRs/patches/deploys, authenticated targets, a11y/security certification, raw evidence zips.
- Omitted `max_pages` = auto: `min(eligible, MAX_PAGES_CEILING)` (default 100). Inspection runs in persisted batches of `PAGE_ANALYSIS_BATCH_SIZE` (20) with `MAX_PARALLEL_PAGES_PER_RUN` (2) isolated Playwright contexts. Never default omitted to `1` or to standard `MAX_PAGES` (10). UI: empty field, omit JSON key.
- `RUN_TIMEOUT_SECONDS` (900) is per inspection batch. `WEBSITE_RUN_TIMEOUT_SECONDS` (3600) is the whole site. Operator UI polls until a terminal state.

## Architecture decisions

- Binding target architecture: `tasks/intended-architecture.md` (Approved 2026-09-17). Original HLD is historical; it must not override this file for decisions explicitly changed there. Future architecture: propose → document → approve → implement. Delivery: lock → docs → gap matrix → report layer → browser/runtime → real tools → DOC-08 → adaptive concurrency later.

- Clean Architecture + DI. Domain free of FastAPI, Playwright, Postgres, S3.
- `RUNTIME_ENVIRONMENT` `local`/`test`: API processes runs inline; SQLite + filesystem.
- Docker/staging/production: API **enqueues only**; dispatcher claims; `ThreadedJobLauncher` starts `RunScanWorker` on a daemon thread so the poll loop is not blocked; Postgres + S3/MinIO.
- Same-depth planning discovery uses `DiscoveryBatchProcessor` (`MAX_DISCOVERY_FETCHES_IN_FLIGHT`, default 8). Per-URL `discover` exceptions become empty links; siblings are kept. Event: `analysis_run.discovery_page_failed`.
- Non-document crawl candidates are skipped (`CandidateUrlSanitizer` + `NON_DOCUMENT_URL_EXTENSIONS` / `NON_DOCUMENT_QUERY_PARAMETERS`). Seed URL is not dropped by extension/query rules. Event: `analysis_run.candidate_skipped`. Target Policy still runs before remaining GETs.
- Persisted timestamps use `parse_iso_datetime` (1–6 fractional digits, `Z`). Unreadable lease fields become `lease=None`. Unreadable claim payloads are marked FAILED (`run payload unreadable`) without killing the dispatcher. Event: `dispatch.claim_payload_skipped`.
- Rejected: treating screenshot budget exhaustion as PARTIAL/FAILED (limitation; COMPLETED when otherwise successful).
- Rejected: dispatcher processing scans inline on the poll thread.
- SSRF connect-time enforcement (2026-12-31): all outbound target traffic goes through `ConnectionGuard` (evaluate, then dial the approved IP). urllib uses `SafeHttpOpener`; Chromium uses the in-process `EgressProxy` with bypass `<-loopback>` (without it Chromium skips the proxy for loopback and 169.254/16). WebRTC needs `--force-webrtc-ip-handling-policy=disable_non_proxied_udp` (the similarly named `--webrtc-ip-handling-policy` did not stop UDP). Wire new adapters through `bootstrap/outbound_network.py`; never call `urlopen` on a target URL. Rejected: `page.route` interception (does not see redirect hops or pin DNS). Behaviour: `docs/11_Guardrails.md` §3.1.
- Cloud agent VMs answer public DNS from `198.18.0.0/15`, which policy correctly denies; live checks there need a test-only override.

- Step 4 report layer (2026-09-22): `decide_terminal_outcome` owns COMPLETED vs PARTIAL. `pages_scanned < pages_planned` is not PARTIAL. Ceilings/PSI/screenshots informational. Artifacts use `report_state`, never RENDERING.

## Current state (2026-12-16)

- Local/Docker MVP path: submit → validate → plan → **20-page persisted batches** (parallel page capture=2) → eight agents per batch → final fingerprint merge → HTML/Markdown.
- Site ceiling `MAX_PAGES_CEILING=100`. Do not raise one job to 100 pages.
- Compose: `orca-api` bind-mounts `./src` and `./config`. **Dispatcher does not bind-mount src** — pick up `src/` changes with `docker compose up -d --build dispatcher`.
- **Step 5 complete (2026-12-16): source, tests (294 passed, 3 live skips, 9 acceptance) and Docker runtime verified.** Image `a1311dfcd47e` (pre-fix `b8f90de18b13`). Defect A: adapter state was process-global with loop-flip `_sessions.clear()` => concurrent run threads orphaned each other's Chromium (2 runs => 14 browsers, 6.7 GB, 1023 PIDs). Defect B: after lease reclaim a 2nd worker ran the same `run_id` in the same process; `run_id`-keyed slots were replaced/closed cross-thread => 4 Chromium + 4 drivers orphaned. Final design: `RunSlotRegistry` keyed `(run_id, event loop)` in `playwright_session.py`; each worker closes only its own slot; context cap per worker slot; no stale-slot replacement; `browser_session.abandoned_loop_slot` warning when a loop closes without `close_run` (that Chromium is unreachable cross-loop). Added logs: `scan_worker.heartbeat_ok/exited/rejected/failed`, `scan_worker.finished/failed`, `analysis_run.batch_started/finished/interrupted`. Sequential runs `7ba90902` and `7b364aff` (25 pages, 2 batches): one stable main PID each, peak ~9-10 procs / ~1.5 GB Chromium, 0 Chromium + 0 drivers after each. Unresolved/out of scope: cause of the one-off 14-min first-page stall (unproven, did not recur; use new logs if it returns); duplicate-run prevention and lease semantics unchanged; kill/restart test not run. Pitfalls: `docker stop` the dispatcher if Chromium count climbs (container limit 7.59 GiB); dispatcher reclaims interrupted runs on restart; `max_active_runs_global`=10 in one process, so worst case is ~10 browsers; `close_run` teardown errors are logged via `stop_session`, not raised.- Step 5 re-verified (2026-12-31): dispatcher needs an init reaper (compose `init: true`), else Python PID 1 collects Chromium zombies. Never release the run's browser while page tasks are live: `run_bounded_until_failure` settles them first (no cancel: cancelling `async_playwright().start()` leaks its driver). Count zombies and drivers, not only Chromium mains. K8s reaping unverified.
- Dispatcher image `ai-website-reliability-engineer-dispatcher:latest` (Dockerfile `COPY src`). Step 5 baked in: `close_browser` only in run `finally`; `retry_async_operation`; per-run context semaphore. Heartbeat is lease-column UPDATE only; `save_run` does not overwrite `lease_*` (fix from 2026-08-22).
- Live agent-task progress: `run.summary.agent_task_progress`. Site-wide `agent_tasks_planned` = pages × enabled agents. Completed/failed/skipped increment per terminal `AgentResult` (not `pages_scanned × agents`). Current-batch fields are separate; overall counters do not reset at batch boundaries. Persist via `save_run` payload only; heartbeat stays lease-column UPDATE.
- Agent memory file: `.cursor/project-memory.md`. `.gitignore` ignores `.cursor/*` except this file.
- axe-core 4.14.1 runs in page capture (`AxeCoreScanner`, CDP isolated world, `docs/11_Guardrails.md` §3.3). Fixture Lighthouse / unused LLM / JSON blob: **gaps**, not architecture complete.
- robots/sitemap (step 6, first item; `docs/11_Guardrails.md` §3.2): sitemap URLs are depth-1 leaves passed to `build_queue`, NOT discovery children — as children they trip material `MAX_DISCOVERED_URLS_REACHED` (PARTIAL) and add one planning GET per URL. Unreachable robots ⇒ seed only + PARTIAL; disallowed seed ⇒ FAILED. `urllib.robotparser` rejected (no wildcards, first-match). Not robots-checked: redirects, link checks, probes.
- Hostile crawl inputs: keep expat namespace processing OFF (URI copied into every name); robots stores only our group + `*`, deduped, capped; sitemap queue capped at admission; rules are matched against planned AND as-written URL (not by changing `normalize_url`). Planning has its own `PLANNING_TIMEOUT_SECONDS` (`Deadline.call` abandons blocking fetches; `WEBSITE_RUN_TIMEOUT_SECONDS` still starts after planning, lease semantics untouched). Browser hrefs go through `domain/services/link_resolution.py`; malformed ones never reach link check (`urlsplit().port` would crash the agent). Every HTTP fetch (HTML, header probe, link check, robots, sitemap) runs under one `ConnectionDeadline` covering DNS, connects and reads; pass `deadline.evaluate`, never `target_policy.evaluate`, inside it. Planning passes its `Deadline` down as `caller_budget` (`ports/outbound/time_budget.py`); planner DNS goes through `PlanningDnsResolver` (cached per pass, advisory only). A cut fetch returns empty/errors, so check `expired()` to keep `PLANNING_TIMEOUT`. Link check: HEAD capped at 70% of the shared budget, else a silent HEAD starves the confirming GET. Agents calling a fetch adapter must catch `OutboundOperationError` and keep findings already computed (coordinator's `AGENT_EXCEPTION` drops them all). Open: validation-stage DNS is unbounded; `getaddrinfo` threads cannot be killed.
- Playwright capture: one Chromium per run (not per batch). Isolated context+page per capture; `MAX_BROWSER_CONTEXTS_PER_RUN` semaphore. Local API `asyncio.run` per scan — adapter must not reuse `asyncio.Lock` / semaphore / Chromium from a previous loop. Capture retries use `RetryPolicy` + `retry_async_operation` (not an immediate loop). Concurrency stays 2. Adaptive concurrency not implemented.

## Completed recently

- Bounded crawl, eight agents, reports, UI, health/metrics, Postgres queue + leases, MinIO, retention, runtime CLI.
- Discovery batch processor for same-depth HTML fetches.
- Lease heartbeat vs coverage `save_run` race (Postgres + SQLite).
- Broken-link `CachedLinkCheck`: per-process memoize by normalized target URL so later pages reuse HEAD results (wave-1 races still duplicate). Dispatcher image must be rebuilt to pick this up.
- Unit coverage: `test_candidate_url_sanitizer.py`, planner skip CSS/ical, `test_analysis_run_record.py` (5-digit lease + drop garbage lease). SQLite “poisoned payload then claim next” test may still be thin vs the plan.

## Known issues / debugging

- **UI timeout vs long scans:** home.js polls until terminal; 930s is a status-copy threshold (`still running past the usual wait`), not a client abort. `WEBSITE_RUN_TIMEOUT_SECONDS` still stops new batches.
- **Worker crash (fixed in image 2026-08-22):** per-page `save_run` + heartbeat both incremented `version`. Heartbeat no longer bumps version; progress saves no longer write lease columns. API bind-mount is not enough — rebuild dispatcher.
- **Asset pages (mitigated):** `.css` / `.woff` / `?ical=1` used to consume `max_pages` and Playwright; now skipped at frontier/plan.
- Stale `orca-api` name conflicts block Compose. Postgres without `schema_migrations` needs a volume reset, not re-run of `0001`.
- Dockerfile line 1: `#` comments only.

## Still open (do not pretend done)

Target architecture (separate approved work items; not complete):

- Lighthouse: fixture/incomplete
- axe: implemented (top document; iframes off; not manual WCAG)
- LLM: unwired
- robots.txt: implemented for page selection
- sitemap: implemented (same-origin XML)
- DOC-08 normalized schema: not implemented (JSON blob)

Also open: Kubernetes Job API launcher; M24 cost/release validation; UI poll vs multi-tens-of-minutes scans.

Going-forward architecture: `tasks/intended-architecture.md` (Approved / binding). Steps 1–5 done. Next: step 6 real tools as separate approved items. Do not start schema/adaptive work in that step.

## Runtime knobs (ops)

- `RUN_TIMEOUT_SECONDS` 900. UI: `data-poll-timeout-seconds`.
- Heartbeat lease for full processing (~half of `lease_seconds`, default 300).
- Dispatcher: `BROWSER_LAUNCH_ARGS=--disable-dev-shm-usage,--no-sandbox`, `shm_size: 1gb`.
- Image: `.[production,browser]`, Playwright Chromium, `PLAYWRIGHT_BROWSERS_PATH=/ms-playwright`, `USER 10001`.
