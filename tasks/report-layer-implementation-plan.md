# Step 4 — Report layer implementation plan

Status: **Approved** (2026-09-22), including the terminal-outcome clarification below.  
Binding: `tasks/intended-architecture.md`. Gap matrix: `tasks/implementation-gap-matrix.md`.  
Supersedes: `tasks/report-generation-plan.md`.

Scope is **report layer only**. Do not change Playwright/browser lifecycle, concurrency, Lighthouse/axe/LLM, robots/sitemap, DOC-08, dispatcher/leases, crawl/discovery, `PAGE_ANALYSIS_BATCH_SIZE`, `MAX_PAGES_CEILING`, or timeout setting values.

---

## Terminal outcome clarification (binding)

Do **not** treat `pages_scanned < pages_planned` as a blanket PARTIAL condition.

`PARTIAL` requires a **material execution gap**:

- page capture failure (`pages_failed > 0`)
- incomplete or failed inspection batch
- agent failure
- timeout (`RUN_TIMEOUT` / `WEBSITE_RUN_TIMEOUT`)
- other explicitly material limitation (anything not in the informational set)

A bounded scan caused **only** by an informational coverage limitation (`MAX_PAGES_REACHED`, `MAX_DEPTH_REACHED`, plus PSI/screenshot/external-link notes) remains eligible for `COMPLETED`.

### Counter and limitation meanings

| Field | Meaning | Effect on COMPLETED vs PARTIAL |
|---|---|---|
| `pages_planned` | Pages on the **inspection plan** after discovery. Ceilings already bound this set. Not “all eligible URLs on the site.” | Completing the plan means inspecting these pages. Eligible may be larger when a ceiling fired. |
| `pages_scanned` / `pages_captured` | Successfully captured and analyzed pages (sum of completed-batch `pages_completed`). | Informational. Inequality vs `pages_planned` is **not** enough for PARTIAL. |
| `pages_failed` | Capture failures recorded on batch timing. | `> 0` → PARTIAL. |
| `MAX_PAGES_REACHED` | Discovery stopped at the page ceiling. Eligible may exceed planned. | Informational. Alone → COMPLETED if batches completed and no material gap. |
| `MAX_DEPTH_REACHED` | Discovery stopped at depth bound. | Same as page ceiling. |
| Batch completion | Every inspection-batch pointer is `COMPLETED`. | Any non-COMPLETED batch → PARTIAL (`BATCH_FAILED:{index}`). |

Worked cases:

- 100 planned, 100 scanned, 0 failed, 5/5 batches COMPLETED, `MAX_PAGES_REACHED` → **COMPLETED**.
- 100 planned, 95 scanned, 0 failed, 5/5 batches COMPLETED, only `MAX_PAGES_REACHED` → **COMPLETED** (scanned < planned is not material).
- 100 planned, 95 scanned, 5 failed → **PARTIAL**.
- 4/5 batches COMPLETED → **PARTIAL**.
- `PSI_DISABLED_BY_DEFAULT` only, batches complete, 0 failed → **COMPLETED**.
- `RUN_TIMEOUT` or `WEBSITE_RUN_TIMEOUT` with usable evidence → **PARTIAL**.
- Zero completed batches / no usable evidence → **FAILED** (existing path).

---

## 1. Current report architecture

Publish still renders while DB state is `RENDERING`, then `AnalysisRun.finalize()` requires HTML+MD artifacts and moves to `COMPLETED`/`PARTIAL`. Artifact **text** uses `terminal_report_state` (not the word `RENDERING`). Outcome rules lived in `ProcessAnalysisRun._finalize` and previously included `pages_scanned < pages_planned`.

Merge loads every COMPLETED batch JSON, fingerprint-merges findings (`category|locator|signal`), and keeps extra evidence when `(page_url, summary)` is new. Link classes live in `link_issue.py`; GET-after-HEAD lives in `HttpLinkCheckAdapter`. JSON preview keeps full `evidence[]` but convenience fields use `evidence[0]`. Coverage is site-wide; live current-batch counters exist on `agent_task_progress` / status, not on `scan_coverage`.

---

## 2. Target report architecture

