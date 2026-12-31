# Intended architecture going forward

Status: **Approved / binding** (2026-09-17). This file is the **binding target architecture**.

Purpose: resolve the audit conflict between original HLD (2026-07-30), later Guardrails/LLD edits, and the working-tree implementation. Numbered docs and code align to **this** file. Implementation of each delivery step still needs its own approved work item (see §9).

---

## 0. Source of truth and change control

**`tasks/intended-architecture.md` is the binding target architecture.**

`docs/04_High_Level_Design.md` (and the rest of the original HLD set) records **historical intent**. It must **not** override this document for decisions that were **explicitly changed here** (including page ceiling, inspection batches, timeout split, Docker dispatch, progress rules, report terminal-state, link classes, browser-per-run, and Tools/DB gap status).

Where this file is silent, historical HLD/LLD/Guardrails still apply.

Any **future** architectural change must:

1. be **explicitly proposed**,
2. be **documented** (amend this file and the affected numbered docs),
3. be **approved**,
4. **then** be implemented.

No silent architecture drift. No “the HLD still says X” as a reason to undo an approved change in this file. No implementation of a new architecture decision before steps 1–3.

---

## 1. Decision

ORCA remains a **read-only website health analyst**. The original product, agent catalog, evidence rules, and Clean Architecture stay.

The **runtime shape** of a scan is the later operational model, not the original ~10-page one-shot job:

- Plan up to `MAX_PAGES_CEILING` (100) when `max_pages` is omitted.
- Inspect in persisted batches of `PAGE_ANALYSIS_BATCH_SIZE` (20).
- 100 eligible pages ⇒ 5 batches of 20. Batch size is never the site page cap.

This file binds those runtime decisions. Historical HLD remains the source for unchanged product/agent/report rules (eight agents, evidence-first, read-only, Clean Architecture). It does not win on decisions listed in §0 as changed here.

**Tools / DB remain target architecture requirements.** Current fixture, missing, or unwired implementations are **explicit gaps**. They are not complete. They ship only through **separate approved work items** (docs first). Do not treat them as done in progress docs, reports, or “MVP complete” language.

---

## 2. What is in vs out

### Keep from original HLD / PRD

- Eight specialised agents (SEO, performance, latency, broken link, console, HTML, security, accessibility) plus orchestrator, crawl planner, policy, cost governor, report generator.
- Deterministic tools own findings; LLM is assistive narrative/dedup only, with deterministic fallback.
- Every finding has evidence. Secrets masked. Fail partial, not silent.
- States: `ACCEPTED → VALIDATING → PLANNING → RUNNING → AGGREGATING → RENDERING → COMPLETED|PARTIAL` (and `FAILED` exits).
- Preview + immutable HTML/Markdown. No Git/PR/deploy/auth-crawl in this phase.
- Clean Architecture, DI, ports/adapters. Domain free of Playwright/Postgres/S3/vendor SDKs.

### Promote from later evolution (now intended)

- Omitted `max_pages` = `min(eligible, MAX_PAGES_CEILING)` (100). Never default to 1 or to unused `MAX_PAGES=10`.
- Persisted inspection batches of 20; resume skips `COMPLETED` batches.
- `RUN_TIMEOUT_SECONDS` (900) per batch; `WEBSITE_RUN_TIMEOUT_SECONDS` (3600) for all inspection batches of the site, counted from the first inspection, so after planning. Planning has its own `PLANNING_TIMEOUT_SECONDS` (300).
- Docker/staging/production: API enqueues only; leased dispatcher; worker processes. Local/test: inline process.
- Live `agent_task_progress`: site-wide planned = pages × enabled agents; completed/failed/skipped from real terminal `AgentResult`s. Never `pages_scanned × agents` for completion.
- Current-batch counters are separate and reset at batch start; site totals do not.
- Link classes: confirmed broken = 404/410 only; 403/401 blocked; 405 method; 429 rate-limited; 0/transport network; policy deny is not a probe. GET confirms non-success HEAD.
- Published reports show **terminal** `COMPLETED` or `PARTIAL`, never `RENDERING`.
- `MAX_PAGES_REACHED` / `MAX_DEPTH_REACHED` / `PSI_DISABLED_BY_DEFAULT` / screenshot-budget notes are **limitations**, not by themselves `PARTIAL`.
- `PARTIAL` = capture failures, incomplete/failed batches, agent failures, or timeouts, with usable output.
- Coverage section in HTML/MD/JSON: planned/captured/failed pages, batches `n/n` and per-batch `completed/planned`, agent tasks completed/failed/skipped.
- Site merge loads **every** completed batch artifact. Fingerprint includes locator. Extra evidence kept when `(page_url, summary)` is new.
- Human reports sample affected URLs; full lists stay on the finding and in structured details.

