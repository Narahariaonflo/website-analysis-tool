# Operational Guardrails
## AI Website Health Orchestrator Agent

| Field | Value |
|---|---|
| Document ID | ORCA-GRD-011 |
| Version | 0.1 |
| Status | Approved |
| Scope | Read-only Website Analysis MVP |
| Upstream | `04_High_Level_Design.md`–`10_Security.md` (Approved) |
| Downstream | `13_Testing_Strategy.md`, `14_Deployment.md`, `15_Cost_Optimization.md` |
| Last updated | 2026-12-31 |
| Binding architecture | `tasks/intended-architecture.md` |

---

## 1. Purpose

This document defines enforceable safety, reliability, capacity, and cost boundaries. All values are named validated configuration. Business logic consumes typed policies through dependency injection and contains no numeric or string policy literals.

Scan-shape bindings from `tasks/intended-architecture.md`: omitted `max_pages` uses `MAX_PAGES_CEILING` (100); `PAGE_ANALYSIS_BATCH_SIZE` (20) is processing/persistence slice only, never the site cap; `PLANNING_TIMEOUT_SECONDS` is crawl planning; `RUN_TIMEOUT_SECONDS` is per inspection batch; `WEBSITE_RUN_TIMEOUT_SECONDS` is every batch of the site, counted after planning. `robots.txt` and sitemap discovery are implemented (§3.2). Adaptive concurrency is out of scope until step 8 is separately approved.

Guardrails must:

1. reject unsafe or unsupported work before resource allocation;
2. prevent one tenant/run/tool from exhausting capacity;
3. stop new work before a hard budget is exceeded;
4. preserve completed evidence and publish a transparent partial report where possible;
5. fail closed for security and evidence-integrity controls.

---

## 2. Policy precedence and changes

The effective value is the most restrictive applicable value:

1. system hard ceiling;
2. deployment/tenant policy;
3. accepted request preference;
4. remaining run budget.

Requests may reduce but never exceed policy. Invalid values return API `400 VALIDATION_ERROR`; unsupported preferences return `422 UNSUPPORTED_PREFERENCE`. Runtime exhaustion records a limitation and follows §12.

Default increases require Architecture, Security, Product, and Platform approval plus load/cost evidence. Emergency decreases may be applied operationally and must be audited.

---

## 3. Target and crawl guardrails

`10_Security.md` owns SSRF/address safety. This section owns crawl scope.

| Configuration | Default | Hard ceiling |
|---|---:|---:|
| `MAX_PAGES_PER_RUN` | 10 | `MAX_PAGES_CEILING` (100) |
| `MAX_PAGES_CEILING` | 100 | 100 |
| `PAGE_ANALYSIS_BATCH_SIZE` | 20 | 20 |
| `MAX_PARALLEL_PAGES_PER_RUN` | 2 | 4 |
| `MAX_CRAWL_DEPTH` | 2 | 4 |
| `MAX_DISCOVERED_URLS` | 200 | 1,000 |
| `NON_DOCUMENT_URL_EXTENSIONS` | css, js, map, woff, woff2, ttf, eot, png, jpg, jpeg, gif, svg, ico, webp, avif, mp4, mp3, pdf, zip, xml, json | named list |
| `NON_DOCUMENT_QUERY_PARAMETERS` | ical | named list |
| `MAX_REDIRECTS_PER_NAVIGATION` | 5 | 10 |
| `MAX_URL_LENGTH_BYTES` | 2,048 | 4,096 |
| `MAX_QUERY_PARAMETERS` | 25 | 50 |
| `CRAWLER_USER_AGENT` | `orca-link-discovery/1.0` | `product[/version]` |
| `ROBOTS_MAX_BYTES` | 512,000 | — |
| `ROBOTS_MAX_RULES` | 2,000 (distinct rules in the applied group) | — |
| `SITEMAP_MAX_BYTES` | 5,242,880 (also after gzip decompression) | — |
| `SITEMAP_MAX_DOCUMENTS` | 20 (`0` disables sitemaps) | — |
| `SITEMAP_MAX_DEPTH` | 2 (index nesting) | — |
| `SITEMAP_MAX_URLS` | 200 | — |
| `SITEMAP_TIMEOUT_SECONDS` | 60 (no new sitemap starts after it) | — |

Rules:

