# Implementation Progress

## AI Website Health Orchestrator Agent (ORCA)


| Field | Value |
|---|---|
| Product name | AI Website Health Orchestrator Agent |
| Alternate / portfolio name | AI Website Reliability Engineer (ORCA) |
| Document type | Implementation Progress |
| Version | 0.1 |
| Status | Active |
| Upstream | `12_Implementation_Plan.md`, `16_Engineering_Backlog.md` |
| Audience | Product, Engineering, QA |
| Last updated | 2026-12-31 |
| Binding architecture | `tasks/intended-architecture.md` |
| File | `17_Implementation_Progress.md` |


---

## 1. Snapshot

Binding architecture: `tasks/intended-architecture.md` (Approved 2026-09-17). Historical HLD does not override decisions changed there.

**Do not treat Tools/DB as complete.** Gap matrix: `tasks/implementation-gap-matrix.md`.

Delivery sequence: (1) lock architecture — done (2) docs (3) gap matrix (4) report layer (5) browser/runtime (6) real tools (7) DOC-08 (8) adaptive concurrency later.

| Area | Status |
|---|---|
| Target architecture | Locked |
| Numbered docs vs intended architecture | Aligning (this update) |
| Local/Docker pipeline | Runnable: plan → 20-page batches → eight agents → HTML/MD |
| Lighthouse | Sampled Lighthouse CLI (LCP/CLS/INP); step 6 Lighthouse item done |
| axe | Fixture/incomplete — step 6 |
| LLM | Unwired — step 6 |
| robots.txt / sitemap | Implemented for page selection (step 6, first item) — `docs/11_Guardrails.md` §3.2. Gaps: redirects and link checks are not robots-checked; no `Crawl-delay`; XML sitemaps only |
| DOC-08 schema | Not implemented (JSON blob) — step 7 |
| Report layer vs intended | Step 4 implemented — `tasks/report-layer-implementation-plan.md` |
| Browser lifecycle vs intended | Step 5 **complete**: verified at source, test (294 passed, 3 live skips; 9 acceptance) and Docker runtime (2026-12-16, image `a1311dfcd47e`) — see "Step 5 Docker runtime verification (2026-12-16)" below. |
| Adaptive concurrency | Out of scope until step 8 |

---

## 2. Initial plan (what we set out to build)

### 2.1 Product intent

Build a **read-only website health analyst** that:

1. Accepts a public URL and scan limits.
2. Rejects unsafe targets (SSRF / allow-deny) before crawl.
3. Runs specialised agents for SEO, performance, latency, broken links, console, HTML, security hygiene, and accessibility.
4. Deduplicates, scores, and summarises findings.
5. Lets users preview and download **immutable HTML and Markdown** reports.
6. Supports partial runs with explicit limitations; masks secrets; correlates logs by `scan_run_id`.

**Explicitly out of MVP scope:** GitHub/GitLab, PRs, patches, deploys, authenticated scanning beyond approved patterns, legal a11y/security certification, native mobile analysis, raw evidence zip packages.

### 2.2 Delivery model

Approved plan in `12_Implementation_Plan.md`:

| Work package | Goal |
|---|---|
| WP0 | Foundations — package layout, DI, config, logging, domain types |
| WP1 | Policy, limits, run lifecycle |
| WP2 | Crawl planner + Playwright browser evidence |
| WP3 | Core agents (SEO, HTML, Console, Broken Link, Accessibility) + coordinator |
| WP4 | Performance, latency, security agents |
| WP5 | Aggregation, assistive narrative, reports, preview/download |
| WP6 | Hardening, observability, functional MVP exit |
| WP7 | Production readiness (Postgres/S3, durable runtime, cost/release validation) |

Milestones **M0–M24** in `16_Engineering_Backlog.md` decompose the same plan into independently testable units across six waves.

### 2.3 Architecture principles locked in docs

- Clean Architecture with dependency injection
- Evidence-first deterministic tools; LLM assistive only with deterministic fallback
- Fail partial — one agent gap must not block a usable report
- Cost-bounded crawl/tool/token usage
- No code before documentation approval (gate satisfied)

---

## 3. Documentation progress

All planned product/engineering docs are written and approved:

