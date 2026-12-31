# Plan: report lifecycle, coverage, link classification

**Superseded** by [`report-layer-implementation-plan.md`](report-layer-implementation-plan.md) (approved 2026-09-22). Kept for history. Do not implement from this file.

Do **not** change `MAX_PARALLEL_PAGES_PER_RUN`, `PAGE_ANALYSIS_BATCH_SIZE`, crawl/discovery, or adaptive concurrency.

## Understanding

Latest TravisMathew scan `0ad80434` captured and analyzed **100/100** pages in **5 completed batches of 20**. Capture is no longer the problem. The published HTML/Markdown fail HLD §15.3 / FR-22 because:

1. Reports are rendered while `run.state` is `RENDERING`, then `finalize()` moves the DB to `PARTIAL`. Artifacts stay frozen at `State: RENDERING`.
2. Hitting `MAX_PAGES_REACHED` / `MAX_DEPTH_REACHED` is treated as a material gap, so a fully executed 100-page job is `PARTIAL` with “partial analysis due to agent or coverage limitations”.
3. There is no Scan Coverage section. Batch timings (`pages_completed` / `pages_failed`) and `agent_task_progress` exist on the run but are omitted from HTML/MD/JSON preview.
4. Site merge **does** load all five batch JSON files (51 batch findings → 12 fingerprints). The “small subset” is aggressive fingerprinting (`category|signal`, e.g. `broken_link|status_403`) plus evidence merge keyed only on **source** `page_url` (one 403 target kept per page).
5. Any `status >= 400` or `0` is titled “Broken link detected” / HIGH. On this site that includes 403 CDN blocks, 405 HEAD-not-allowed, 429 self-probes, and status 0 network/policy failures.
6. Markdown/HTML dump the full affected-URL list on every finding (~100 URLs × 12 findings). JSON preview keeps only `evidence[0]`.
7. No findings are dropped at aggregation; they are collapsed. We must not hide classes of issues to “clean” the report.

## Decisions to lock

1. **Artifact state:** Render **after** `finalize()`, or pass the terminal state into the renderer. Published HTML/MD/`aggregation_phase` must show `COMPLETED` or `PARTIAL`, never `RENDERING`. API `report_ready` already true when artifacts exist.
2. **COMPLETED vs PARTIAL:** `COMPLETED` when every planned page was captured/analyzed, all batches completed, no agent failures, no run/website timeout. Keep `MAX_PAGES_REACHED`, `MAX_DEPTH_REACHED`, `PSI_DISABLED_BY_DEFAULT` as **limitations**, not failure reasons. `PARTIAL` only for capture failures, failed/incomplete batches, agent failures, or timeouts. Align LLD §5 / process-run rules. Do not invent a health score (UI rule).
3. **Coverage section (HTML, Markdown, JSON preview):** planned pages; captured/analyzed; capture failures; batches completed/total; batch size; each batch `index: completed/planned` (e.g. `1: 20/20` … `5: 20/20`); agent tasks completed/failed/skipped. Source: `coverage`, `inspection_batches[].timing`, `agent_task_progress`, `PAGE_ANALYSIS_BATCH_SIZE`.
4. **Aggregation:** Keep fingerprint merge. Add a regression test that N batch artifacts with distinct fingerprints all appear in the final set. Change merge key so extra evidence on the same source page is **not** dropped (`page_url` + target/summary). Broken-link fingerprint includes **normalized target** (LLD locator) so distinct URLs are distinct findings, then the **report** summarizes occurrences.
5. **Link classes (not confirmed broken unless evidence says so):**
   - confirmed broken: 404, 410, and similar gone resources
   - blocked: 403, 401
   - rate_limited: 429
   - method_not_allowed: 405 (HEAD-only is not enough; one GET retry in the link adapter before classifying)
   - network_failure: transport/`status_code == 0` from URLError/timeout (not policy deny)
   - policy_denied: Target Policy reject (today also `0`)
   - server_error: 5xx
   - client_error: other 4xx (e.g. 400) unless later mapped
   Distinct title/signal/severity (confirmed broken stays HIGH; blocked/rate_limited/405/network are not “Broken link detected”). Still emit findings — do not hide.
