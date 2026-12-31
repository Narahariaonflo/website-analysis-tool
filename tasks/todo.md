# Delivery sequence (locked)

Binding architecture: `tasks/intended-architecture.md`  
Gap matrix: `tasks/implementation-gap-matrix.md`

1. [x] Lock target architecture
2. [x] Update documentation to match (index + supersession banners + progress honesty)
3. [x] Create implementation gap matrix
4. [x] Fix current report layer — `tasks/report-layer-implementation-plan.md`
5. [x] Fix browser lifecycle / runtime — verified at source, test (294 passed, 3 live skips; 9 acceptance) and Docker-runtime level (2026-12-16, image `a1311dfcd47e`). Defect A (cross-run orphaning) and defect B (duplicate worker for one `run_id`) fixed via `RunSlotRegistry` keyed by `(run_id, loop)`. Two sequential 25-page TravisMathew runs: both COMPLETED 2/2 batches, one stable Chromium main PID per run, 0 Chromium and 0 drivers after each. Open (not Step 5): root cause of the one-off 14-min stall is unknown (did not recur); duplicate-run prevention / lease semantics untouched. Details: `docs/17_Implementation_Progress.md`.
6. [ ] Implement missing real tools (Lighthouse, LLM, robots, sitemap) — separate approved items. Done: robots.txt + sitemap discovery (2026-12-31); axe-core accessibility scan in page capture (2026-12-31). Open: Lighthouse, LLM.
7. [ ] Database migration (DOC-08)
8. [ ] Performance / adaptive concurrency — later, separate approval

Report-lifecycle notes that were awaiting architecture lock now belong to **step 4**, not an independent freeze. Out of step 4: crawl planner, batch size, ceiling, adaptive concurrency, real tools, schema.