| Doc | Title | Status |
|---|---|---|
| 00 | Documentation Index | Active |
| 01 | Product Requirements | Approved |
| 02 | User Stories | Approved |
| 03 | System Architecture | Approved (MVP topology superseded by 04) |
| 04 | High Level Design | Approved (binding MVP scope) |
| 05 | Low Level Design | Approved |
| 06 | API Specification | Approved |
| 07 | Agent Architecture | Approved |
| 08 | Database Design | Approved |
| 09 | AI Architecture | Approved |
| 10 | Security | Approved |
| 11 | Guardrails | Approved |
| 12 | Implementation Plan | Approved |
| 13 | Testing Strategy | Approved |
| 14 | Deployment | Approved |
| 15 | Cost Optimization | Approved |
| 16 | Engineering Backlog | Approved |

**Wave 0 (M0 — docs gate):** Done.

---

## 4. What is implemented

### 4.1 Foundations and control plane

| Capability | Location / notes |
|---|---|
| Clean Architecture layout | `src/domain`, `src/application`, `src/ports`, `src/adapters`, `src/bootstrap`, `src/config` |
| Settings from env/config | `Settings.from_env()`, `config/defaults.json`, runtime env validation |
| DI composition root | `bootstrap/container.py` |
| Structured logging | `JsonStructuredLogger` |
| Domain model | `AnalysisRun`, findings/evidence invariants, run state machine |
| Architecture boundary tests | `tests/architecture/test_layer_imports.py` |

### 4.2 Policy, limits, run lifecycle

| Capability | Notes |
|---|---|
| Target policy / SSRF checks | `TargetPolicyService` + DNS resolver port; re-applied at connect time and on redirects (`11_Guardrails.md` §3.1) |
| Cost governor | `InMemoryCostGovernor` with page/depth/resource ceilings |
| Use cases | `StartAnalysisRun`, `ValidateAnalysisRun`, `PlanAnalysisRun`, `GetRunStatus`, `ProcessAnalysisRun`, `PublishRunReport` |
| Submit / status API | `POST /api/v1/analysis-runs`, `GET /api/v1/analysis-runs/{run_id}` |

### 4.3 Crawl and browser evidence

| Capability | Notes |
|---|---|
| Bounded crawl planner | `max_pages` / `max_depth`, deny paths, coverage limitations |
| HTML fetch + link discovery | HTTP adapters behind ports; same-depth planning fetches via `DiscoveryBatchProcessor` (`MAX_DISCOVERY_FETCHES_IN_FLIGHT`) |
| Playwright browser adapter | Navigation, DOM/console/screenshot capture |
| Browser evidence collector | Budget-aware screenshots, retries, secret masking |
| Local artifact store | Filesystem artifact store |

### 4.4 Specialised agents (all eight wired)

| Agent | Service | Adapter maturity |
|---|---|---|
| SEO | `SeoAgentService` + `seo_checks` | Deterministic DOM: title, canonical, meta description, skipped heading levels, Open Graph/Twitter, meta noindex, image alt (SEO, defers to axe `image-alt`), JSON-LD/microdata presence |
| Heuristics | `HeuristicsAgentService` + content/trust/conversion + `visual_layout_heuristic_checks` | Deterministic content/trust/conversion/layout observations from DOM, links, and Playwright layout metrics (companion viewport in-session); categories `content`, `trust`, `conversion`, `layout`; heuristic judgements with confidence &lt; 1; not pixel design review |
| HTML | `HtmlDocumentAgentService` | `RegexHtmlAnalysisAdapter` |
| Console | `ConsoleAgentService` | Uses captured browser evidence |
| Broken Link | `BrokenLinkAgentService` | `HttpLinkCheckAdapter` (HEAD then GET when HEAD is non-success; 404/410 confirmed broken only on final response) |
| Accessibility | `AccessibilityAgentService` | **axe-core 4.14.1** in page capture (`AxeCoreScanner`); automated only, not manual WCAG |
| Performance | `PerformanceAgentService` | **Lighthouse CLI adapter** (sampled pages; LCP/CLS/INP only when reported) |
| Latency | `LatencyAgentService` | `SimpleHeaderProbeAdapter` + config thresholds |
| Security | `SecurityAgentService` | Header probe + regex secret scan + masking |

Coordinator: `AgentExecutionCoordinator` with concurrency limits and failure isolation.

### 4.5 Aggregation, narrative, reports, UI

| Capability | Notes |
|---|---|
| Finding aggregation / scoring | `FindingAggregationService` |
| Assistive narrative | `AssistiveNarrativeService` with deterministic fallback; **no live LLM provider wired** in container |
| Report render | HTML, Markdown, and PDF via `SimpleReportRenderer` (deterministic audit layout, no LLM) |
| Preview / download API | Report preview + HTML/Markdown/PDF download routes |
| Minimal UI | Home page for submit / status / preview / download |
| Vertical-slice integration | `tests/integration/test_vertical_slice.py` covers submit → process → report |

