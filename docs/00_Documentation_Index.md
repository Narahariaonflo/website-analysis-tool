# ORCA Documentation Index

**Product:** AI Website Reliability Engineer (ORCA)  
**Binding target architecture:** [`tasks/intended-architecture.md`](../tasks/intended-architecture.md) (Approved 2026-09-17).  
**Historical HLD:** [`04_High_Level_Design.md`](04_High_Level_Design.md) — product/agent/report intent; must not override the intended-architecture file on decisions changed there.  
**Rule:** Architecture changes: propose → document → approve → implement. Do not generate implementation code until the relevant step and docs are approved.

---

## Document order

| # | File | Title | Status |
|---|---|---|---|
| — | [../tasks/intended-architecture.md](../tasks/intended-architecture.md) | Target architecture (binding) | **Approved / binding** |
| — | [../tasks/implementation-gap-matrix.md](../tasks/implementation-gap-matrix.md) | Implementation gap matrix | Active |
| 00 | [00_Documentation_Index.md](00_Documentation_Index.md) | Documentation Index | Active |
| 01 | [01_Product_Requirements.md](01_Product_Requirements.md) | Product Requirements (PRD) | Approved v0.2 — HLD-aligned; runtime bounds follow intended architecture |
| 02 | [02_User_Stories.md](02_User_Stories.md) | User Stories | Approved |
| 03 | [03_System_Architecture.md](03_System_Architecture.md) | System Architecture | Approved principles; MVP topology superseded by 04 then intended architecture |
| 04 | [04_High_Level_Design.md](04_High_Level_Design.md) | High Level Design (Web Agent MVP v2) | Historical Approved; superseded where intended architecture changes a decision |
| 05 | [05_Low_Level_Design.md](05_Low_Level_Design.md) | Low Level Design | Approved — align to intended architecture |
| 06 | [06_API_Specification.md](06_API_Specification.md) | API Specification | Approved — align to intended architecture |
| 07 | [07_Agent_Architecture.md](07_Agent_Architecture.md) | Agent Architecture | Approved — align to intended architecture |
| 08 | [08_Database_Design.md](08_Database_Design.md) | Database Design | Approved **target**; JSON blob **not implemented** |
| 09 | [09_AI_Architecture.md](09_AI_Architecture.md) | AI Architecture | Approved; `LlmAssistPort` unwired (gap) |
| 10 | [10_Security.md](10_Security.md) | Security | Approved |
| 11 | [11_Guardrails.md](11_Guardrails.md) | Guardrails | Approved — align to intended architecture |
| 12 | [12_Implementation_Plan.md](12_Implementation_Plan.md) | Implementation Plan | Historical Approved |
| 13 | [13_Testing_Strategy.md](13_Testing_Strategy.md) | Testing Strategy | Approved |
| 14 | [14_Deployment.md](14_Deployment.md) | Deployment | Approved |
| 15 | [15_Cost_Optimization.md](15_Cost_Optimization.md) | Cost Optimization | Approved |
| 16 | [16_Engineering_Backlog.md](16_Engineering_Backlog.md) | Engineering Backlog | Approved |
| 17 | [17_Implementation_Progress.md](17_Implementation_Progress.md) | Implementation Progress | Active — Steps 1–5 done; must not mark Tools/DB complete |

---

## Audience map

| Audience | Primary docs |
|---|---|
| Product Managers | intended architecture, 01, 02, 12, 16 |
| Software Engineers | intended architecture, 03–08, 12, 13, 16 |
| AI Engineers | 07, 09, 11, 15 |
| DevOps Engineers | 10, 11, 14, 15 |
| QA Engineers | 02, 13, 16, gap matrix |

---

## Change control

1. Binding architecture is `tasks/intended-architecture.md`.
2. Historical HLD/PRD remain for unchanged product rules.
3. Any future architectural change: explicitly proposed → documented → approved → then implemented.
4. Delivery sequence: (1) lock architecture (2) docs (3) gap matrix (4) report layer (5) browser/runtime (6) real tools (7) DOC-08 migration (8) performance/adaptive concurrency later.
5. Update this index when status changes.
6. Do not skip numbers or invent a second HLD track.

---

## Notes

- `01_Product_Requirements.md` remains product context. **Runtime and scan-shape decisions** (100-page ceiling, 20-page batches, timeouts, dispatch, progress, report terminal state) follow `tasks/intended-architecture.md`.
- MVP is **read-only**: HTML/Markdown report download; **no** GitHub/PR/deploy in this phase.
- System Architecture (`03`) retains Clean Architecture principles. Agent catalog still follows doc `04` unless intended architecture changes a decision.
- Lighthouse, axe, LLM, and DOC-08 schema are **target requirements and explicit gaps**. Separate work items (delivery steps 6–7). `robots.txt` and XML sitemap discovery are implemented (`11_Guardrails.md` §3.2).