1. Seed URL is depth `0`; breadth-first discovery is deterministic. Same-depth HTTP link discovery may fetch in parallel up to `MAX_DISCOVERY_FETCHES_IN_FLIGHT`; child expansion uses parent order after the whole depth batch finishes, not completion order. One page `discover` failure records empty links for that URL and does not drop sibling successes. Target Policy still runs before each GET.
2. Crawl is same-origin by default: normalized scheme, host, and effective port.
3. `www`/apex and subdomains are distinct origins unless tenant policy explicitly permits them.
4. Fragments are removed; tracking parameters are removed by configured name list.
5. Canonical duplicate URLs share one page budget entry.
6. Non-HTTP(S), logout, delete, admin, account, cart/checkout, and configured path patterns are denied.
7. `robots.txt` is respected when choosing pages to crawl (§3.2). No override is implemented.
8. Sitemap discovery may add candidates but cannot bypass depth/page/policy limits (§3.2).
9. External link validation is enabled by default under Target Policy and HTTP-probe budget; a request may disable it only with an explicit report coverage limitation.
10. Every candidate and redirect passes Target Policy before network access, and policy is applied again at connection time (§3.1).
11. HTTP link discovery during planning honors `MAX_DISCOVERED_URLS`; the frontier must not be unbounded.
12. When the request omits `max_pages`, the run plans `min(eligible discovered pages, MAX_PAGES_CEILING)`. Inspection processes that queue in persisted batches of `PAGE_ANALYSIS_BATCH_SIZE` (default 20), never as one giant job of 100 pages. Request `max_pages` may not exceed `MAX_PAGES_CEILING`.
13. Malformed hrefs never fail planning or page capture (rule 14). They and non-document candidates (configured extensions such as CSS/fonts/scripts, or query names such as `ical`) are skipped with `analysis_run.candidate_skipped`. They do not consume page budget, are not HTML-fetched during planning, and do not fail the run. Target Policy still runs before any remaining GET. The submitted seed URL is not dropped by extension/query rules.
14. During browser capture, an href that cannot form a URL (bad brackets or port, no host) is kept out of link checks and the page is analysed normally. The run records `MALFORMED_LINKS_SKIPPED` (informational), and the broken-link agent, when enabled, reports each one as a low-severity `Malformed link` finding. At most 20 per page, 200 characters each, with URL credentials redacted.

### 3.1 Connection-time enforcement

`10_Security.md` §4 is the requirement. This is what the runtime does.

| Path | Enforcement |
|---|---|
| HTML discovery fetch, header probe, link check | Each connection resolves the host once, evaluates Target Policy, and dials the approved address. TLS still verifies the hostname. |
| `robots.txt` and sitemap fetch | Same pinned, policy-checked connection; every redirect hop is re-evaluated. |
| Their redirects | Followed by the application: every hop is re-evaluated (scheme, userinfo, port, domain, address). Automatic and non-HTTP(S) handlers are not installed. |
| Browser capture | Target Policy runs on the page URL before navigation. All page network traffic goes through an in-process loopback proxy that evaluates and pins each HTTP request and `CONNECT` tunnel, including navigation redirects, subresources, frames, popups, and loopback/link-local destinations. WebRTC is restricted from sending non-proxied UDP. |

- Each discovery HTML fetch, header probe, link check, `robots.txt` fetch, and sitemap fetch has one `HTTP_PROBE_TIMEOUT_SECONDS` deadline covering DNS, connect attempts, every redirect hop, headers, and body; a cut response is never used. One link check shares it between HEAD and the confirming GET. HEAD may use at most 70% of it, so a server that ignores HEAD can still be confirmed by GET; an answer to HEAD later than that is discarded, and a link GET cannot confirm in the time left is reported as a network failure. When a host has several addresses, each connect attempt gets a share of the time left (at least 2 s, never more than is left).
- A failed security header probe fails that agent task (the run ends `PARTIAL`) and no missing-header findings are made. The page's mixed-content, form, and secret findings are still reported.
- Denied addresses: anything not globally routable, plus multicast, reserved, site-local, IPv4-compatible/translated, `3fff::/20`, `192.88.99.0/24`, and the Azure platform address `168.63.129.16`. A DNS64 `64:ff9b::/96` answer is judged on its embedded IPv4 address.
- `MAX_REDIRECTS_PER_NAVIGATION` (0–10) applies to the three HTTP adapters and to the main document of a browser capture. The browser count is checked after the chain completes; each hop is still policy-checked as it happens. Subresource redirects are policy-checked but not counted.
- The browser and link/fetch/probe adapters ignore `HTTP_PROXY`/`HTTPS_PROXY`: workers need direct egress.
- `ALLOW_LOOPBACK_TARGETS` (local/test only) still admits the literal host `127.0.0.1` on any port, including as a redirect or subresource destination.
- The port allowlist applies to browser subresources too, so assets on other ports do not load.
- A denied capture ends with `TARGET_DENIED`, an over-long chain with `TOO_MANY_REDIRECTS`; neither is retried.