### 4.6 Resilience and local/production adapter start

| Capability | Notes |
|---|---|
| Bounded retries | `application/resilience/retry.py` |
| Sensitive data masking | `SensitiveDataMasker` |
| Local persistence | SQLite repository + filesystem artifacts (`local` / `test`) |
| External persistence adapters | `PostgresScanRepository`, `S3ArtifactStore` selected for `docker` / `staging` / `production` |
| Local infra compose | `docker-compose.yml` — Postgres 16, MinIO, migrate, API `:8000`, dispatcher; in-container `postgres:5432` / `http://minio:9000` |

### 4.7 Test coverage present

Unit, architecture, and integration tests cover domain rules, policy/governor, crawl planner, agents, coordinator, aggregation, narrative fallback, retries, settings/container, Playwright adapter behavior, production adapter selection, and the end-to-end API vertical slice.

---

## 5. Milestone status (backlog map)

| Milestone | Intent | Status |
|---|---|---|
| M0 | Documentation gate | **Done** |
| M1 | Foundations / DI / config / logging | **Done** |
| M2 | Domain + port contracts | **Done** |
| M3 | SQLite / filesystem persistence | **Done** |
| M4 | Target policy + cost governor | **Done** |
| M5 | Run lifecycle + submit/status API | **Done** |
| M6 | Crawl planner | **Done** |
| M7 | Browser evidence (Playwright) | **Done** (local path) |
| M8 | Agent execution coordinator | **Done** |
| M9–M12 | SEO, HTML, Console, Broken Link | **Done** |
| M13 | Accessibility | **Done for MVP** — axe-core 4.14.1 on the Playwright capture page; top document only; not a manual WCAG audit |
| M14 | Performance | **Done for MVP** — mapping Lighthouse adapter; PSI gated/off by default |
| M15 | Latency | **Done** (header-probe based) |
| M16 | Security hygiene | **Done** (headers + masked secret patterns) |
| M17 | Aggregation / scoring | **Done** |
| M18 | Assistive narrative (LLM) | **Partial** — deterministic fallback is default; no provider adapter wired |
| M19 | Report render / download | **Done** |
| M20 | API + minimal UI | **Done** |
| M21 | Hardening + functional MVP exit | **Done** — PARTIAL/FAILED, S17 metrics, secret-leak, fixture-site acceptance |
| M22 | Production data adapters | **Done** — tenant RLS + explicit migrations + private checksum-immutable S3; JSON-blob run payload remains vs full DOC-08 normalized schema |
| M23 | Durable deployment runtime | **Done** — leases/claim/reclaim, split runtime units, health/metrics, retention, Dockerfile + Kubernetes manifests; K8s Job API client and Vault remain later |
| M24 | Production cost/release validation | **Not started** |

---

## 6. Work-package progress

| WP | Plan focus | Progress |
|---|---|---|
| WP0 Foundations | Skeleton, DI, config, logging, domain | **Complete** |
| WP1 Policy / limits / lifecycle | Safe intake + bounded control | **Complete** |
| WP2 Crawl + browser evidence | Page queue + Playwright artifacts | **Complete** (local) |
| WP3 Core agents | SEO/HTML/Console/Links/A11y + coordinator | **Mostly complete** (a11y fixture-level) |
| WP4 Perf / latency / security | Remaining agents | **Mostly complete** (perf fixture-level) |
| WP5 Aggregate + reports | Dedup, narrative, HTML/MD, preview | **Mostly complete** (deterministic narrative default) |
| WP6 Hardening / MVP exit | Retries, PARTIAL semantics, acceptance suite | **Complete** |
| WP7 Production readiness | Postgres/S3, durable topology, release gates | **M22–M23 complete; M24 open** |

---

### Step 5 Docker runtime verification (2026-12-16)

Status levels (kept separate): **source** verified; **tests** verified (306 collected: 294 passed, 3 live-network skips, 9 acceptance passed); **Docker image** `ai-website-reliability-engineer-dispatcher:latest` = `a1311dfcd47e` (pre-fix `b8f90de18b13`, intermediate `cc2ccde5cd7e`); **Docker runtime** verified. Target `https://travismathew.com/`, `max_pages=25`, `max_depth=1`; actual batches observed: 2 (20 + 5 pages). Monitoring: `/proc` probe via `docker exec` (Python RSS, Chromium process count and RSS, main PIDs, node drivers) every 5 s.