6. **Affected URLs in human reports:** count + sample (`REPORT_AFFECTED_URL_SAMPLE_SIZE`, default 5) + “full list in structured details”. Full ordered URLs remain on the finding (`evidence`, `affected_urls_by_fingerprint`). JSON preview: `affected_url_count`, `affected_url_samples`, `evidence` rows with source, target (when present), status/error. HTML `<details>` closed by default for the full list.
7. **Per finding always:** evidence summaries, source URL, target URL (links), status/error, affected-page count. Renderer must not show only `evidence[0]` without the count.

## Implementation (after approval)

Docs first: `docs/05_Low_Level_Design.md` (publish-after-finalize; informational ceilings; coverage section; evidence merge key; locator in fingerprint), `docs/06_API_Specification.md` (preview coverage + affected summary), `docs/07_Agent_Architecture.md` / M12 (link classes + GET-on-405), `docs/11_Guardrails.md` (sample size named config), `docs/17_Implementation_Progress.md`.

Code (minimal, DI, no crawl/concurrency knobs):

| Area | Files |
|---|---|
| Lifecycle | `publish_run_report.py`, `process_analysis_run.py` (`_INFORMATIONAL_LIMITATIONS`, `aggregation_phase=complete`) |
| Coverage model | new small composer under `application/` (LLD ReportCompositionService); `report_renderer.py`; `get_run_status` / `dto` if status should expose `pages_failed` |
| Preview/UI | `app.py` preview; `home.js` coverage block (Impeccable before UI markup) |
| Aggregation | `finding_aggregation.py` (evidence identity); `finding_factory.py` (optional locator); `aggregate_inspection_batches.py` (persist `scan_coverage`) |
| Links | `broken_link_agent.py`; `http_link_check.py` + `LinkCheckResult` classification; tests `test_console_and_broken_link_agents.py`, `test_cached_link_check.py` |
| Tests | publish renders terminal state; coverage section; all batches merge; 403/405/429/0 not confirmed broken; URL sample + full list in details; evidence not dropped per source page |

Config: `report_affected_url_sample_size` in `defaults.json` / settings / validation. Batch size stays 20.

## Edge cases

- 100/100 planned, depth/pages ceiling: `COMPLETED` + limitations, not `PARTIAL`.
- 95 captured / 5 failed: `PARTIAL` + batch lines like `3: 15/20` + capture-failure count.
- Same target 403 on 100 pages: one blocked finding, count 100, 5 samples, full list in details, 100 evidence rows.
- 405 HEAD then GET 200: no broken/405 finding for that target.
- Policy deny vs timeout both used to be `0`: split classes.
- JSON preview and HTML download must agree on state and coverage.
- Do not shrink crawl or skip agents to shorten the report.

## Risks

- Fingerprint+locator increases finding count (many unique targets). That is correct; summarization is the readability fix.
- GET-on-405 adds probes (still under existing HTTP probe budget / cache). Not a crawl change.
- Changing COMPLETED rules needs acceptance tests that previously asserted PARTIAL on `MAX_PAGES_REACHED` (fixture stories).
- Renderer growth: extract composer so files stay near 300 lines.

## Verification (after implementation)

Unit/integration as above, then a **fresh 100-page TravisMathew** scan. Compare: artifact state terminal; coverage 100 planned / captured / 0 failed / 5/5 batches of 20 / 800 agent tasks; batch lines 20/20; findings include classified links not blanket “broken”; samples not 100-URL walls; structured details still have full URLs and evidence. No concurrency or batch-size change.

## Out of scope

Adaptive concurrency, raising parallel pages, changing batch size or page/depth ceilings, fake 0–100 health score, hiding findings.