### Reject (not intended)

- Treating `PAGE_ANALYSIS_BATCH_SIZE` as `max_pages`.
- Adaptive concurrency (no design, no code). Future work needs its own approved doc.
- Fake 0–100 health score as the primary result (HLD `ScanSummary.health_score` is not shipped).
- Treating fixture Lighthouse, unwired LLM, or the JSON blob as fulfilling the architecture. (axe-core is implemented; it does not replace manual accessibility review.)
- Fabricated UI progress.

### Tools / DB (target architecture — gaps, not complete)

These stay in the architecture. Current code does **not** satisfy them. Implementation requires **separate approved work items**; they are not part of batch/progress/report alignment unless a dedicated plan is approved.

| Requirement | Target | Current status |
|---|---|---|
| Lighthouse | Real Lighthouse CLI (or equivalent production `LighthousePort`) | Fixture / mapping adapter — incomplete |
| axe | Production axe-core (`AxePort`) | `AxeCoreScanner` (vendored 4.14.1 in page capture) |
| LLM | Wired `LlmAssistPort` for narrative/dedup assist only; deterministic fallback remains | Unwired (`llm=None`) |
| robots.txt | Respected by default; override needs policy approval | Implemented for page selection; no override (`docs/11_Guardrails.md` §3.2) |
| Sitemap | May add candidates; cannot bypass page/depth/policy | Implemented for same-origin XML sitemaps |
| DOC-08 schema | Normalized runs, page targets, findings, evidence, agent executions, RLS | Not implemented (JSON blob / JSONB payload) |

Interim JSON blob + fixture adapters may keep the pipeline runnable. They must be labeled incomplete. Limitations such as `PSI_DISABLED_BY_DEFAULT` or fixture-tool notes belong in reports; they do not rewrite the target.

### Deferred (other; not this alignment)

- Kubernetes Job launcher; M24 cost/release validation.
- Adaptive concurrency; raising `MAX_PARALLEL_PAGES_PER_RUN` above 2 without capture-health evidence.

---

## 3. Target control flow

```mermaid
flowchart TB
  U[User] --> API[S1 API + UI]
  API -->|local/test| ORCH[ProcessAnalysisRun]
  API -->|docker+| Q[Queue: run JSON + lease]
  Q --> DISP[Dispatcher claims]
  DISP --> W[Worker + heartbeat]
  W --> ORCH
  ORCH --> POL[Target policy]
  ORCH --> COST[Cost governor]
  ORCH --> PLAN[Crawl plan: BFS, ceiling, depth]
  PLAN --> SLICE[Slice pages into batches of 20]
  SLICE --> BATCH[ProcessInspectionBatch]
  BATCH --> CAP[Playwright: isolated contexts, parallel 2]
  CAP --> AG[Eight agents, in-flight 8]
  AG --> ART[Batch JSON artifact]
  ART --> SLICE
  SLICE --> MERGE[Merge all COMPLETED batches]
  MERGE --> PUB[Finalize then publish HTML/MD]
  PUB --> U
```

Rules:

1. Policy and budget before any crawl GET.
2. Discovery builds the **full planned queue** first (up to ceiling). Inspection batching happens after plan, not instead of plan.
3. One page capture failure does not cancel sibling captures in the batch.
4. One agent failure does not fail the run if usable evidence exists.
5. Website timeout stops **new** batches; completed batches still merge and publish.
6. Batch timeout stops that batch, persists completed pages in it, then continues or finalizes per remaining site time.

---

## 4. Locked configuration semantics