### 3.2 `robots.txt` and sitemaps

Planning reads `/robots.txt` on the seed origin, then sitemaps, before it discovers links. Matching follows RFC 9309: the groups naming the product token of `CRAWLER_USER_AGENT`, else `*`; longest rule wins, `Allow` wins a tie; `*` and `$` are supported.

A path is matched after dot segments are resolved, and a literal `*` or `$` in it matches `%2A` or `%24`. A URL must be allowed both as planned and as written (tracking parameters removed, query order and encoding kept). When rules apply, a URL whose path and query exceed 8,192 characters is treated as disallowed. Links that cannot be parsed are dropped from planning. A `robots.txt` or sitemap fetch that outlasts `PLANNING_TIMEOUT_SECONDS` is abandoned (§4).

| `robots.txt` result | Effect |
|---|---|
| 2xx | Rules apply. Over `ROBOTS_MAX_BYTES`, only complete lines within the limit are used. Rules past `ROBOTS_MAX_RULES` are ignored, so paths only they disallow can be crawled. Both report `ROBOTS_TXT_TRUNCATED`. |
| 4xx except 429 | No restrictions, no limitation. |
| 429, 5xx, network error, timeout, too many redirects | Only the submitted URL is audited; no links or sitemaps are followed (`ROBOTS_TXT_UNREACHABLE`, run `PARTIAL`). RFC 9309 would disallow the submitted URL too; it is audited because the requester named it. |
| Redirect refused by Target Policy | Same as unreachable (`ROBOTS_TXT_BLOCKED`). |
| Submitted URL disallowed | Nothing is crawled or captured; the run is `FAILED` (`ROBOTS_TXT_DISALLOWS_SEED`). |

`robots.txt` redirects may leave the origin; Target Policy still applies. Each fetch of `robots.txt` or a sitemap follows at most `MAX_REDIRECTS_PER_NAVIGATION` redirects under the single deadline of §3.1. It is retried under the shared retry policy. `SITEMAP_TIMEOUT_SECONDS` is checked before each sitemap, so the walk can exceed it by one sitemap's attempts.

Sitemaps:

1. Sources are the `Sitemap:` lines and `/sitemap.xml`. A missing `/sitemap.xml` is not reported. XML `urlset` and `sitemapindex` are read, plain or gzip; DTDs and nesting deeper than 32 elements are rejected as malformed; plain-text and feed sitemaps are not supported. At most `SITEMAP_MAX_DOCUMENTS` sitemap URLs are queued, however many the indexes list.
2. Sitemap files, their redirects, and listed URLs must share the seed's origin (scheme, host, port). Off-origin entries are dropped without being requested.
3. A sitemap URL disallowed by `robots.txt` is not fetched.
4. Listed URLs are deduplicated and pass the same path, extension, and Target Policy rules as links. They are depth-1 leaves that fill only the page slots left after linked pages; planning does not fetch them to find more links. `max_depth=0` skips sitemaps.
5. Every sitemap limitation is informational and never becomes a finding.

Not covered by `robots.txt` today: redirect destinations during HTML discovery and browser capture, link checks, header probes, and browser subresources. `Crawl-delay` is ignored. Link discovery still requests denied path prefixes (rule 6), which are excluded from the plan.

### 3.3 Automated accessibility (axe-core)

When the accessibility agent is enabled, axe-core **4.14.1** (vendored, MPL-2.0) runs once per captured page on the **same Playwright page** after DOM and screenshot capture. There is no second Chromium per page and no separate navigation.

