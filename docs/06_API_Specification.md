# API Specification
## AI Website Health Orchestrator Agent

| Field | Value |
|---|---|
| Document ID | ORCA-API-006 |
| Version | 0.1 |
| Status | Approved |
| Scope | Read-only Website Analysis MVP |
| Upstream | `02_User_Stories.md`, `04_High_Level_Design.md`, `05_Low_Level_Design.md` (Approved) |
| Downstream | `07_Agent_Architecture.md`, `08_Database_Design.md`, `10_Security.md`, `13_Testing_Strategy.md` |
| Last updated | 2026-12-31 |
| Binding architecture | `tasks/intended-architecture.md` |

---

## 1. Purpose and decisions

This document defines the public HTTP API for submitting an analysis, tracking progress, previewing results, and downloading immutable HTML or Markdown reports. Batch/progress fields, omitted `max_pages` = ceiling, and published report terminal state follow `tasks/intended-architecture.md`. `PAGE_ANALYSIS_BATCH_SIZE` is not the site page cap.

1. MVP uses a versioned JSON API under `/api/v1`.
2. Scan execution is asynchronous; creation returns `202 Accepted`.
3. The minimal UI is a thin API consumer.
4. Tenant identity comes from authenticated server context, never a request `tenant_id`.
5. Raw evidence packages and general artifact-download APIs are out of scope.
6. No Git, patch, PR, deploy, or website-mutation routes exist.

Identity-provider details belong to `10_Security.md`; limit defaults belong to `11_Guardrails.md`.

---

## 2. Conventions

| Concern | Contract |
|---|---|
| API media type | `application/json` |
| Versioning | URI: `/api/v1` |
| IDs | Server-generated UUID strings |
| Timestamps | UTC ISO 8601 |
| Fields | `snake_case`; unknown request fields rejected |
| Authentication | `Authorization: Bearer <token>`; validation defined in Security |
| Correlation | Response `X-Correlation-ID`; valid client value may be propagated |
| Downloads | `text/html` or `text/markdown` plus attachment disposition |

All tenant data requires authorization against authenticated tenant context and requested `run_id`.

### 2.1 Enumerations

| Type | Values |
|---|---|
| Run state | `ACCEPTED`, `VALIDATING`, `PLANNING`, `RUNNING`, `AGGREGATING`, `RENDERING`, `COMPLETED`, `PARTIAL`, `FAILED` |
| Device | `desktop`, `mobile` |
| Agent | `seo`, `performance`, `latency`, `broken_link`, `console`, `html`, `security`, `accessibility` |
| Severity | `critical`, `high`, `medium`, `low`, `info` |
| Report format | `html`, `markdown` |
| Evidence kind | `metric`, `response`, `dom`, `console`, `screenshot`, `tool_output` |

Reports are available only for terminal states `COMPLETED` and `PARTIAL`.

---

## 3. Endpoint summary

| Method | Path | Purpose | Success |
|---|---|---|---|
| `POST` | `/api/v1/analysis-runs` | Submit analysis | `202` |
| `GET` | `/api/v1/analysis-runs/{run_id}` | Get state/progress | `200` |
| `GET` | `/api/v1/analysis-runs/{run_id}/report` | Preview report | `200` |
| `GET` | `/api/v1/analysis-runs/{run_id}/reports/{format}` | Download report | `200` |

Cancellation, run listing/deletion, and raw artifacts are not defined for MVP.

---

## 4. Submit analysis

### `POST /api/v1/analysis-runs`

```json
{
  "target_url": "https://example.com/",
  "scan_preferences": {
    "max_pages": 10,
    "max_depth": 2,
    "device_profile": "desktop",
    "enabled_agents": ["seo", "performance", "broken_link"],
    "check_external_links": true
  }
}
```