- **Defect A (fixed):** adapter state was process-global and reset whenever the event loop changed, so concurrent run threads orphaned each other's Chromium. Pre-fix: 2 active runs left 14 Chromium main PIDs, 14 drivers, ~6.7 GB RSS, 1,023 container PIDs (stopped manually). After the per-run `RunSlot`/`RunSlotRegistry` fix, 2 concurrent runs used exactly 2 main PIDs (stable across 2 and 5 batches), peak 2 drivers / 17 processes / 3.18 GB; 0 afterwards.
- **Defect B (fixed):** after a lease reclaim a second worker ran the same `run_id` in the same process (`399d89bd`: 5 distinct main PIDs, 4 Chromium + 4 drivers / 23 processes / ~1.8 GB left alive after the run). Cause: slots keyed by `run_id` alone were replaced and closed cross-thread. Fix: slots keyed by `(run_id, event loop)`; each worker closes only its own slot; stale-slot replacement and `close_skipped_foreign_loop` removed; `browser_session.abandoned_loop_slot` warning (and prune) for a slot whose loop closed without `close_run`. Regression tests (`tests/unit/adapters/test_playwright_concurrent_runs.py`, 8 tests, failed before the fix with 5 launches for 2 workers): same-`run_id` workers on separate loops, interrupted worker, disconnect restarts only the affected worker once, per-worker context cap, abandoned-slot warning, close of unknown run, single-loop reuse.
- **Added logging (no behaviour change):** `scan_worker.heartbeat_ok`, `scan_worker.heartbeat_exited` (reason, beats), `scan_worker.heartbeat_rejected` / `scan_worker.heartbeat_failed` (cause, traceback), `scan_worker.finished` / `scan_worker.failed`; `analysis_run.batch_started` / `batch_finished` / `batch_interrupted` (duration, pages, state).
- **Orphan cleanup:** the planned dispatcher recreate removed the leftover 23 processes (4 Chromium mains, 4 drivers); probe afterwards `0,0,none,0`.
- **Sequential run 1** `7ba90902`: COMPLETED, 2/2 batches (240 s + 34 s), 25/25 pages. Single Chromium main PID (100) across both batches; peak 9 Chromium processes, 1,614,356 KB Chromium RSS, 1 driver; Python RSS 42,588 KB baseline to 127,716 KB after; 0 Chromium and 0 drivers immediately after and after 60 s.
- **Sequential run 2** `7b364aff`: COMPLETED, 2/2 batches (92 s + 27 s), 25/25 pages. Single Chromium main PID (2210) across both batches (new PID vs run 1, no stale process); peak 10 Chromium processes, 1,413,624 KB Chromium RSS, 1 driver; Python RSS 158,696 KB after (+31 MB over run 1); 0 Chromium and 0 drivers immediately after and after 60 s. Container: 5 PIDs, 149 MiB at the end. Each run claimed once (`dispatch.claimed` x1 per run), no abandoned-slot or foreign-loop warnings.
- **Limits of this evidence:** context-cap enforcement and `close_browser` call count rest on unit tests, not process monitoring. The destructive kill/restart test was not run (out of scope). The one-off 14-minute first-page stall in `399d89bd` has **no proven cause** and did not recur; the new heartbeat/batch logs exist to diagnose it. Duplicate-run prevention and lease semantics were deliberately not changed, so a duplicated run can still occur but each worker now cleans up its own Chromium. Python RSS grew ~85 MB over two runs and was not tracked beyond that. Raw data in gitignored `.tmp/step5/`.

### Step 5 re-verification (2026-12-31)

The record above counted Chromium mains and drivers only; it missed two leaks, both fixed:

- **Zombies:** Python as dispatcher PID 1 never reaped `chrome-headless` children (2 per browser launch). Compose dispatcher now sets `init: true`. Side effect: `stop` delivers SIGTERM effectively (0.3 s, was SIGKILL after 10.3 s); interrupted runs are reclaimed by lease expiry either way.
- **Driver orphan:** when one page task raised (duplicate worker, `run version conflict`), siblings kept running past `close_run` and left a Playwright driver. Page tasks now settle before the failure propagates (`bounded_page_tasks.py`), and a failed `chromium.launch` stops its driver.
- **Verified** on Docker against a local 25-page fixture: sequential, concurrent and forced-duplicate runs ended at 0 Chromium, 0 drivers, 0 zombies.
- **Residual:** a task cancelled inside `async_playwright().start()` can still leave a driver (no current code path cancels captures). Kubernetes manifests not changed or verified.