| Setting | Default | Rule |
|---|---|---|
| `ACCESSIBILITY_SCAN_TIMEOUT_SECONDS` | 20 | One asyncio budget per page for load wait + CDP isolated-world injection + `axe.run` |
| `ACCESSIBILITY_LOAD_WAIT_SECONDS` | 5 | Bounded `load` wait before the scan; failure records `ACCESSIBILITY_PAGE_NOT_FULLY_LOADED` |
| `ACCESSIBILITY_MAX_NODES_PER_RULE` | 10 | Violation nodes persisted per rule; overflow adds `ACCESSIBILITY_FINDINGS_TRUNCATED:{rule}` |
| `ACCESSIBILITY_MINIMUM_IMPACT` | `minor` | Findings floor: `minor`, `moderate`, `serious`, or `critical` |

Engine behaviour:

1. Injection uses CDP `Page.createIsolatedWorld` so page CSP and hostile `window.axe` cannot block or forge results.
2. Tags: `wcag2a`, `wcag2aa`, `wcag21a`, `wcag21aa`, `wcag22aa`, `best-practice`. Rule `no-autoplay-audio` is disabled (requires media preload).
3. `iframes: false` — cross-frame content is not scanned; `frame-tested` becomes `ACCESSIBILITY_FRAMES_NOT_SCANNED`.
4. Capture-stage scan failures return a structured `failure_code` on the evidence snapshot; the accessibility agent records `{code}:{page_url}` and the run is `PARTIAL` while other agents keep their findings.
5. Every successful accessibility report includes `ACCESSIBILITY_AUTOMATED_ONLY_NOT_MANUAL_WCAG`. Descriptions state that findings are automated axe output, not a manual WCAG assessment.

Manual checks still required: keyboard focus order and operability, screen-reader review, alt-text and label **quality**, captions/transcripts, reflow/zoom at 200%, motion preferences, and error-recovery UX.

### 3.4 Sampled performance (Lighthouse)

When the performance agent is enabled, ORCA measures **LCP**, **CLS**, and **INP** only where Lighthouse reports a numeric value. There are no invented performance scores.

| Setting | Default | Rule |
|---|---|---|
| `LIGHTHOUSE_TIMEOUT_SECONDS` | 120 | One CLI subprocess budget per sampled page |
| `MAX_LIGHTHOUSE_CALLS_PER_RUN` | 10 | Maximum sampled pages measured per run (seed first, then planned breadth-first order) |
| `MAX_LIGHTHOUSE_TASKS_PER_RUN` | 1 | At most one Lighthouse CLI process at a time per worker |
| `LIGHTHOUSE_CLI_COMMAND` | `npx` | Executable used to invoke Lighthouse (`npx --yes lighthouse …`) |

Behaviour:

1. Planning stores `lighthouse_measured_urls` on the run; omitted planned pages add informational `LIGHTHOUSE_PAGES_OMITTED:{count}`.
2. The performance agent runs only on sampled URLs; other pages skip Lighthouse entirely.
3. Lighthouse uses its own headless Chromium (serialized). Playwright capture continues to use one Chromium per run with parallel captures fixed at 2.
4. Tool failures add `LIGHTHOUSE_AUDIT_FAILED:{code}:{page_url}`; the run may be `PARTIAL` while other agents finish. Budget denial and missing metrics are informational (`LIGHTHOUSE_BUDGET_EXHAUSTED`, `LIGHTHOUSE_NO_REPORTED_METRICS`).
5. Raw Lighthouse JSON is persisted under the run artifact prefix when an audit completes.

Dispatcher claim: one unreadable persisted run payload is marked `FAILED` (`run payload unreadable`) without aborting the poll loop; the next queued run is claimed. ISO timestamps with 1–6 fractional-second digits are accepted.

---

## 4. Run and task timeouts

| Configuration | Default |
|---|---:|
| `RUN_TIMEOUT_SECONDS` | 900 (per inspection batch) |
| `PLANNING_TIMEOUT_SECONDS` | 300 (`robots.txt`, sitemaps, and link discovery together) |
| `WEBSITE_RUN_TIMEOUT_SECONDS` | 3600 (all batches + final aggregation; starts after planning) |
| `QUEUE_WAIT_TIMEOUT_SECONDS` | 120 |
| `PAGE_NAVIGATION_TIMEOUT_SECONDS` | 30 |
| `HTTP_PROBE_TIMEOUT_SECONDS` | 10 |
| `STANDARD_AGENT_TASK_TIMEOUT_SECONDS` | 60 |
| `ACCESSIBILITY_SCAN_TIMEOUT_SECONDS` | 20 |
| `LIGHTHOUSE_TIMEOUT_SECONDS` | 120 |
| `PSI_TIMEOUT_SECONDS` | 20 |
| `LLM_TIMEOUT_SECONDS` | 30 |
| `REPORT_RENDER_TIMEOUT_SECONDS` | 60 |
| `ARTIFACT_OPERATION_TIMEOUT_SECONDS` | 15 |