| Field | Required | Validation |
|---|---|---|
| `target_url` | Yes | Absolute HTTP(S); policy validation occurs before any fetch |
| `scan_preferences` | No | Omitted properties use approved server config |
| `max_pages` | No | Positive integer at most `MAX_PAGES_CEILING` (100). Omitted or null means auto: after discovery, scan `min(eligible pages, MAX_PAGES_CEILING)`. Inspection still runs in `PAGE_ANALYSIS_BATCH_SIZE` (20) persisted batches with up to `MAX_PARALLEL_PAGES_PER_RUN` concurrent captures. Never default to `1` or to the standard-profile `MAX_PAGES` of `10`. |
| `max_depth` | No | Non-negative integer within guardrail |
| `device_profile` | No | Enumeration value |
| `enabled_agents` | No | Unique non-empty supported subset |
| `check_external_links` | No | Boolean; default defined by Guardrails |

`202 Accepted`:

```json
{
  "run_id": "8fd489b8-7232-44fa-a95c-93baf6f265c3",
  "state": "ACCEPTED",
  "target_url": "https://example.com/",
  "applied_preferences": {"max_pages": 10, "max_depth": 2},
  "created_at": "2026-08-06T10:30:00Z",
  "links": {"status": "/api/v1/analysis-runs/8fd489b8-7232-44fa-a95c-93baf6f265c3"}
}
```

The response returns effective preferences. When `max_pages` was omitted, `applied_preferences.max_pages` is `MAX_PAGES_CEILING` until planning finishes; `GET` status `progress.pages_planned` is the actual queued count. Status also reports `current_batch`, `batches_completed`, and `batches_total`. Acceptance does not imply target approval or scan success.

Operator UI clients must poll status until a terminal state (`COMPLETED`, `PARTIAL`, `FAILED`). A shorter client deadline is not a server timeout.

---

## 5. Get run status

### `GET /api/v1/analysis-runs/{run_id}`

```json
{
  "run_id": "8fd489b8-7232-44fa-a95c-93baf6f265c3",
  "state": "RUNNING",
  "progress": {
    "pages_planned": 100,
    "pages_completed": 37,
    "agent_tasks_planned": 800,
    "agent_tasks_completed": 296,
    "agent_tasks_failed": 0,
    "agent_tasks_skipped": 0,
    "findings_count": 7,
    "current_batch": 2,
    "batches_completed": 1,
    "batches_total": 5,
    "aggregation_phase": "idle",
    "current_batch_agent_tasks_planned": 160,
    "current_batch_agent_tasks_completed": 136
  },
  "coverage": {
    "pages_discovered": 183,
    "pages_eligible": 168,
    "pages_scanned": 37
  },
  "limitations": [],
  "agent_failures": [],
  "failure": null,
  "created_at": "2026-08-06T10:30:00Z",
  "updated_at": "2026-08-06T10:31:12Z",
  "links": {
    "self": "/api/v1/analysis-runs/8fd489b8-7232-44fa-a95c-93baf6f265c3"
  }
}
```

`progress.current_batch`, `batches_completed`, `batches_total`, and `aggregation_phase` (`idle` / `merging` / `rendering` / `done`) describe batched inspection. `agent_tasks_planned` is the **site-wide** matrix (`pages_planned × enabled agents`). `agent_tasks_completed`, `agent_tasks_failed`, and `agent_tasks_skipped` are cumulative terminals from real agent execution (never `pages_scanned × enabled_agents`) and include completed batches plus the in-flight batch. `current_batch_agent_tasks_planned` / `current_batch_agent_tasks_completed` are the current batch only. Coverage counters are site-wide.

Target Policy also applies to redirects and browser traffic after acceptance. A refused destination is not contacted and the response schema is unchanged: a page whose capture is refused counts as failed capture, and `limitations` carries `TARGET_DENIED` (or `TOO_MANY_REDIRECTS`) without the refused address. A seed URL that only redirects to a refused destination ends the run as `FAILED`.

Crawl-input limitation codes (`docs/11_Guardrails.md` §3.2):

