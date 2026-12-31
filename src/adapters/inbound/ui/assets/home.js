const STATE_LABELS = {
  ACCEPTED: "Queued",
  VALIDATING: "Checking target",
  PLANNING: "Planning crawl",
  RUNNING: "Inspecting pages",
  AGGREGATING: "Ranking findings",
  RENDERING: "Writing report",
  COMPLETED: "Inspection complete",
  PARTIAL: "Partial inspection",
  FAILED: "Inspection failed",
};

const SEVERITY_ORDER = {
  critical: 0,
  high: 1,
  medium: 2,
  low: 3,
  info: 4,
};

const form = document.getElementById("intake");
const outputStatus = document.getElementById("status");
const submitButton = document.getElementById("submit-button");
const report = document.getElementById("report");
const reportTitle = document.getElementById("report-title");
const reportMeta = document.getElementById("report-meta");
const downloads = document.getElementById("downloads");
const narrative = document.getElementById("narrative");
const census = document.getElementById("census");
const limitations = document.getElementById("limitations");
const findingsList = document.getElementById("findings");
const coverage = document.getElementById("coverage");

function escapeHtml(value) {
  return String(value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

async function getJson(url, options = {}) {
  const response = await fetch(url, options);
  let data;
  try {
    data = await response.json();
  } catch {
    data = { error: { message: "Server returned a non-JSON response" } };
  }
  if (!response.ok) {
    throw new Error(
      data?.error?.message ||
        data?.detail ||
        `Request failed with status ${response.status}`,
    );
  }
  return data;
}

function flattenFindings(preview) {
  const groups = preview.findings_by_agent || {};
  const items = [];
  Object.entries(groups).forEach(([category, entries]) => {
    if (!Array.isArray(entries)) {
      return;
    }
    entries.forEach((item) => {
      items.push({ ...item, category });
    });
  });
  items.sort((left, right) => {
    const rank =
      (SEVERITY_ORDER[String(left.severity || "").toLowerCase()] ?? 9) -
      (SEVERITY_ORDER[String(right.severity || "").toLowerCase()] ?? 9);
    return rank !== 0 ? rank : String(left.title || "").localeCompare(right.title || "");
  });
  return items;
}

function countBySeverity(items) {
  return items.reduce((counts, item) => {
    const key = String(item.severity || "info").toLowerCase();
    counts[key] = (counts[key] || 0) + 1;
    return counts;
  }, {});
}

function renderCensus(items) {
  const counts = countBySeverity(items);
  const rows = [
    ["Findings", items.length],
    ["Critical", counts.critical || 0],
    ["High", counts.high || 0],
    ["Medium", counts.medium || 0],
  ];
  census.innerHTML = rows
    .map(
      ([label, value]) =>
        `<div><dt>${escapeHtml(label)}</dt><dd>${escapeHtml(value)}</dd></div>`,
    )
    .join("");
}

function renderFindings(items) {
  if (items.length === 0) {
    findingsList.innerHTML =
      "<li class='findings-empty'>No prioritized findings. That is not a certification.</li>";
    return;
  }
  findingsList.innerHTML = items
    .map((item, index) => {
      const severity = String(item.severity || "info").toLowerCase();
      const n = String(index + 1).padStart(2, "0");
      return `<li class="finding">
        <span class="idx" aria-hidden="true">${n}</span>
        <div>
          <h3>${escapeHtml(item.title || "Untitled finding")}</h3>
          <p class="meta sev-${escapeHtml(severity)}">${escapeHtml(item.category || "general")} · ${escapeHtml(severity)}</p>
          <p class="body">${escapeHtml(item.description || "")}</p>
          ${renderLocation(item)}
        </div>
      </li>`;
    })
    .join("");
}

function renderAgentScope(stats) {
  const site = stats.site || {};
  const current = stats.current_batch || {};
  if (!site.agent_tasks_planned && !current.agent_tasks_planned) {
    return "";
  }
  return `<li>Site agents: ${escapeHtml(site.agent_tasks_completed ?? 0)}/${escapeHtml(site.agent_tasks_planned ?? 0)} · Current batch: ${escapeHtml(current.agent_tasks_completed ?? 0)}/${escapeHtml(current.agent_tasks_planned ?? 0)}</li>`;
}

function renderCoverage(stats) {
  if (!stats || typeof stats !== "object") {
    coverage.hidden = true;
    coverage.innerHTML = "";
    return;
  }
  const batches = Array.isArray(stats.batches)
    ? stats.batches
        .map(
          (item) =>
            `<li class="batch-line">Batch ${escapeHtml(item.batch_index)}: ${escapeHtml(item.pages_completed)}/${escapeHtml(item.pages_planned)}</li>`,
        )
        .join("")
    : "";
  coverage.hidden = false;
  coverage.innerHTML = `<h3>Scan coverage</h3>
    <ul>
      <li>Planned pages: ${escapeHtml(stats.pages_planned ?? 0)}</li>
      <li>Captured/analyzed: ${escapeHtml(stats.pages_captured ?? 0)}</li>
      <li>Capture failures: ${escapeHtml(stats.pages_failed ?? 0)}</li>
      <li>Batches: ${escapeHtml(stats.batches_completed ?? 0)}/${escapeHtml(stats.batches_total ?? 0)} (size ${escapeHtml(stats.batch_size ?? 0)})</li>
      <li>Agent tasks: ${escapeHtml(stats.agent_tasks_completed ?? 0)} completed, ${escapeHtml(stats.agent_tasks_failed ?? 0)} failed, ${escapeHtml(stats.agent_tasks_skipped ?? 0)} skipped of ${escapeHtml(stats.agent_tasks_planned ?? 0)}</li>
      ${renderAgentScope(stats)}
    </ul>
    ${batches ? `<ul>${batches}</ul>` : ""}`;
}

function renderLimitations(items) {
  if (!items || items.length === 0) {
    limitations.innerHTML = "";
    return;
  }
  const list = items
    .map((item) => `<li>${escapeHtml(item)}</li>`)
    .join("");
  limitations.innerHTML = `<h3>Limits of this inspection</h3><ul>${list}</ul>`;
}

function renderDownloads(links) {
  const parts = [];
  if (links?.html_download) {
    parts.push(`<a href="${escapeHtml(links.html_download)}">Download HTML</a>`);
  }
  if (links?.markdown_download) {
    parts.push(`<a href="${escapeHtml(links.markdown_download)}">Download Markdown</a>`);
  }
  downloads.innerHTML = parts.join("");
}

function renderLocation(item) {
  const evidenceRows = Array.isArray(item.evidence) ? item.evidence : [];
  const samples = Array.isArray(item.affected_url_samples)
    ? item.affected_url_samples
    : [];
  const count = item.affected_url_count || samples.length || (item.page_url ? 1 : 0);
  const sampleText = samples.length
    ? samples.map((url) => escapeHtml(url)).join(", ")
    : escapeHtml(item.page_url || "");
  const rows = evidenceRows.length
    ? evidenceRows
        .map(
          (row) =>
            `<li>${escapeHtml(row.page_url || "")} — ${escapeHtml(row.summary || "")}</li>`,
        )
        .join("")
    : `<li>${escapeHtml(item.evidence_summary || "")}</li>`;
  if (!count && !rows) {
    return "";
  }
  return `<p class="meta">Affected pages: ${escapeHtml(count)}</p>
    <p class="where-url">${sampleText}${count > samples.length && samples.length ? ` (+${count - samples.length} more)` : ""}</p>
    <details class="where">
    <summary>Where to change</summary>
    <ul class="where-ev">${rows}</ul>
  </details>`;
}

function describeProgress(run) {
  const label = STATE_LABELS[run.state] || run.state || "Working";
  const progress = run.progress || {};
  const coverage = run.coverage || {};
  const discovered = coverage.pages_discovered
    ? ` · ${coverage.pages_discovered} discovered`
    : "";
  const pages = progress.pages_planned
    ? ` · ${coverage.pages_scanned || progress.pages_completed || 0}/${progress.pages_planned} pages`
    : "";
  const batches =
    progress.batches_total
      ? ` · batch ${progress.current_batch || 0}/${progress.batches_total} (${progress.batches_completed || 0} done)`
      : "";
  const tasks = progress.agent_tasks_planned
    ? ` · Overall agents: ${progress.agent_tasks_completed || 0}/${progress.agent_tasks_planned}`
    : "";
  const batchTasks = progress.current_batch_agent_tasks_planned
    ? ` · Current batch: ${progress.current_batch_agent_tasks_completed || 0}/${progress.current_batch_agent_tasks_planned}`
    : "";
  const extras = [];
  if (progress.agent_tasks_failed) {
    extras.push(`${progress.agent_tasks_failed} failed`);
  }
  if (progress.current_batch_agent_tasks_failed) {
    extras.push(`${progress.current_batch_agent_tasks_failed} batch failed`);
  }
  if (progress.agent_tasks_skipped) {
    extras.push(`${progress.agent_tasks_skipped} skipped`);
  }
  const taskOutcome = extras.length ? ` · ${extras.join(" · ")}` : "";
  const phase =
    progress.aggregation_phase && progress.aggregation_phase !== "idle"
      ? ` · ${progress.aggregation_phase}`
      : "";
  return `${label}${discovered}${pages}${batches}${tasks}${batchTasks}${taskOutcome}${phase}`;
}

async function waitForRun(runId) {
  const warnAfterMs = Number(document.body.dataset.pollTimeoutSeconds || 930) * 1000;
  const intervalMs = 2000;
  const started = Date.now();
  let warned = false;
  while (true) {
    const run = await getJson(`/api/v1/analysis-runs/${encodeURIComponent(runId)}`);
    let text = describeProgress(run);
    if (
      !warned &&
      Date.now() - started >= warnAfterMs &&
      run.state !== "COMPLETED" &&
      run.state !== "PARTIAL" &&
      run.state !== "FAILED"
    ) {
      text += " · still running past the usual wait";
      warned = true;
    }
    outputStatus.textContent = text;
    if (run.report_ready === true) {
      return run;
    }
    if (run.state === "COMPLETED" || run.state === "PARTIAL") {
      return run;
    }
    if (run.state === "FAILED" || run.state === "failed" || run.state === "error") {
      throw new Error(run.failure?.message || `Analysis failed. Current state: ${run.state}`);
    }
    await new Promise((resolve) => {
      setTimeout(resolve, intervalMs);
    });
  }
}

function showPreview(preview) {
  const items = flattenFindings(preview);
  report.hidden = false;
  reportTitle.textContent = preview.target_url || "Inspection";
  reportMeta.textContent = `${preview.state || ""} · ${preview.run_id || ""}`.trim();
  narrative.textContent = preview.narrative || "";
  renderDownloads(preview.links || {});
  renderCoverage(preview.coverage);
  renderCensus(items);
  renderLimitations(preview.limitations || []);
  renderFindings(items);
}

function buildCreatePayload() {
  const preferences = {
    max_depth: Number(form.max_depth.value),
  };
  if (form.max_pages.value !== "") {
    preferences.max_pages = Number(form.max_pages.value);
  }
  return {
    target_url: form.target_url.value,
    scan_preferences: preferences,
  };
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  submitButton.disabled = true;
  report.hidden = true;
  outputStatus.textContent = "Creating analysis run…";
  try {
    const created = await getJson("/api/v1/analysis-runs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(buildCreatePayload()),
    });
    outputStatus.textContent = `Run created: ${created.run_id}`;
    const completed = await waitForRun(created.run_id);
    if (completed.links?.report) {
      const preview = await getJson(completed.links.report);
      showPreview(preview);
      outputStatus.textContent = STATE_LABELS[completed.state] || "Inspection complete";
    } else {
      outputStatus.textContent = "Analysis completed, but no report link was returned.";
    }
  } catch (error) {
    outputStatus.textContent = "Request failed.";
    report.hidden = false;
    reportTitle.textContent = "Inspection could not finish";
    reportMeta.textContent = "";
    narrative.textContent = error.message;
    downloads.innerHTML = "";
    census.innerHTML = "";
    coverage.hidden = true;
    coverage.innerHTML = "";
    limitations.innerHTML = "";
    findingsList.innerHTML = "";
  } finally {
    submitButton.disabled = false;
  }
});