1. Deadlines use a monotonic clock.
2. Child deadline never exceeds the run deadline; Lighthouse uses its dedicated 120-second task class rather than the standard-agent timeout.
3. Timeout cancels affected work and releases leases/reservations in `finally` paths.
4. Per-batch `RUN_TIMEOUT` stops that batch and persists completed pages in it (`PARTIAL`/`RUN_TIMEOUT` when any site evidence exists; `FAILED` if none). `WEBSITE_RUN_TIMEOUT` stops scheduling **new** batches and finalizes from completed batches (`WEBSITE_RUN_TIMEOUT` limitation).
5. When `PLANNING_TIMEOUT_SECONDS` passes, planning stops waiting, starts no further fetch, and plans from what it has (`PLANNING_TIMEOUT`). The run is inspected and ends `PARTIAL`, or `FAILED` if nothing can be captured. Without `robots.txt` in time only the submitted URL is planned. A max-depth page whose links are cut records nothing, since they could not add pages. A fetch already in flight, including its DNS lookup and connect attempts, ends at the planning deadline or its own `HTTP_PROBE_TIMEOUT_SECONDS`, whichever comes first. The planner's Target Policy checks resolve each host once, under the same deadline; connections still resolve and check every time. An OS DNS lookup cannot be interrupted, so its thread is abandoned. The DNS lookup in run validation, before planning, has no deadline. Lease handling is unchanged.
6. Security validation and report integrity timeout fail closed.
7. Operator UI polls until a terminal state. `RUN_TIMEOUT_SECONDS + PAGE_NAVIGATION_TIMEOUT_SECONDS` is a status-copy threshold, not a client abort. `QUEUE_WAIT_TIMEOUT_SECONDS` is not an analysis deadline.
8. A claimed lease is heartbeated for the full processing lifetime at about half `lease_seconds`. Default `lease_seconds` is 300. The dispatcher must not block the poll loop on one in-process scan.

---

## 5. Retry policy

| Configuration | Default |
|---|---:|
| `MAX_RETRIES_PER_OPERATION` | 2 |
| `RETRY_BASE_DELAY_MS` | 500 |
| `RETRY_MAX_DELAY_MS` | 5,000 |
| `RETRY_JITTER_RATIO` | 0.20 |
| `MAX_RETRY_AFTER_SECONDS` | 30 |

Maximum attempts are one initial attempt plus retries. Exponential backoff uses full configured jitter.

Retryable: connection reset, transient DNS failure after safe revalidation, timeout when deadline remains, HTTP `408`/`429`, provider throttling, and HTTP `5xx` where operation is idempotent.

Terminal: validation/policy denial, authentication/authorization failure, most HTTP `4xx`, schema failure, deterministic analyzer failure, budget denial, secret-masking failure, and artifact-integrity failure.

Each retry rechecks deadline, policy, and budget; consumes budget; preserves task lineage; and records a safe reason. Nested adapters must not independently multiply retries.

---

## 6. Concurrency and queue limits

| Configuration | Default |
|---|---:|
| `MAX_ACTIVE_RUNS_PER_TENANT` | 2 |
| `MAX_QUEUED_RUNS_PER_TENANT` | 10 |
| `MAX_PARALLEL_PAGES_PER_RUN` | 2 |
| `MAX_AGENT_TASKS_IN_FLIGHT_PER_RUN` | 8 |
| `MAX_BROWSER_CONTEXTS_PER_RUN` | 2 |
| `MAX_LIGHTHOUSE_TASKS_PER_RUN` | 1 |
| `MAX_PSI_CALLS_IN_FLIGHT_PER_RUN` | 2 |
| `MAX_HTTP_PROBES_IN_FLIGHT_PER_RUN` | 10 |
| `MAX_DISCOVERY_FETCHES_IN_FLIGHT` | 8 |
| `PAGE_ANALYSIS_BATCH_SIZE` | 20 |
| `MAX_LLM_CALLS_IN_FLIGHT_PER_RUN` | 1 |