| Code | Meaning | Terminal effect |
|---|---|---|
| `ROBOTS_TXT_DISALLOWS_SEED` | The submitted URL is disallowed | `FAILED`, message `robots.txt disallows the submitted URL` |
| `ROBOTS_TXT_UNREACHABLE` | `robots.txt` could not be retrieved; only the submitted URL was audited | `PARTIAL` |
| `ROBOTS_TXT_BLOCKED` | `robots.txt` led to a destination Target Policy refuses; only the submitted URL was audited | `PARTIAL` |
| `ROBOTS_TXT_TRUNCATED` | Rules beyond the size limit were not read | Informational |
| `ROBOTS_DISALLOWED_URLS_SKIPPED` | Candidate URLs were not crawled because of `robots.txt` (disallowed or unavailable) | Informational |
| `SITEMAP_UNAVAILABLE` | A sitemap could not be retrieved | Informational |
| `SITEMAP_MALFORMED` | A sitemap or listed URL could not be parsed | Informational |
| `SITEMAP_BLOCKED` | A sitemap led to a destination Target Policy refuses | Informational |
| `SITEMAP_REDIRECT_REFUSED` | A sitemap redirected off-origin or to a disallowed URL | Informational |
| `SITEMAP_OFF_DOMAIN_SKIPPED` | Off-origin sitemaps or URLs were ignored | Informational |
| `SITEMAP_TOO_LARGE` | A sitemap exceeded the size limit | Informational |
| `SITEMAP_LIMIT_REACHED` | A document, depth, URL, or time ceiling stopped sitemap processing | Informational |
| `PLANNING_TIMEOUT` | The planning time budget ran out; the crawl plan is incomplete | `PARTIAL`, message `timeout during the analysis`; `FAILED` if nothing could be captured |
| `MALFORMED_LINKS_SKIPPED` | A captured page had hrefs that are not valid URLs; they were not checked | Informational |

Performance limitation codes (`docs/11_Guardrails.md` §3.4) when the performance agent is enabled:

| Code | Meaning | Terminal effect |
|---|---|---|
| `LIGHTHOUSE_PAGES_OMITTED:{count}` | More pages were planned than the Lighthouse sample budget | Informational |
| `LIGHTHOUSE_BUDGET_EXHAUSTED` | Cost governor denied another Lighthouse reservation | Informational |
| `LIGHTHOUSE_NO_REPORTED_METRICS` | Lighthouse completed but reported no numeric LCP/CLS/INP | Informational |
| `LIGHTHOUSE_AUDIT_FAILED:{code}:{page_url}` | Lighthouse CLI could not produce an audit for that page | `PARTIAL` |

`scan_coverage` includes `lighthouse_measured_urls` listing pages that received a Lighthouse measurement.

Accessibility limitation codes (`docs/11_Guardrails.md` §3.3) when the accessibility agent is enabled:

| Code | Meaning | Terminal effect |
|---|---|---|
| `ACCESSIBILITY_SCAN_UNAVAILABLE` | The vendored axe engine could not be loaded | `PARTIAL` (`{code}:{page_url}`) |
| `ACCESSIBILITY_SCAN_TIMEOUT` | axe-core did not finish inside the scan budget | `PARTIAL` (`{code}:{page_url}`) |
| `ACCESSIBILITY_SCAN_FAILED` | axe-core threw or returned an error during the page capture | `PARTIAL` (`{code}:{page_url}`) |
| `ACCESSIBILITY_AUTOMATED_ONLY_NOT_MANUAL_WCAG` | Automated checks ran; report is not a manual WCAG conformance statement | Informational |
| `ACCESSIBILITY_FRAMES_NOT_SCANNED` | iframe content was not audited (`iframes: false`) | Informational |
| `ACCESSIBILITY_PAGE_NOT_FULLY_LOADED` | The page did not reach `load` before the scan | Informational |
| `ACCESSIBILITY_BELOW_MINIMUM_IMPACT_OMITTED` | Violations below `ACCESSIBILITY_MINIMUM_IMPACT` were filtered from findings | Informational |
| `ACCESSIBILITY_NEEDS_MANUAL_REVIEW:{rule}` | axe reported the rule in `incomplete` (needs human judgment) | Informational |
| `ACCESSIBILITY_FINDINGS_TRUNCATED:{rule}` | More nodes matched than `ACCESSIBILITY_MAX_NODES_PER_RULE` | Informational |

Accessibility findings use `category=accessibility`, axe `rule_id` as `signal`, `location` as the element selector, and evidence summaries of the form `rule=… impact=… selector=… snippet=… detail=…` (page-controlled text is masked before persistence).