Next delivery step is **6 — real tools** (separate approved items). Do not start step 6 without explicit approval.

## 7. Remaining work (next)

### Recorded local/MVP tool gaps (intentional)

These adapters are deterministic stand-ins for local/test. They satisfy M21 fixture-site exit; production-quality replacements remain later work:

1. ~~`FixtureAxeAdapter`~~ — replaced by `AxeCoreScanner` (axe-core 4.14.1, CDP isolated world, WCAG tag set in `docs/11_Guardrails.md` §3.3).
2. `MappingLighthouseAdapter` — URL/path metric map, not Lighthouse CLI.
3. `LlmAssistPort` — unused by default; `AssistiveNarrativeService` publishes the deterministic fallback. Optional AI enrichment (US-012) may stay deferred while that fallback remains green.

### Production track (M24)

1. Run cost/load/release validation per `15_Cost_Optimization.md`.
2. Expand PostgreSQL persistence from JSON-blob runs to the normalized DOC-08 schema (pages, findings, evidence, artifact metadata rows).
3. Optionally replace fixture axe/Lighthouse and wire a provider behind `LlmAssistPort`.
4. Optionally add a Kubernetes Job API launcher (dispatcher currently claims and uses an in-process launcher; worker Jobs are defined in manifests).

M23 delivered: PostgreSQL durable queue with `FOR UPDATE SKIP LOCKED` / SQLite `BEGIN IMMEDIATE` leases, heartbeat/reclaim, global admission, resume-safe processing, `/health/live` `/health/ready` `/metrics`, retention cleanup, explicit migrate/dispatcher/worker/retention commands, and non-root Kubernetes manifests with default-deny plus public-only worker egress exceptions. Local/test APIs still process inline; docker/staging/production APIs enqueue only.

Operational scan UX: omitted `max_pages` plans `min(eligible, MAX_PAGES_CEILING)` (default 100). Inspection runs in persisted batches of `PAGE_ANALYSIS_BATCH_SIZE` (20) with up to `MAX_PARALLEL_PAGES_PER_RUN` (2) isolated page captures. `RUN_TIMEOUT_SECONDS` is per batch; `WEBSITE_RUN_TIMEOUT_SECONDS` covers the whole site. UI polls until a terminal state (the usual wait is status copy, not a client abort). Resume skips completed batches. Screenshot capture is configurable (`CAPTURE_SCREENSHOTS`); budget exhaustion never fails the run. Finding preview includes collapsed location (URL + element hint) and scope. Chromium is one process per run: new isolated context per page, `MAX_BROWSER_CONTEXTS_PER_RUN` enforced, closed at run end (fatal death restarts once). Capture retries use `RetryPolicy` backoff/jitter via `retry_async_operation`.

M22 delivered: explicit forward-only Postgres migrations with advisory lock (not auto-run at startup), `app.tenant_id` RLS session context, optimistic run versions, tenant-scoped object keys (`tenant_id/run_id/{uuid}.md|.html`), private S3 puts, SHA-256 verify-on-read, overwrite rejection, and checksum-mismatch reconciliation. Download `Content-Disposition` reconstructs a human-readable `website-health-report_{host}_{timestamp}` name so storage keys stay short on Windows.

---

## 8. Story coverage (current reading)

| Stories | Intent | Current reading |
|---|---|---|
| US-001–US-003 | Submit, policy, crawl | Implemented in local path |
| US-004–US-009 | Agents + evidence | Implemented; a11y/perf use fixture adapters |
| US-010–US-014 | Aggregate, narrative, reports, UI | Implemented; narrative is deterministic unless LLM injected |
| US-015–US-016 | Budgets, masking, observability | Implemented; M21 acceptance covers PARTIAL/FAILED, metrics, masking |

---

## 9. How to read this against source docs

- **Binding architecture:** `tasks/intended-architecture.md`
- **Gap matrix:** `tasks/implementation-gap-matrix.md`
- **Product “why”:** `01_Product_Requirements.md`
- **Historical MVP HLD:** `04_High_Level_Design.md` (does not override intended architecture on changed decisions)
- **Phased delivery plan (historical WP):** `12_Implementation_Plan.md`
- **Testable milestone checklist:** `16_Engineering_Backlog.md`
- **This file:** living progress snapshot

When implementation and **binding** architecture diverge, the intended-architecture file wins and code is corrected after an approved work item for that delivery step.