Global limits are validated deployment configuration; proposed `14_Deployment.md` values become binding only when that document is approved.

Queues are bounded and tenant-fair. No unbounded task creation is allowed. A run acquires capacity immediately before work and releases it on every terminal path. Browser and Lighthouse capacity take priority over optional PSI/AI work. `MAX_DISCOVERY_FETCHES_IN_FLIGHT` bounds HTML GETs during planning only; it is not `MAX_HTTP_PROBES_IN_FLIGHT_PER_RUN` (broken-link probes).

Live agent-task progress is stored in `run.summary.agent_task_progress` through `save_run` payload/version updates only. Heartbeats must keep using lease-column UPDATE without incrementing `version`. Status must not derive `agent_tasks_completed` as `pages_scanned × enabled_agents`.

Browser capture failures must log Playwright exception type, message, traceback, stage, attempt, active capture count, configured concurrency, and browser connected state. They must not be reduced to the machine code `BROWSER_CAPTURE_FAILED` alone. `PlaywrightBrowserAdapter` is process-scoped; its asyncio lock and Chromium session must be rebound to the running event loop because local/API `asyncio.run` per scan creates a new loop. `MAX_PARALLEL_PAGES_PER_RUN` remains 2 until that capture path is healthy.

---

## 7. Per-run cost and resource budgets

| Configuration | Default hard limit |
|---|---:|
| `MAX_PAGES_PER_RUN` | 100 |
| `MAX_BROWSER_MINUTES_PER_RUN` | 60 |
| `MAX_LIGHTHOUSE_CALLS_PER_RUN` | 10 |
| `MAX_PSI_CALLS_PER_RUN` | 10 |
| `MAX_HTTP_PROBES_PER_RUN` | 800 |
| `MAX_SCREENSHOTS_PER_RUN` | 100 |
| `MAX_LLM_CALLS_PER_RUN` | 10 |
| `MAX_LLM_TOKENS_PER_RUN` | 50,000 |
| `MAX_ARTIFACT_BYTES_PER_RUN` | 104,857,600 |

Optional PSI is disabled by default even when credentials exist: `PSI_ENABLED=false`. AI fallback is governed by `09_AI_Architecture.md`.

The Cost Governor uses atomic reserve → consume/reconcile → release operations:

1. reserve the initial run envelope before crawl planning, then reserve worst-case incremental cost before each task;
2. deny when reservation could exceed remaining budget;
3. record actual usage and release surplus;
4. make repeated reconciliation idempotent by task ID;
5. retain usage for audit even when a task fails.

---

## 8. Evidence and payload bounds

| Configuration | Default |
|---|---:|
| `MAX_API_REQUEST_BYTES` | 16,384 |
| `MAX_HTTP_RESPONSE_BYTES` | 5,242,880 |
| `MAX_DOM_SNAPSHOT_BYTES` | 2,097,152 |
| `MAX_TOOL_OUTPUT_BYTES` | 10,485,760 |
| `MAX_SCREENSHOT_BYTES` | 2,097,152 |
| `CAPTURE_SCREENSHOTS` | true (viewport PNG evidence; agents and the operator HTML report do not require it) |
| `MAX_CONSOLE_EVENTS_PER_PAGE` | 500 |
| `MAX_NETWORK_EVENTS_PER_PAGE` | 1,000 |
| `MAX_EVIDENCE_SUMMARY_CHARS` | 2,000 |
| `REPORT_AFFECTED_URL_SAMPLE_SIZE` | 5 (human report samples; full URLs stay on findings and JSON preview) |

Oversized streams are terminated without full buffering. Truncation is explicit in evidence metadata and reports. A finding cannot cite discarded content. Screenshots are captured per planned page until `MAX_SCREENSHOTS_PER_RUN`, which is at least `PAGE_ANALYSIS_BATCH_SIZE`. Exhaustion records `SCREENSHOT_BUDGET_EXHAUSTED` and continues the run; it is not a failure.

---

## 9. API rate limits

Defaults are per authenticated tenant; a lower per-subject limit may also apply.

| Route class | Default |
|---|---:|
| Submit analysis | 10 requests/minute |
| Status/preview reads | 60 requests/minute |
| Report downloads | 20 requests/minute |
| Concurrent report streams | 5 |