These codes describe audit coverage, never site defects. A malformed href itself is reported separately, as a `broken_link` finding titled `Malformed link`.

Terminal successful/partial responses add `report`, `html_download`, and `markdown_download` links. For `FAILED`, `failure` contains safe `code` and `message`. Messages must not disclose internal network or policy details.

---

## 6. Preview report

### `GET /api/v1/analysis-runs/{run_id}/report`

Available only for `COMPLETED` or `PARTIAL`.

```json
{
  "run_id": "8fd489b8-7232-44fa-a95c-93baf6f265c3",
  "state": "PARTIAL",
  "target_url": "https://example.com/",
  "generated_at": "2026-08-06T10:35:00Z",
  "health_score": 72,
  "executive_summary": "Performance and metadata issues were found.",
  "top_findings": [
    {
      "finding_id": "f4ffaf17-29db-4d22-9972-569e0913b394",
      "category": "performance",
      "severity": "high",
      "confidence": 0.98,
      "title": "Largest Contentful Paint exceeds threshold",
      "impact": "Users may perceive the page as slow.",
      "recommendation": "Optimize the identified render path.",
      "affected_urls": ["https://example.com/"],
      "evidence": [{"kind": "metric", "affected_url": "https://example.com/", "summary": "LCP measured 4.2 seconds."}]
    }
  ],
  "findings_by_category": {"performance": [], "seo": []},
  "findings_by_agent": {"performance": [], "seo": []},
  "coverage": {"pages_planned": 10, "pages_scanned": 8},
  "limitations": ["Two pages timed out after retries."],
  "errors": [],
  "downloads": {"html": ".../reports/html", "markdown": ".../reports/markdown", "pdf": ".../reports/pdf"}
}
```

The implemented JSON preview groups findings by agent. Each item includes:

| Field | Meaning |
|---|---|
| `title` | Finding title |
| `severity` | Enumeration |
| `description` | Impact in operator language |
| `fingerprint` | Dedup key |
| `page_url` | First affected page (compat) |
| `affected_url_count` | Distinct affected pages |
| `affected_url_samples` | Representative affected URLs (`REPORT_AFFECTED_URL_SAMPLE_SIZE`) |
| `location` | Element hint or snippet (selector, landmark). Not a repository path. Merged dedup rows join distinct hints with ` \| `. |
| `classification` | `reproduced_defect`, `direct_observation`, `rule_based`, `heuristic_judgement`, `ai_recommendation`, or `unverified_observation` |
| `verification_status` | `verified`, `unverified`, or `not_applicable` for automated confirmation (not a score) |
| `screenshot_ref` | Optional finding-level screenshot artifact id when capture stored one |
| `reproduction_steps` | Operator steps to confirm on the public site |
| `business_impact` | Plain-language user/business effect when known |
| `technical_impact` | Technical symptom summary (often mirrors primary evidence) |
| `recommended_fix` | Practical remediation guidance when known |
| `detection_method` | Tool or check that produced the finding (e.g. `axe_rule:…`, `http_link_probe`) |
| `evidence` | **All** evidence rows (`kind`, `page_url`, `summary`, optional `artifact_ref`, plus parsed `target_url` / `status_code` / `classification` when present) |
| `evidence_summary` | First evidence summary (compat; not a substitute for `evidence`) |

`coverage` includes planned/captured/failed pages, batches completed/total, batch size, per-batch `completed/planned`, site-wide and current-batch agent-task counters, limitations, and timeout flags. `pages_scanned < pages_planned` is not by itself a PARTIAL signal.

Rules:

1. Every finding includes sanitized evidence. JSON preview must not drop evidence rows. Location is HTML/DOM guidance for a public site, never a Git file/line. Human HTML/Markdown summarize affected URLs (count + sample) with the full list in structured details.
2. `confidence` is `0.0`–`1.0`; `health_score` is integer `0`–`100`.
3. Health-score logic is outside this API specification.
4. `PARTIAL` reports include limitations/errors explaining a **material** execution gap (capture failure, incomplete/failed batch, agent failure, or timeout). Informational ceilings (`MAX_PAGES_REACHED`, `MAX_DEPTH_REACHED`) and the informational crawl-input codes in §5 alone do not make the preview `PARTIAL`.
5. Internal paths and provider-native payloads are never exposed.
6. Grouped findings are available by HLD agent and category.