| Name | Meaning | Default | Must not mean |
|---|---|---|---|
| `MAX_PAGES` | Standard-profile default only if we keep an explicit profile | 10 | Omitted-request behavior |
| `MAX_PAGES_CEILING` | Hard cap and omitted-`max_pages` budget | 100 | Batch size |
| `PAGE_ANALYSIS_BATCH_SIZE` | Persist/inspect/report slice | 20 | Site page cap |
| `MAX_PARALLEL_PAGES_PER_RUN` | Concurrent page captures | 2 | Agent in-flight |
| `MAX_BROWSER_CONTEXTS_PER_RUN` | Hard cap on simultaneous Playwright contexts | 2 | Unused decoration — must equal or exceed parallel pages **and be enforced** |
| `MAX_AGENT_TASKS_IN_FLIGHT_PER_RUN` | Concurrent agent tasks | 8 | Page capture concurrency |
| `MAX_DISCOVERY_FETCHES_IN_FLIGHT` | Planning HTML GETs only | 8 | Link probes |
| `RUN_TIMEOUT_SECONDS` | One inspection batch | 900 | Whole site |
| `PLANNING_TIMEOUT_SECONDS` | Planning: `robots.txt`, sitemaps, and link discovery, with their DNS lookups and connects | 300 | Ignoring it in the dispatcher |
| `WEBSITE_RUN_TIMEOUT_SECONDS` | All inspection batches, from the first inspection; checked before each new batch. Excludes planning and does not cut merge/publish | 3600 | UI poll abort |
| `MAX_DISCOVERED_URLS` | Frontier cap during discovery | 200 | Scan queue size |
| `MAX_CRAWL_DEPTH` | BFS depth | 2 | Page cap |

`resource_limits.pages` must be ≥ `MAX_PAGES_CEILING`. Screenshot budget must be ≥ batch size and should cover the planned page count when screenshots are on.

Remove or stop using `MAX_PAGES` as a silent API default. Omitted key ⇒ ceiling.

---

## 5. Subsystem intent

### Discovery

- Breadth-first, seed depth 0, same-origin, fragments off, tracking params stripped, canonical URL shares one budget slot.
- Non-document candidates skipped (extensions/query list); seed URL not dropped by those rules.
- Same-depth discovery fetches bounded by `MAX_DISCOVERY_FETCHES_IN_FLIGHT`; child expansion uses parent order after the depth batch finishes.
- One discover failure ⇒ empty links for that URL; siblings kept.
- `robots.txt` (default on) governs which pages are planned; same-origin XML sitemaps add candidates after linked pages. Behaviour and remaining gaps: `docs/11_Guardrails.md` §3.2.
- No authenticated crawl.

### Batching

- After `run.pages` is set, slice sequentially into batches of 20 (last batch may be smaller).
- Persist batch pointer + JSON artifact (findings, page results, timings, agent-task counts).
- Resume: `state == COMPLETED` ⇒ skip. Incomplete/failed ⇒ retry with attempt increment. Do not rerun completed batches.
- Completed batch artifacts are the source of truth for merge; in-memory run findings from a single batch must not replace other batches.

### Browser / evidence

- Tenant- and run-scoped. Agents share **immutable** page evidence, not a mutable page handle.
- **Intended lifecycle:** one Chromium per **run**; new isolated **context+page** per capture; contexts ≤ `MAX_BROWSER_CONTEXTS_PER_RUN`; close contexts in `finally`; close browser at **run end** (or on fatal browser death, then restart once under retry policy).
- Closing Chromium after every batch is **current code, not the target** (it contradicts FR-09 and inflates 100-page runtime). Batch boundary remains a persistence/timeout boundary, not a browser-process boundary.
- Capture failures log Playwright type, message, traceback, stage, attempt, active count, configured concurrency, connected state — not only `BROWSER_CAPTURE_FAILED`.
- Retries: bounded attempts, **configured backoff/jitter**, only `retryable` failures, deadline rechecked. Nested adapters must not multiply retries.
- Screenshot budget exhaustion ⇒ limitation, continue; not `PARTIAL`/`FAILED` by itself.
- Concurrency stays **fixed** at 2 until capture is healthy. Adaptive concurrency is out of this architecture.

### Agents

- Task matrix = planned pages × enabled agents (all eight unless the request disables some).
- Coordinator: bounded in-flight, failure isolation, structured `AgentResult`, live progress callback on the event loop (do not persist from the worker thread pool).
- Performance/a11y **ports** stay real. Lighthouse remains a fixture/incomplete adapter. axe-core is implemented via `AxeCoreScanner` on the capture page. Assistive LLM stays a required port; current `llm=None` is unwired, not a design change.
- Broken-link probes under HTTP probe budget + process cache by normalized target.

### Aggregation / reports

- Per-batch aggregate, then site merge of all completed batch JSON.
- Fingerprint: `category + locator + signal + optional rule_id`.
- Scope: page / recurring (≥2 URLs) / site-wide (recurring and ≥50% of pages scanned).
- Render **after** the terminal outcome is known, or pass that outcome into the renderer so artifacts never say `RENDERING`.
- `aggregation_phase`: `idle` | `merging` | `rendering` | `complete`.

### Persistence / resume

