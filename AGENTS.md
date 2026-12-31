# AGENTS.md

Instructions for coding agents in this repo (Cursor Agent). Plain markdown, no frontmatter. Nested `AGENTS.md` files, if added, override this file for that tree.

Canonical product docs: `docs/`. Binding target architecture: `tasks/intended-architecture.md` (historical HLD must not override decisions changed there). UI design context: `.impeccable.md`. Workflow source: `CLAUDE.md` (Claude Code). Project facts, decisions, and runtime history: `.cursor/project-memory.md` — **read it when relevant; update it when important context changes.** Do not store architecture decisions, debugging notes, or implementation history in this file.

User chat always wins over this file.

## Commands

```bash
python -m pytest tests/unit tests/integration -q
python -m pytest tests/acceptance -q
docker compose up --build
```

Live public-internet checks: `ORCA_LIVE_NETWORK=1` plus `@pytest.mark.network`. Default CI must stay offline.

## Architecture

- Clean Architecture + SOLID + DI. No singleton abuse. No hardcoded secrets (env/config only).
- Domain stays free of FastAPI, Playwright, Postgres, S3.
- One responsibility per class/module. Prefer files under ~300 lines.
- `RUNTIME_ENVIRONMENT` in `local`/`test`: API processes runs inline; SQLite + filesystem.
- Docker/staging/production: API **enqueues only**; dispatcher claims; workers process; Postgres + S3/MinIO. Dispatcher does **not** bind-mount `src/` — pick up Python changes with `docker compose up -d --build dispatcher`.
- Binding delivery sequence: `tasks/todo.md` + `tasks/intended-architecture.md`. Steps 1–5 done. **Step 6** real tools: robots.txt + sitemap and axe-core accessibility are done; Lighthouse and LLM remain **separate approved work items**. Do not fold DOC-08 or adaptive concurrency into other steps. Do not mark fixture Lighthouse/unwired LLM/missing Tools/DB as complete.
- Playwright: **one Chromium per analysis run**; batch boundaries are persist/timeout only — never close the browser after each batch. New isolated context+page per capture; enforce `MAX_BROWSER_CONTEXTS_PER_RUN` (not settings-only). Capture retries use injected `RetryPolicy` + `retry_async_operation` (backoff/jitter, deadline recheck). Bind lock/semaphore/session to the **running** event loop (`asyncio.run` per local scan). Parallel page captures stay fixed at 2 until step 8 is separately approved.
- New product behaviour: **documentation approval before implementation**. Architecture: propose → document (`tasks/intended-architecture.md` + affected `docs/`) → approve → implement. Update `docs/06_API_Specification.md` and `docs/11_Guardrails.md` when contracts or limits change.

## Workflow

- Non-trivial work (3+ steps, architecture, >30 lines, >2 files): plan first, then implement. If the work goes sideways, stop and re-plan.
- Changes >30 lines **or** >2 files **or** architecture/security/performance: summary, step plan, files, edge cases, risks, then wait for approval. Typos/formatting: implement immediately.
- Never guess. Ask a precise question instead.
- No half-features: ship working + tested, or revert.
- After a user correction: fix root cause, add/adjust a test, update this file if the **coding rule** is durable; update `.cursor/project-memory.md` if the **project fact** changed.
- Matching Cursor skill (e.g. Impeccable for UI): **read `SKILL.md` before generating code**. Do not skip `/impeccable` for new pages, components, or UI features.
- Exploration: search, then read; prefer subagents for repo-wide research; return a summary, not raw dumps. Read ≤500 lines per file pass; search for symbols before loading a large file. Never load the whole repo.
- Proof before claims: cite the log line, stack, or code. If unsure, say so and add logging before “fixing.”
- Do not delete working code only to make tests pass. Prefer a surgical guard. If deletion is required, document old vs new behaviour and verify nothing valuable was lost.

## Code

- Python 3.9+, type hints and docstrings on public methods, pathlib, structured logging, retries, no swallowed exceptions. Outbound retries go through `application.resilience.retry` (`retry_operation` / `retry_async_operation`); nested adapters must not multiply retries.
- Never hardcode configuration. Latest stable APIs only — verify versions in `pyproject.toml` before pinning model/SDK names.
- Prefer composition over inheritance. No magic numbers/strings. No hidden side effects.
- UI: follow `.impeccable.md`. Light paper inspection sheet; Besley + Public Sans; no Inter; no fake 0–100 score; no JSON dump as the primary result; one primary action (Inspect). Status must show planning/running/coverage so long scans do not look stuck on “Queued.”
- **Where to change** is public HTML (URL + selector/snippet), never a Git path. Collapsed `<details>` closed by default.

## Testing

- Bug fix starts with a failing regression test (TDD: fail → minimal pass → refactor).
- Do not weaken guardrail tests to hide regressions.
- Screenshot budget exhaustion: run state **COMPLETED** plus limitation, not PARTIAL.
- After implementation, list 3–5 edge cases. “Would a staff engineer approve this diff?”

## Security

- Never print, log, or echo secrets (even partially). Redact `.env` and credential files as `<redacted>`.
- Fail closed on SSRF/target policy. Do not introduce injection, auth bypass, or production crashes.
- If tests or build break: stop, isolate the failing change, revert the minimal diff, re-plan.

## Git

- Atomic commits (`feat`/`fix`/`refactor`/`chore`). Commit only when asked.
- Never commit “Generated by Claude” / “Generated by Cursor” or add `Co-Authored-By` unless the user asks.
- Do not commit `.env`, credentials, or `.tmp/`.

## Done when

- Tests for the change pass; diff is minimal; edge cases listed; no secrets in the output.
