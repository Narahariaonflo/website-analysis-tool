# Implementation gap matrix

Binding architecture: `tasks/intended-architecture.md` (Approved 2026-09-17).  
Status: **Active**. Not a license to implement out of sequence.

Delivery sequence:

1. Lock target architecture — **done**
2. Update documentation to match — **in progress / this round**
3. Create this gap matrix — **this file**
4. Fix current report layer
5. Fix browser lifecycle / runtime
6. Implement missing real tools
7. Database migration (DOC-08)
8. Performance / adaptive concurrency — **later, separate approval**

Do not mark Tools/DB complete. Do not start step 8 in this architecture.

---

## How to read

| Column | Meaning |
|---|---|
| Intended | Binding architecture |
| Current | Working-tree code |
| Gap | Difference |
| Step | Delivery step that may close it |
| Blocker | Must not silently “fix” in another step |

---

## Product / control plane

| Item | Intended | Current | Gap | Step |
|---|---|---|---|---|
| Product | Read-only health analyst, 8 agents, evidence-first | Same | None | — |
| Git/PR/deploy | Out of scope | Absent | None | — |
| SoT | `tasks/intended-architecture.md` | Docs updated 2026-09-17 | Keep numbered docs from drifting | 2 |
| Omitted `max_pages` | `min(eligible, 100)` | Ceiling 100 | `MAX_PAGES=10` remains a loaded standard-profile setting, unused as omit default | follow-on config cleanup |
| Batch size | Persist/inspect slice 20, not page cap | Slice 20 after plan | Plan log uses `PAGE_ANALYSIS_BATCH_SIZE` | — |
| Timeouts | 900s/batch, 3600s site | Same | None vs intended | — |
| Dispatch | Local inline; Docker enqueue + lease + worker | Same | None vs intended | — |

---

## Discovery

| Item | Intended | Current | Gap | Step |
|---|---|---|---|---|
| BFS same-origin, tracking strip, deny paths | Required | Implemented | None | — |
| Non-document sanitizer | Required | Implemented | None | — |
| Discovery fetch bound | `MAX_DISCOVERY_FETCHES_IN_FLIGHT` | Implemented | None | — |
| robots.txt | Default respect | Implemented for page selection | Redirect/link-check coverage | **6** |
| Sitemap candidates | Add under page/depth/policy | Implemented (XML, same-origin) | None | — |

---

## Batching / resume

| Item | Intended | Current | Gap | Step |
|---|---|---|---|---|
| Slice after plan | 20-page persisted batches | Implemented | None vs intended | — |
| Skip COMPLETED | Resume must not rerun | `next_incomplete` | Confirm with tests in report/runtime work | 4–5 |
| Site merge all COMPLETED artifacts | Required | `AggregateInspectionBatches` | Regression test in step 4 | 4 |

---

## Report layer (step 4)

| Item | Intended | Current | Gap | Step |
|---|---|---|---|---|
| Artifact state | `COMPLETED`/`PARTIAL`, never `RENDERING` | Renderer uses `terminal_report_state` while still in `RENDERING` | Lifecycle still render-then-finalize | **4** |
| COMPLETED vs PARTIAL | Material gaps only; `pages_scanned < pages_planned` is not PARTIAL; ceilings informational | `decide_terminal_outcome` | Keep tests from drifting | **4** |
| Coverage section | Planned/captured/failed, batches n/n, agent tasks | `build_scan_coverage` + renderer | Confirm HTML/MD/JSON/UI all agree | **4** |
| Link classes | 404/410 broken; 403/405/429/0 other | `link_issue.py` + GET-after-HEAD | Confirm reports/titles; preview evidence rows | **4** |
| Evidence merge | Extra rows if `(page_url, summary)` new; locator in fingerprint | Aggregation updated | Regression: N batch artifacts all appear | **4** |
| Affected URLs | Sample in human report; full list in details | Sample size config | Confirm JSON preview not `evidence[0]` only | **4** |
| Fake 0–100 score | Not shipped | Not in UI | Keep | — |

---

## Browser / runtime (step 5)

| Item | Intended | Current | Gap | Step |
|---|---|---|---|---|
| Chromium | One per **run** | Closed at run end (`finally`); not after each batch | None vs intended | — |
| Contexts | New context+page per capture; cap enforced | Semaphore `MAX_BROWSER_CONTEXTS_PER_RUN` | None vs intended | — |
| Parallel pages | Fixed 2 | Semaphore 2 | None (do not raise here) | — |
| Retries | Bounded + configured jitter via shared retry policy | Capture uses `retry_async_operation` + `RetryPolicy`; HTTP probes still return status 0 without that helper | Probe wrap is optional follow-on | **5** (capture done) |
| Capture logs | Playwright type/stage/attempt/concurrency | Present on capture failure | Keep | — |
| Adaptive concurrency | Out of architecture | None | Do not implement | **8 later** |

---

## Tools / DB (steps 6–7) — target, not complete

| Item | Intended | Current | Gap | Step |
|---|---|---|---|---|
| Lighthouse | Real `LighthousePort` / CLI | Mapping fixture | Incomplete | **6** |
| axe | Production axe-core | `AxeCoreScanner` (vendored 4.14.1) | Complete for step 6 axe item | **6** |
| LLM | Wired `LlmAssistPort`; fallback remains | `llm=None` | Unwired | **6** |
| robots.txt | Default on | Page selection | Redirects/link checks open | **6** |
| Sitemap | Candidates under limits | XML, same-origin | Implemented | — |
| DOC-08 | Normalized tables + RLS | JSON blob / JSONB payload | Not implemented | **7** |

These must not be closed inside steps 4–5. Each needs its own approved work item inside step 6 or 7.

---

## Progress / UI

| Item | Intended | Current | Gap | Step |
|---|---|---|---|---|
| Agent completed | Real terminals, not `pages_scanned × agents` | `AgentTaskProgress` | Keep; verify persist mid-batch | 4 |
| Site vs current batch | Site cumulative; current-batch resets | `begin_batch` | None vs intended | — |
| UI poll | Until terminal; 930s is copy | `home.js` | None vs intended | — |

---

## Explicitly later (step 8)

- Adaptive concurrency
- Raising `MAX_PARALLEL_PAGES_PER_RUN` without capture-health evidence
- Kubernetes Job API launcher (ops; not this sequence’s step 8 unless separately proposed)

---

## Next allowed implementation

Step 5 browser lifecycle / runtime is implemented in source and unit/integration tests. Docker runtime verification 2026-12-16 found two defects, both fixed: (A) process-global loop-flip state orphaned Chromium across concurrent runs (per-run `RunSlotRegistry`); (B) a run reclaimed by lease expiry while its first worker was stalled ran as a duplicate worker for one `run_id`, run-id-keyed slots were replaced/closed cross-thread, and 4 Chromium + 4 drivers survived (fixed: slots keyed by `(run_id, event loop)`, each worker closes only its own slot, no stale-slot replacement, `browser_session.abandoned_loop_slot` warning; plus `scan_worker.*` heartbeat/failure logs and `analysis_run.batch_started/finished/interrupted` logs). Final image `a1311dfcd47e`. Step 5 verified at source, test and Docker-runtime level (two sequential 25-page runs, 0 Chromium/drivers after each). Residual, outside Step 5: cause of the one-off 14-min stall unproven (did not recur); duplicate-run prevention and lease semantics unchanged. Next allowed implementation: **step 6** as separate approved work items (Lighthouse, axe, LLM, robots.txt, sitemap). Not DOC-08, not adaptive concurrency. Do not start step 6 without approval.