Approved machine: `RUNNING → AGGREGATING → RENDERING → COMPLETED|PARTIAL`.

- One function (`decide_terminal_outcome`) owns COMPLETED vs PARTIAL using the clarification above.
- Renderer and JSON preview print `summary.report_state` (never `RENDERING`).
- After save: DB state = `report_state` = artifact State = preview `state`; `aggregation_phase=complete`.
- `scan_coverage` is the shared coverage object (site + current-batch snapshot + per-batch lines + limitations/timeouts).
- Human reports sample; structured data stays complete. No health score.

---

## 3. Gap-by-gap changes

### 3.1 Terminal outcome

- **Add** `src/application/reporting/terminal_outcome.py` (`decide_terminal_outcome`, informational set).
- **Change** `ProcessAnalysisRun._finalize` to use it; remove `planned_incomplete`.
- **Change** `PublishRunReport` to persist `report_state`, render with it, `finalize()`, assert equality.
- **Change** `terminal_report_state` / JSON preview to prefer `report_state`.

### 3.2 Coverage

- Extend `build_scan_coverage` with `limitations`, `timeouts`, `site`, `current_batch`, per-batch agent-task timing when present.
- Status DTO: `pages_failed`; current-batch failed/skipped.
- HTML/MD/UI show the same object. Site totals must not be overwritten by current-batch counters.

### 3.3 Aggregation

No model redesign unless a test proves loss. Lock with a 5-batch merge test.

### 3.4 Links

Keep current mapping and GET-after-HEAD. Fill missing tests (410, 401, 5xx, HEAD 405 + GET 200, policy vs network 0).

### 3.5 Preview / human report

Parse `source=` / `target=` / `status=` / `class=` from evidence summaries into JSON fields. Markdown states evidence row count and that the full set is in HTML details / JSON. Keep `page_url` / `evidence_summary` as first-row convenience only.

---

## 4. Data flow

COMPLETED batch JSON → `AggregateInspectionBatches` → `FindingAggregationService` → `decide_terminal_outcome` → `build_scan_coverage` → HTML/MD/JSON → artifact store → `finalize()` → status + UI.

---

## 5. State lifecycle

`RENDERING` remains a transient **DB** state. Artifact bytes and preview never say `RENDERING`. Crash during render still resumes from `AGGREGATING`.

---

## 6. Evidence preservation (100 pages / 5×20)

All five batch artifacts load. Same CDN 403 → one `blocked` finding, up to 100 evidence rows, 100 source URLs. Distinct 404 target → separate `broken` finding. HTML/MD sample 5 URLs; JSON/`<details>` keep all rows.

---

## 7. Link classification

404/410 broken HIGH; 401/403 blocked; 405 method_not_allowed; 429 rate_limited; 5xx server_error; other 4xx client_error; status 0 + `network_failure` network_failure; `policy_denied` INFO; 2xx/3xx none; HEAD non-success + GET 200 none; healthy redirect chain LOW.

---

## 8. Readability

HTML: samples + closed details. Markdown: count + samples + one sample line + row count. JSON: full `evidence[]` + structured link fields when parseable. UI summarizes; downloads are complete.

---

## 9. Regression tests

`test_terminal_outcome.py` for the table in the clarification (including scanned < planned + ceiling → COMPLETED). Publish, 5-batch merge, link classes, GET 405→200, JSON 100-row evidence, renderer sample vs details. Keep fixture `MAX_PAGES_REACHED` → COMPLETED.

---

## 10. Acceptance criteria

1. Artifacts never `State: RENDERING`.
2. After save, DB / `report_state` / preview / artifact State agree; phase `complete`.
3. Informational ceilings/PSI/screenshots alone → COMPLETED.
4. `pages_scanned < pages_planned` alone → COMPLETED.
5. Capture/batch/agent/timeout gaps → PARTIAL.
6. Coverage agrees across HTML/MD/JSON/UI; site vs current-batch not mixed.
7. All COMPLETED batches contribute; evidence kept except exact `(page_url, summary)` dupes.
8. Link classes as §7; GET-after-HEAD unchanged.
9. Human reports sample; structured data complete.
10. No health score. No out-of-scope subsystem changes.