The API returns `429 RATE_LIMITED` with a bounded `Retry-After`. Clients should poll no faster than every two seconds. Rate-limit storage must be shared in multi-instance production deployments.

---

## 10. Agent capability guardrails

1. Enabled agents must be a non-empty subset of the approved registry.
2. Default registry enables all required MVP agents.
3. Agents receive immutable scoped tasks and only assigned ports.
4. Browser actions remain read-only per Security; page content cannot request actions.
5. Tools cannot bypass target, budget, timeout, or artifact policies.
6. LLM output cannot add findings/evidence or change authoritative severity.
7. A disabled optional provider degrades predictably without adapter import/runtime failure.
8. No dynamic plugin loading or page-supplied code execution is allowed.

---

## 11. Finding and report guardrails

1. Every finding has valid URL, fingerprint, confidence, and at least one persisted evidence reference.
2. Unknown severity/category/evidence types are rejected.
3. Duplicate fingerprints merge deterministically without duplicating evidence.
4. Secret masking must succeed before persistence and rendering.
5. Health score is deterministic and bounded `0`–`100`.
6. AI narrative references only existing finding IDs.
7. `PARTIAL` reports state omitted pages/agents, exhausted limits, and failed tools.
8. Reports publish atomically in both required formats with checksums.

---

## 12. Exhaustion and degradation behavior

| Condition | Required behavior |
|---|---|
| Request exceeds configured limit | Reject before run creation |
| Tenant active capacity reached | Queue within bound; otherwise `429` |
| Page/depth/discovery limit reached | Stop discovery; continue planned work |
| Optional PSI/AI budget exhausted | Use deterministic fallback; disclose if material |
| Screenshot/tool budget exhausted | Skip new optional artifact; preserve valid findings |
| Browser/run deadline exhausted | Stop new work; aggregate completed evidence |
| One agent exhausts retries | Record failure; continue independent work |
| Security or masking guard fails | Quarantine affected data; safe remainder may publish `PARTIAL` |
| Unrecoverable crawl/planning failure | `FAILED`; no report/download |
| No usable evidence | `FAILED`; no report |
| Usable evidence with material gaps | `PARTIAL`; publish limitations |

Budget exhaustion is never silently converted to success.

---

## 13. Configuration validation and observability

Startup fails when values are missing, malformed, non-positive where required, exceed ceilings, or violate relationships (for example, page parallelism exceeding browser contexts).

Configuration layers are immutable for an accepted run; the applied policy version and limits are recorded. Logs and metrics include safe tenant/run/task IDs, policy version, reservations, actual usage, denials, queue delay, retries, timeouts, and exhaustion reason. They exclude content, tokens, secrets, and raw query values.

Alerts cover repeated target denials, queue saturation, timeout/retry spikes, budget exhaustion, reconciliation mismatch, and approaching global capacity.

---

## 14. Required tests

Required suites:

- boundary/property tests at below/equal/above every limit;
- deterministic breadth-first crawl and canonical deduplication;
- same-origin, path denial, robots, redirect, and Target Policy composition;
- deadline propagation with fake clocks;
- retry classification/backoff/jitter and retry-storm prevention;
- atomic concurrent reservation, idempotent reconciliation, and no overspend;
- semaphore/queue release on success, exception, timeout, and cancellation;
- tenant fairness and API rate limiting;
- streaming truncation/memory bounds;
- graceful `PARTIAL`/`FAILED` outcome matrix;
- configuration startup rejection and policy-version persistence.

Guardrail and governor modules require at least 95% branch coverage; overall project target remains at least 90%.

---

## 15. Implementation reconciliation

After approval:

1. expand typed Settings and `config/defaults.json` to this approved schema;
2. separate request defaults from immutable hard ceilings;
3. replace the provisional Cost Governor with atomic budget accounting;
4. implement shared retry/deadline policies and bounded coordinators;
5. expose safe `422`/`429` errors and report limitations;
6. do not implement browser/provider work until these controls have tests.

---

## Document approval

| Role | Name | Decision | Date |
|---|---|---|---|
| Software Architecture | | Approved | 2026-08-06 |
| Security | | Approved | 2026-08-06 |
| Product | | Approved | 2026-08-06 |
| Engineering | | Approved | 2026-08-06 |
| DevOps / Platform | | Approved | 2026-08-06 |
| QA | | Approved | 2026-08-06 |
