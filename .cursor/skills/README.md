# ORCA Cursor Agent Skills

These folders are **development-time instructions** for Cursor agents implementing ORCA (website audit platform). They do **not** add runtime capabilities to ORCA scans, workers, or the product API.

Skills are vendored from upstream open-source repositories at pinned commits. See each folder’s `SKILL.md` and the Project inventory at `/cursor/stores/bc-07df4a28-f6a4-4310-84cf-59eab03b1d81/internal/orca-skills-inventory.md`.

**Scripts:** Do not run bundled scripts (for example `init_pytest.py`, `web-quality-audit/scripts/analyze.sh`) against production targets without explicit approval. Inspect scripts first; prefer ORCA’s existing pytest and Docker workflows when they already cover the task.

**Paid services:** Skills may mention commercial tools for context; ORCA work should use free/open tooling unless the user approves paid services.