- **Interim (runnable, not complete):** one run row, JSON payload, denormalized lease columns, optimistic `version`; artifacts in FS/S3; heartbeat is lease-column UPDATE only (must not bump `version`).
- **Target (DOC-08):** normalized runs, page targets, findings, evidence, agent executions, RLS. JSON blob is **not implemented**. Separate approved work item; do not describe the blob as the approved schema.
- Unreadable claim payload ⇒ that run `FAILED`; dispatcher continues.

### UI / API

- Status includes state, pages, current batch, batches completed/total, site and current-batch agent tasks, coverage, aggregation phase, limitations.
- UI polls until a **terminal** state. `RUN_TIMEOUT + PAGE_NAVIGATION_TIMEOUT` is status copy, not client abort.

---

## 6. Intended vs current (alignment list)

Two tracks after this document is approved. Not a single sprint.

**Track A — runtime alignment** (batches, ceiling, timeouts, progress, report terminal state, browser-per-run, enforced context cap, jittered retries). Does **not** close Tools/DB gaps.

**Track B — separate approved work items** (must not be folded into Track A or marked done by Track A):

| Gap | Target | Current | Rule |
|---|---|---|---|
| Lighthouse | Real `LighthousePort` | Fixture/incomplete | Separate work item |
| axe | Production axe-core | Implemented (`AxeCoreScanner`) | Done (2026-12-31) |
| LLM | Wired `LlmAssistPort` | Unwired | Separate work item |
| robots.txt | Default respect | Implemented for page selection | Redirect/link-check coverage open |
| Sitemap | Candidates under limits | Implemented (XML) | — |
| DOC-08 schema | Normalized + RLS | Not implemented | Separate work item |

Other Track A rows:

| Gap | Intended | Current |
|---|---|---|
| HLD vs batches/ceiling | HLD amended or explicit supersession here | HLD frozen 2026-07-30 |
| `MAX_PAGES=10` | Not the omit default | Dead setting vs API |
| Browser process | One Chromium per run | Closed per batch |
| `MAX_BROWSER_CONTEXTS` | Enforced | Validated only |
| Retry helper | Used on capture/probes with jitter | Immediate retry; `retry_operation` unused |
| Report lifecycle | Terminal state in artifacts by construction | Helper prints terminal state while still rendering |
| Adaptive concurrency | Out of scope | Out of scope (keep it that way) |

---

## 7. Delivery sequence (locked)

Do not skip steps. Do not start a later step until the previous is done (docs/code as that step requires). Adaptive concurrency is last and optional.

| Step | Work | Meaning |
|---:|---|---|
| 1 | Lock target architecture | This file — **done** |
| 2 | Update documentation to match | Numbered docs + gap matrix pointers; no product-code change |
| 3 | Create implementation gap matrix | `tasks/implementation-gap-matrix.md` — intended vs current vs step |
| 4 | Fix current report layer | Terminal state, COMPLETED vs PARTIAL, coverage, link classes, evidence merge, preview |
| 5 | Fix browser lifecycle / runtime | One Chromium per run; enforce context cap; jittered retries; batch ≠ browser process |
| 6 | Implement missing real tools | Separate approved items: Lighthouse, LLM, robots.txt, sitemap (axe-core done 2026-12-31) |
| 7 | Database migration | DOC-08 normalized schema + RLS; replace JSON blob |
| 8 | Performance / adaptive concurrency | **Later.** Out of this architecture until its own propose → document → approve |

Step 2 first-time doc list:

1. Point `docs/00` at this file; mark `04` historical + supersession for changed decisions.
2. Align `05`, `06`, `07`, `11`, `17`; delete “batch size is the cap”.
3. Keep `08` as persistence **target**; mark JSON blob not implemented.

Later architecture changes still follow §0: propose → document → approve → implement.

---

## 8. Non-negotiable invariants

1. Read-only. No site mutation, VCS, or deploy.
2. Findings are never LLM-invented.
3. Batch size ≠ max pages ≠ parallel pages.
4. Completed batches survive independently and are not rerun.
5. Site merge never drops a completed batch’s artifacts.
6. Progress completed counts come from real agent terminals.
7. Screenshot budget and crawl ceilings do not, by themselves, make a run `PARTIAL`.
8. Secrets never logged or shown.
9. Fail closed on SSRF/policy.
10. No adaptive concurrency in this architecture.
11. Lighthouse, LLM, and DOC-08 schema remain incomplete (fixture/unwired/blob). axe-core is implemented. Do not mark Lighthouse/LLM/DOC-08 complete without separate approved work.
12. Architecture changes: propose, document, approve, then implement. Historical HLD does not override this file on decisions changed here.