---

## 7. Download report

### `GET /api/v1/analysis-runs/{run_id}/reports/{format}`

Success headers:

```text
Content-Type: text/html; charset=utf-8
Content-Disposition: attachment; filename="website-health-report_example.com_20260806T103500Z.html"
ETag: "<artifact-checksum>"
Cache-Control: private, no-cache
```

Markdown uses `text/markdown; charset=utf-8` and `.md`.

PDF uses `application/pdf` and `.pdf`. PDF is generated from the same HTML layout as the HTML artifact (no LLM).

`format` values: `html`, `markdown`, `pdf`.

Published HTML/Markdown/PDF are structured audit reports: cover metadata, executive summary, overall verdict, website overview, pages inspected, category assessments (severity counts only — no composite health score), themed finding sections when evidence exists, prioritised recommendations, methodology, and limitations. Heuristic judgements are labelled separately from verified or rule-based checks. Screenshots are embedded in HTML when the artifact store can resolve `screenshot_ref`; missing screenshots do not fail rendering.

1. Artifact is immutable for its run/format.
2. Matching `If-None-Match` returns `304 Not Modified`.
3. Download requires tenant authorization.
4. HTML is self-contained and has no internal artifact dependencies.

---

## 8. Error contract

```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "The request is invalid.",
    "details": [{
      "field": "scan_preferences.max_pages",
      "reason": "Must be within the configured limit."
    }],
    "correlation_id": "f1582764-5492-41fb-a71d-f343206fccb6"
  }
}
```

| Status | Codes | Meaning |
|---|---|---|
| `400` | `MALFORMED_REQUEST`, `VALIDATION_ERROR` | Invalid syntax/value |
| `401` | `AUTHENTICATION_REQUIRED` | Invalid identity |
| `403` | `ACCESS_DENIED`, `TARGET_NOT_ALLOWED` | Authorization/policy denial |
| `404` | `RUN_NOT_FOUND` | Absent or invisible run |
| `409` | `REPORT_NOT_READY`, `INVALID_RUN_STATE` | State conflict |
| `422` | `UNSUPPORTED_PREFERENCE` | Unsupported preference |
| `429` | `RATE_LIMITED`, `BUDGET_EXCEEDED` | Limit denial |
| `500` | `INTERNAL_ERROR` | Unexpected failure |
| `503` | `SERVICE_UNAVAILABLE` | Required dependency unavailable |

Cross-tenant access returns `404 RUN_NOT_FOUND` to avoid revealing resource existence.

---

## 9. Reliability and security

1. POST creates one run; idempotency is not promised in MVP.
2. Polling intervals/rate limits are defined in Guardrails.
3. Logs include correlation ID, run ID, route, status, and duration—not tokens/secrets.
4. Target query values are redacted per Security policy.
5. Report/error content is sanitized before serialization.
6. CORS, TLS, token validation, and retention are defined downstream.

---

## 10. Implementation reconciliation

Existing provisional API code is non-authoritative. After approval it must be audited for:

1. Route versioning/naming and `202` asynchronous creation.
2. DTO conformance and unknown-field rejection.
3. Separate preview and format-download routes.
4. Standard errors and tenant-safe `404`.
5. Authentication/tenant integration after Security approval.

No reconciliation code may be written before approval.

---

## 11. Open downstream decisions

| Decision | Owner |
|---|---|
| Identity provider and tenant claims | `10_Security.md` |
| Limit defaults and polling/rates | `11_Guardrails.md` |
| Persistence and immutable artifacts | `08_Database_Design.md` |
| CORS, TLS, health endpoints | `10_Security.md`, `14_Deployment.md` |
| Health-score weights | Report/domain design revision |

---

## Document approval

| Role | Name | Decision | Date |
|---|---|---|---|
| Product | | Approved | 2026-08-06 |
| Software Architecture | | Approved | 2026-08-06 |
| Engineering | | Approved | 2026-08-06 |
| Security | | Approved | 2026-08-06 |
| QA | | Approved | 2026-08-06 |
