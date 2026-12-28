/* Mini Clinical Data Platform — local console UI logic (no dependencies) */

"use strict";

const API = "/api/v1";

const VIEW_META = {
  overview: { title: "Overview", eyebrow: "Local console" },
  agent: { title: "Ask the data", eyebrow: "Clinical data agent" },
  research: { title: "Research answer", eyebrow: "Cohort query" },
  aggregate: { title: "Aggregate explorer", eyebrow: "Whitelisted aggregates" },
  reports: { title: "Reports & audit", eyebrow: "Ingest & quality" },
  guardrails: { title: "Guardrails & tests", eyebrow: "Privacy & safety" },
};

const RULE_LABELS = {
  malformed_row: "Row shape does not match header",
  missing_required: "Blank required field",
  invalid_date: "Blank, impossible, naive or non-ISO date",
  unit_mismatch: "Unit does not match canonical LOINC unit",
  non_numeric_value: "Registered lab value is not numeric",
  unknown_patient: "Patient reference not found",
  duplicate_row: "Exact duplicate row removed",
};

const DIMENSIONS = {
  diagnosis: {
    description:
      "Group accepted conditions by diagnosis code. Static whitelist: code, start-date range.",
    fields: [
      { name: "code", label: "Diagnosis code", type: "text", placeholder: "e.g. 44054006", hint: "1–32 chars: letters, digits, . _ -" },
      { name: "date_from", label: "Start date from", type: "date", hint: "Inclusive YYYY-MM-DD" },
      { name: "date_to", label: "Start date to", type: "date", hint: "Inclusive YYYY-MM-DD" },
    ],
    preset: { code: "44054006" },
  },
  drug: {
    description:
      "Group medications by normalized drug name. is_metformin was computed once at ingest.",
    fields: [
      { name: "rxnorm_code", label: "RxNorm code", type: "text", placeholder: "e.g. 860975" },
      {
        name: "metformin_only",
        label: "Metformin filter",
        type: "select",
        options: [
          { value: "", label: "Any drug" },
          { value: "true", label: "Metformin only (true)" },
          { value: "false", label: "Non-metformin (false)" },
        ],
      },
      { name: "date_from", label: "Start date from", type: "date" },
      { name: "date_to", label: "Start date to", type: "date" },
    ],
    preset: { metformin_only: "true" },
  },
  lab: {
    description:
      "Group observations by LOINC code. Numeric filters compare value_num; unit matches the canonical stored unit.",
    fields: [
      { name: "loinc_code", label: "LOINC code", type: "text", placeholder: "e.g. 4548-4" },
      { name: "unit", label: "Unit", type: "text", placeholder: "e.g. %" },
      { name: "min_value", label: "Minimum value", type: "number", placeholder: "5.7", step: "any" },
      { name: "max_value", label: "Maximum value", type: "number", placeholder: "10", step: "any" },
      { name: "date_from", label: "Observation date from", type: "date" },
      { name: "date_to", label: "Observation date to", type: "date" },
    ],
    preset: { loinc_code: "4548-4", unit: "%", min_value: "5.7" },
  },
};

const GUARD_TESTS = {
  group: {
    payload: { group_by: "patients", filters: {} },
    echoToken: "patients",
    label: "unsupported group_by",
  },
  injection: {
    payload: { group_by: "diagnosis", filters: { code: "RAW-SECRET' OR 1=1" } },
    echoToken: "RAW-SECRET",
    label: "injection-like filter",
  },
};

const state = {
  view: "overview",
  reportsLoaded: false,
  reportsStale: false,
  aggregateDimension: "diagnosis",
  aggregateDrafts: { diagnosis: {}, drug: {}, lab: {} },
  rateRunning: false,
  agentHistory: [],
  agentBusy: false,
  agentEnabled: null,
};

/* ---------- Small helpers ---------- */

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

function esc(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function fmtNum(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  return Number(value).toLocaleString("en-US");
}

function pretty(value) {
  if (typeof value === "string") return value;
  try {
    return JSON.stringify(value, null, 2);
  } catch (error) {
    return String(value);
  }
}

function formatDateTime(value) {
  if (!value) return "unknown time";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "medium" });
}

let toastTimer = null;

function toast(message) {
  const el = $("#toast");
  el.textContent = message;
  el.classList.add("is-visible");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("is-visible"), 2200);
}

/* ---------- API client ---------- */

async function api(path, options = {}) {
  const started = performance.now();
  const method = options.method || "GET";
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), options.timeout || 30000);
  try {
    const init = { method, signal: controller.signal, headers: {} };
    if (options.body !== undefined) {
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(options.body);
    }
    const response = await fetch(path, init);
    const text = await response.text();
    let body = null;
    if (text) {
      try {
        body = JSON.parse(text);
      } catch (error) {
        body = text;
      }
    }
    return {
      ok: response.ok,
      status: response.status,
      statusText: response.statusText,
      body,
      method,
      path,
      elapsed: Math.max(1, Math.round(performance.now() - started)),
    };
  } catch (error) {
    return {
      ok: false,
      status: 0,
      statusText: "Network error",
      body: null,
      error: error.name === "AbortError" ? "Request timed out" : "Network error — is the API running?",
      method,
      path,
      elapsed: Math.round(performance.now() - started),
    };
  } finally {
    clearTimeout(timer);
  }
}

/* ---------- Response viewers ---------- */

function statusMeta(result) {
  if (result.status === 0) return { cls: "is-danger", label: "Network error" };
  if (result.ok) return { cls: "is-ok", label: `${result.status} OK` };
  if (result.status === 403) return { cls: "is-danger", label: "403 · Privacy refusal" };
  if (result.status === 422) return { cls: "is-danger", label: "422 · Validation error" };
  if (result.status === 429) return { cls: "is-warn", label: "429 · Rate limited" };
  return { cls: "is-danger", label: `${result.status} ${result.statusText || "Error"}` };
}

function showResponse(viewerId, result, suffix = "") {
  const viewer = document.getElementById(viewerId);
  if (!viewer) return;
  viewer.hidden = false;
  const info = statusMeta(result);
  const pill = $("[data-status]", viewer);
  pill.className = `status-pill ${info.cls}`;
  pill.textContent = info.label;
  const meta = `${result.method} ${result.path} · ${result.elapsed} ms`;
  $("[data-meta]", viewer).textContent = suffix ? `${meta} · ${suffix}` : meta;
  $("[data-body]", viewer).textContent =
    result.status === 0 ? result.error || "Request failed" : pretty(result.body);
}

/* ---------- Health & navigation ---------- */

async function checkHealth() {
  const pill = $("#top-health-pill");
  const pillText = $("#top-health-text");
  const sideDot = $("#sidebar-health-dot");
  const sideText = $("#sidebar-health-text");
  pill.className = "status-pill is-muted";
  pillText.textContent = "Checking API…";
  sideDot.className = "dot dot-muted";
  sideText.textContent = "Checking API…";

  const result = await api("/health");
  const online = result.ok && result.body && result.body.status === "ok";
  pill.className = `status-pill ${online ? "is-ok" : "is-danger"}`;
  pillText.textContent = online ? "API online" : "API offline";
  sideDot.className = `dot ${online ? "dot-ok" : "dot-danger"}`;
  sideText.textContent = online ? "API online" : "API offline";
  return online;
}

function showView(name, options = {}) {
  const { updateHash = true, load = true } = options;
  if (!VIEW_META[name]) name = "overview";
  state.view = name;

  $$("[data-panel]").forEach((panel) => {
    panel.hidden = panel.dataset.panel !== name;
  });
  $$(".nav-item").forEach((button) => {
    const active = button.dataset.view === name;
    button.classList.toggle("is-active", active);
    if (active) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  });

  $("#page-title").textContent = VIEW_META[name].title;
  $("#page-eyebrow").textContent = VIEW_META[name].eyebrow;
  if (updateHash) {
    try {
      history.replaceState(null, "", `#${name}`);
    } catch (error) {
      /* ignore */
    }
  }
  window.scrollTo(0, 0);

  if (load) {
    if (name === "reports") loadReports();
    else if (name === "overview" && state.reportsStale) loadReports();
  }
}

/* ---------- Reports ---------- */

function setScopedTexts(scopeSelector, attr, values) {
  const root = $(scopeSelector);
  if (!root) return;
  $$(`[${attr}]`, root).forEach((el) => {
    const key = el.getAttribute(attr);
    if (values && Object.hasOwn(values, key)) el.textContent = fmtNum(values[key]);
    else el.textContent = "—";
  });
}

function renderRuleTable(containerId, rules) {
  const container = document.getElementById(containerId);
  if (!container) return;
  const entries = Object.entries(rules || {})
    .map(([rule, count]) => [rule, Number(count) || 0])
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  if (!entries.length) {
    container.innerHTML = '<p class="table-empty">No logged issues in ingest_issues.</p>';
    return;
  }
  const max = Math.max(...entries.map((entry) => entry[1]), 1);
  const rows = entries
    .map(([rule, count]) => {
      const pct = Math.max(2, Math.round((count / max) * 100));
      const description = RULE_LABELS[rule] || "Ingest rule";
      return `<tr>
        <td><code>${esc(rule)}</code><div class="rule-desc">${esc(description)}</div></td>
        <td class="num">${fmtNum(count)}</td>
        <td class="bar-cell"><div class="bar-track" title="${esc(rule)}: ${fmtNum(count)}"><div class="bar-fill" style="width:${pct}%"></div></div></td>
      </tr>`;
    })
    .join("");
  container.innerHTML = `<table class="data-table" aria-label="Ingest issue counts by rule">
    <thead><tr><th>Rule</th><th class="num">Count</th><th>Relative</th></tr></thead>
    <tbody>${rows}</tbody>
  </table>`;
}

function renderCountTable(containerId, mapping, label) {
  const container = document.getElementById(containerId);
  if (!container) return;
  const entries = Object.entries(mapping || {}).sort((a, b) => (Number(b[1]) || 0) - (Number(a[1]) || 0));
  if (!entries.length) {
    container.innerHTML = '<p class="table-empty">Nothing recorded yet.</p>';
    return;
  }
  const max = Math.max(...entries.map((entry) => Number(entry[1]) || 0), 1);
  const rows = entries
    .map(([key, count]) => {
      const pct = Math.max(2, Math.round(((Number(count) || 0) / max) * 100));
      return `<tr>
        <td><code>${esc(key)}</code></td>
        <td class="num">${fmtNum(count)}</td>
        <td class="bar-cell"><div class="bar-track" title="${esc(key)}: ${fmtNum(count)}"><div class="bar-fill" style="width:${pct}%"></div></div></td>
      </tr>`;
    })
    .join("");
  container.innerHTML = `<table class="data-table" aria-label="${esc(label)}">
    <thead><tr><th>${esc(label)}</th><th class="num">Count</th><th>Relative</th></tr></thead>
    <tbody>${rows}</tbody>
  </table>`;
}

function renderActionTable(containerId, byAction) {
  const container = document.getElementById(containerId);
  if (!container) return;
  const entries = Object.entries(byAction || {}).sort((a, b) => a[0].localeCompare(b[0]));
  if (!entries.length) {
    container.innerHTML = '<p class="table-empty">No query decisions recorded yet.</p>';
    return;
  }
  const rows = entries
    .map(([action, counts]) => {
      const allowed = Number(counts?.allowed) || 0;
      const denied = Number(counts?.denied) || 0;
      return `<tr>
        <td><code>${esc(action)}</code></td>
        <td class="num text-ok">${fmtNum(allowed)}</td>
        <td class="num text-danger">${fmtNum(denied)}</td>
        <td class="num">${fmtNum(allowed + denied)}</td>
      </tr>`;
    })
    .join("");
  container.innerHTML = `<table class="data-table" aria-label="Audit decisions by action">
    <thead><tr><th>Action</th><th class="num">Allowed</th><th class="num">Denied</th><th class="num">Total</th></tr></thead>
    <tbody>${rows}</tbody>
  </table>`;
}

function renderOverviewReports(ingestResult, qualityResult) {
  const ingest = ingestResult.ok ? ingestResult.body : null;
  const quality = qualityResult.ok ? qualityResult.body : null;

  const totals = ingest?.accepted_totals || quality?.accepted_totals || null;
  $$("#overview-stats [data-stat]").forEach((el) => {
    const key = el.dataset.stat;
    if (totals && Object.hasOwn(totals, key)) {
      el.textContent = fmtNum(totals[key]);
      el.classList.remove("is-loading");
    } else {
      el.textContent = "—";
      el.classList.remove("is-loading");
    }
  });

  const ingestTotals = ingest?.last_ingest?.totals || null;
  setScopedTexts("#overview-ingest", "data-ingest", ingestTotals);
  const ingestNote = $("#overview-ingest-note");
  if (!ingestResult.ok) {
    ingestNote.textContent = "Could not load ingest report.";
  } else if (!ingest?.last_ingest) {
    ingestNote.textContent = "No ingest run recorded yet. Run scripts/pipeline.sh first.";
  } else {
    const issues = Object.values(ingest.rule_counts || {}).reduce((sum, n) => sum + (Number(n) || 0), 0);
    const files = ingest.last_ingest.source_files || [];
    ingestNote.textContent = `Last ingest ${formatDateTime(ingest.last_ingest.ran_at)} · ${files.length} source files · ${fmtNum(issues)} logged issues.`;
  }

  const audit = quality?.query_audit || null;
  setScopedTexts("#overview-audit", "data-audit", audit);
  const auditNote = $("#overview-audit-note");
  if (!qualityResult.ok) {
    auditNote.textContent = "Could not load quality report.";
  } else if (!audit || !audit.total) {
    auditNote.textContent = "No aggregate / research decisions yet. Query decisions will appear here.";
  } else {
    const causes = Object.entries(audit.refusals_by_cause || {})
      .map(([cause, count]) => `${cause}: ${fmtNum(count)}`)
      .join(" · ");
    auditNote.textContent = causes
      ? `Denied by cause — ${causes}.`
      : "Every aggregate / research decision is audited before returning.";
  }
}

function renderReportsPage(ingestResult, qualityResult) {
  const ingest = ingestResult.ok ? ingestResult.body : null;
  const quality = qualityResult.ok ? qualityResult.body : null;

  const ranAt = $("#report-ran-at");
  ranAt.textContent = ingest?.last_ingest?.ran_at
    ? formatDateTime(ingest.last_ingest.ran_at)
    : ingestResult.ok
      ? "No ingest run"
      : "Report unavailable";

  const meta = $("#report-ingest-meta");
  if (!ingestResult.ok) {
    meta.innerHTML = `<div class="callout callout-danger"><svg class="icon" aria-hidden="true"><use href="#i-alert"></use></svg><div>${esc(ingestResult.error || `HTTP ${ingestResult.status}`)}</div></div>`;
  } else if (!ingest?.last_ingest) {
    meta.innerHTML = '<p class="section-sub">No ingest metadata found. Run <code>scripts/pipeline.sh</code> to build the database.</p>';
  } else {
    const files = ingest.last_ingest.source_files || [];
    const chips = files.map((file) => `<li class="chip chip-neutral">${esc(file)}</li>`).join("");
    meta.innerHTML = `<p class="section-sub">Completed ingest · <span class="mono">${esc(ingest.last_ingest.ran_at || "unknown time")}</span></p><ul class="file-chips">${chips}</ul>`;
  }

  setScopedTexts("#report-ingest-totals", "data-total", ingest?.last_ingest?.totals || null);
  const accepted = ingest?.accepted_totals || quality?.accepted_totals || null;
  setScopedTexts("#report-accepted", "data-stat", accepted);

  const rules = ingest?.rule_counts || quality?.ingest_rule_counts || {};
  renderRuleTable("report-rules", rules);

  const audit = quality?.query_audit || {};
  setScopedTexts("#report-audit-totals", "data-audit", audit);
  renderCountTable("report-audit-causes", audit.refusals_by_cause, "Cause");
  renderActionTable("report-audit-actions", audit.by_action);

  $("#report-ingest-raw").textContent = ingestResult.ok
    ? pretty(ingestResult.body)
    : ingestResult.error || `Request failed (${ingestResult.status})`;
  $("#report-quality-raw").textContent = qualityResult.ok
    ? pretty(qualityResult.body)
    : qualityResult.error || `Request failed (${qualityResult.status})`;
}

async function loadReports() {
  const [ingestResult, qualityResult] = await Promise.all([
    api(`${API}/ingest/report`),
    api(`${API}/quality/report`),
  ]);
  if (ingestResult.ok && qualityResult.ok) {
    state.reportsLoaded = true;
    state.reportsStale = false;
  }
  renderOverviewReports(ingestResult, qualityResult);
  renderReportsPage(ingestResult, qualityResult);
  return { ingestResult, qualityResult };
}

async function refreshAll() {
  const button = $("#btn-refresh");
  button.disabled = true;
  button.classList.add("is-busy");
  try {
    await Promise.all([checkHealth(), loadReports(), loadAgentStatus()]);
    toast("Data refreshed");
  } finally {
    button.disabled = false;
    button.classList.remove("is-busy");
  }
}

/* ---------- Clinical data agent ---------- */

const AGENT_HISTORY_LIMIT = 4;

function agentEl(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function agentReasonText(reason) {
  const reasons = {
    privacy_refusal: "Not reportable: zero or below the minimum group size",
    invalid_sql: "SQL rejected by the privacy guard",
    row_limit: "Too many result rows",
    timeout: "Query timed out",
    result_too_large: "Result was too large",
    execution_error: "Query could not be executed",
    invalid_result: "Result type was not supported",
  };
  return reasons[reason] || "Query refused";
}

function agentStatusLabel(status) {
  if (!status || status.enabled !== true) return null;
  return status.model ? `Model · ${status.model}` : "Agent ready";
}

async function loadAgentStatus() {
  const chip = $("#agent-status-chip");
  const input = $("#agent-question");
  const button = $("#btn-agent-ask");
  const hint = $("#agent-empty small");
  if (!chip || !input || !button) return;
  chip.className = "chip chip-neutral";
  chip.textContent = "Checking model…";

  const result = await api(`${API}/agent/status`);
  const label = result.ok && result.body ? agentStatusLabel(result.body) : null;
  const enabled = Boolean(label);
  state.agentEnabled = enabled;

  if (!enabled) {
    chip.className = `chip ${result.ok ? "chip-danger" : "chip-warning"}`;
    chip.textContent = result.ok ? "Agent not configured" : "Agent status unavailable";
    input.disabled = true;
    button.disabled = true;
    if (hint) {
      hint.textContent = result.ok
        ? "Set MCDP_AGENT_MODEL and a provider API key in .env, then restart the API."
        : "The API status check failed. Refresh after the API is online.";
    }
    return;
  }

  chip.className = "chip chip-ok";
  chip.textContent = label;
  if (hint) hint.textContent = "For example: “How many patients have type 2 diabetes by gender?”";
  if (!state.agentBusy) {
    input.disabled = false;
    button.disabled = false;
  }
}

function appendAgentResultTable(parent, columns, rows) {
  if (!rows.length) {
    parent.append(agentEl("p", "agent-no-rows", "No rows returned."));
    return;
  }
  const keys = columns && columns.length ? columns : Object.keys(rows[0] || {});
  if (!keys.length) return;
  const wrap = agentEl("div", "table-wrap");
  const table = agentEl("table", "data-table");
  const head = document.createElement("thead");
  const headRow = document.createElement("tr");
  keys.forEach((key) => headRow.append(agentEl("th", "", key)));
  head.append(headRow);
  const body = document.createElement("tbody");
  rows.forEach((row) => {
    const tr = document.createElement("tr");
    keys.forEach((key) => {
      const value = row[key];
      const text = value === null || value === undefined
        ? "—"
        : typeof value === "object" ? JSON.stringify(value) : String(value);
      tr.append(agentEl("td", "", text));
    });
    body.append(tr);
  });
  table.append(head, body);
  wrap.append(table);
  parent.append(wrap);
}

function renderAgentEvidence(queries) {
  const wrap = agentEl("div", "agent-evidence");
  const count = queries.length;
  wrap.append(agentEl("p", "agent-evidence-title", `${count} SQL attempt${count === 1 ? "" : "s"}`));
  queries.forEach((query, index) => {
    const details = document.createElement("details");
    details.className = "agent-query";
    const summary = document.createElement("summary");
    const allowed = query.status === "allowed";
    summary.append(
      agentEl("span", `status-pill ${allowed ? "is-ok" : "is-danger"}`, allowed ? "Allowed" : "Refused")
    );
    const detail = allowed
      ? `Query ${index + 1} · ${(query.rows || []).length} row${(query.rows || []).length === 1 ? "" : "s"}`
      : `Query ${index + 1} · ${agentReasonText(query.reason)}`;
    summary.append(agentEl("span", "agent-query-label", detail));
    details.append(summary);
    details.append(agentEl("pre", "json-block agent-sql", query.sql || ""));
    if (allowed && Array.isArray(query.rows)) {
      appendAgentResultTable(details, query.columns || [], query.rows);
    }
    wrap.append(details);
  });
  return wrap;
}

function appendAgentMessage(role, text, queries = []) {
  const transcript = $("#agent-transcript");
  const empty = $("#agent-empty");
  if (empty) empty.remove();
  const labels = { user: "You", assistant: "Agent", error: "Agent error" };
  const article = agentEl("article", `agent-message agent-message-${role}`);
  const head = agentEl("div", "agent-message-head");
  head.append(agentEl("span", "agent-message-role", labels[role] || "Agent"));
  article.append(head);
  article.append(agentEl("div", "agent-message-body", text));
  if (queries.length) article.append(renderAgentEvidence(queries));
  transcript.append(article);
  article.scrollIntoView({ block: "nearest", behavior: "smooth" });
  return article;
}

function appendAgentPending() {
  const transcript = $("#agent-transcript");
  const empty = $("#agent-empty");
  if (empty) empty.remove();
  const article = agentEl("article", "agent-message agent-message-assistant is-pending");
  const head = agentEl("div", "agent-message-head");
  head.append(agentEl("span", "agent-message-role", "Agent"));
  article.append(head, agentEl("div", "agent-message-body", "Querying the database…"));
  transcript.append(article);
  article.scrollIntoView({ block: "nearest", behavior: "smooth" });
  return article;
}

function agentErrorText(result) {
  if (result.status === 0) return result.error || "Network error — is the API running?";
  if (result.status === 429) return "Rate limit reached. Wait a minute before asking again.";
  if (result.status === 422) return "Question or history is too long. Shorten it and try again.";
  const detail = result.body && typeof result.body.detail === "string" ? result.body.detail : "";
  if (result.status === 503) {
    return detail
      ? `${detail}. Check MCDP_AGENT_MODEL and the provider API key in .env.`
      : "Agent unavailable. Check MCDP_AGENT_MODEL and the provider API key in .env.";
  }
  if (result.status === 502) {
    return detail ? `Model provider error: ${detail}.` : "The model provider request failed. Try again.";
  }
  return `Agent request failed (${result.status}).`;
}

function buildAgentHistory() {
  const turns = state.agentHistory.slice(-AGENT_HISTORY_LIMIT).map((turn) => ({
    question: turn.question.slice(0, 2000),
    answer: turn.answer.slice(0, 4000),
  }));
  let total = turns.reduce((sum, turn) => sum + turn.question.length + turn.answer.length, 0);
  while (turns.length > 1 && total > 12000) {
    const removed = turns.shift();
    total -= removed.question.length + removed.answer.length;
  }
  return turns;
}

async function askAgent(event) {
  event.preventDefault();
  if (state.agentBusy || !state.agentEnabled) return;
  const input = $("#agent-question");
  const button = $("#btn-agent-ask");
  const question = (input.value || "").trim();
  if (!question) return;

  const history = buildAgentHistory();
  state.agentBusy = true;
  button.disabled = true;
  button.classList.add("is-busy");
  input.disabled = true;
  appendAgentMessage("user", question);
  const pending = appendAgentPending();
  input.value = "";

  try {
    const result = await api(`${API}/agent/ask`, {
      method: "POST",
      body: { question, history },
      timeout: 90000,
    });
    pending.remove();
    if (result.ok && result.body && typeof result.body.answer === "string") {
      appendAgentMessage("assistant", result.body.answer, result.body.queries || []);
      state.agentHistory.push({ question, answer: result.body.answer });
      if (state.agentHistory.length > AGENT_HISTORY_LIMIT) {
        state.agentHistory = state.agentHistory.slice(-AGENT_HISTORY_LIMIT);
      }
    } else {
      appendAgentMessage("error", agentErrorText(result));
    }
  } catch (error) {
    pending.remove();
    appendAgentMessage("error", "Agent request failed. Try again.");
  } finally {
    state.agentBusy = false;
    button.classList.remove("is-busy");
    if (state.agentEnabled) {
      button.disabled = false;
      input.disabled = false;
    }
    input.focus();
  }
}

/* ---------- Research ---------- */

function renderResearchResult(result) {
  const container = $("#research-result");
  const body = result.body;

  if (result.ok && body && typeof body.count === "number") {
    container.innerHTML = `<div class="result-hero" role="status">
      <p class="result-hero-label">Patients matching cohort</p>
      <p class="result-hero-value">${fmtNum(body.count)}</p>
      <p>COUNT(DISTINCT patient_pseudo) after all cohort filters. Decision audited as allowed.</p>
    </div>`;
    return;
  }

  if (result.status === 403 && body?.error === "privacy_refusal") {
    container.innerHTML = `<div class="result-card is-danger" role="status">
      <svg class="icon" aria-hidden="true"><use href="#i-shield"></use></svg>
      <div>
        <h3>Privacy refusal · HTTP 403</h3>
        <p>The count is below the configured minimum group size, so the whole query is refused. No count, rows or threshold number is disclosed.</p>
        <div class="result-facts">
          <span class="chip chip-danger">${esc(body.error)}</span>
          <span class="chip chip-neutral">${esc(body.reason || "count below minimum group size")}</span>
          <span class="chip chip-neutral">audit: denied · k_anonymity</span>
        </div>
      </div>
    </div>`;
    return;
  }

  if (result.status === 429) {
    container.innerHTML = `<div class="result-card is-warning" role="status">
      <svg class="icon" aria-hidden="true"><use href="#i-cpu"></use></svg>
      <div>
        <h3>Rate limit exceeded · HTTP 429</h3>
        <p>${esc(body?.reason || "Client query rate limit exceeded.")} Wait for the sliding window to reset, then try again. The refusal is audited with cause <code>rate_limited</code>.</p>
      </div>
    </div>`;
    return;
  }

  if (result.status === 0) {
    container.innerHTML = `<div class="result-card is-danger" role="status">
      <svg class="icon" aria-hidden="true"><use href="#i-alert"></use></svg>
      <div><h3>Request failed</h3><p>${esc(result.error || "Network error")}</p></div>
    </div>`;
    return;
  }

  const detail = body?.detail || body?.reason || body?.error || `Unexpected response (HTTP ${result.status}).`;
  container.innerHTML = `<div class="result-card is-warning" role="status">
    <svg class="icon" aria-hidden="true"><use href="#i-alert"></use></svg>
    <div><h3>HTTP ${esc(result.status)}</h3><p>${esc(detail)}</p></div>
  </div>`;
}

async function runResearch() {
  const button = $("#btn-research");
  const container = $("#research-result");
  button.disabled = true;
  button.classList.add("is-busy");
  container.innerHTML = `<div class="empty-state"><p>Running privacy-guarded cohort query…</p><small>Waiting for the API response.</small></div>`;
  try {
    const result = await api(`${API}/queries/metformin-hba1c`);
    renderResearchResult(result);
    showResponse("research-response", result);
    state.reportsStale = true;
  } finally {
    button.disabled = false;
    button.classList.remove("is-busy");
  }
}

/* ---------- Aggregate explorer ---------- */

function currentDimension() {
  const checked = $('input[name="group_by"]:checked');
  return checked && DIMENSIONS[checked.value] ? checked.value : "diagnosis";
}

function buildAggregatePayload() {
  const dimension = state.aggregateDimension;
  const draft = state.aggregateDrafts[dimension] || {};
  const filters = {};
  for (const field of DIMENSIONS[dimension].fields) {
    const raw = String(draft[field.name] ?? "").trim();
    if (raw === "") continue;
    if (field.name === "metformin_only") {
      filters[field.name] = raw === "true";
    } else if (field.type === "number") {
      const num = Number(raw);
      filters[field.name] = Number.isFinite(num) ? num : raw;
    } else {
      filters[field.name] = raw;
    }
  }
  return { group_by: dimension, filters };
}

function updateRequestPreview() {
  const preview = $("#aggregate-request-preview");
  if (preview) preview.textContent = pretty(buildAggregatePayload());
}

function renderAggregateFilters() {
  const dimension = currentDimension();
  state.aggregateDimension = dimension;
  const config = DIMENSIONS[dimension];
  const draft = state.aggregateDrafts[dimension];
  $("#group-description").textContent = config.description;

  const container = $("#aggregate-filters");
  container.innerHTML = config.fields
    .map((field) => {
      const id = `filter-${field.name}`;
      const value = String(draft[field.name] ?? "");
      let control;
      if (field.type === "select") {
        const options = field.options
          .map(
            (option) =>
              `<option value="${esc(option.value)}" ${option.value === value ? "selected" : ""}>${esc(option.label)}</option>`,
          )
          .join("");
        control = `<select id="${id}" data-filter="${field.name}">${options}</select>`;
      } else {
        const step = field.step ? ` step="${esc(field.step)}"` : "";
        control = `<input id="${id}" data-filter="${field.name}" type="${field.type}" value="${esc(value)}" placeholder="${esc(field.placeholder || "")}"${step} autocomplete="off" />`;
      }
      const hint = field.hint ? `<span class="field-hint">${esc(field.hint)}</span>` : "";
      return `<div class="form-field"><label for="${id}">${esc(field.label)}</label>${control}${hint}</div>`;
    })
    .join("");
  updateRequestPreview();
}

function renderAggregateResult(result) {
  const container = $("#aggregate-result");
  const body = result.body;

  if (result.ok && body && Array.isArray(body.rows)) {
    const rows = body.rows;
    if (!rows.length) {
      container.innerHTML = `<div class="result-card is-info" role="status">
        <svg class="icon" aria-hidden="true"><use href="#i-check"></use></svg>
        <div>
          <h3>Allowed · empty result</h3>
          <p>No groups matched these filters. Empty aggregate results are allowed and the decision was audited as allowed.</p>
          <div class="result-facts"><span class="chip chip-neutral">group_by: ${esc(body.group_by)}</span></div>
        </div>
      </div>`;
      return;
    }
    const max = Math.max(...rows.map((row) => Number(row.patient_count) || 0), 1);
    const tableRows = rows
      .map((row, index) => {
        const count = Number(row.patient_count) || 0;
        const pct = Math.max(2, Math.round((count / max) * 100));
        return `<tr>
          <td class="rank-cell">${index + 1}</td>
          <td class="key-cell">${esc(row.key)}</td>
          <td>${esc(row.label)}</td>
          <td class="num">${fmtNum(count)}</td>
          <td class="bar-cell"><div class="bar-track" title="${esc(row.key)} · ${esc(row.label)}: ${fmtNum(count)} patients"><div class="bar-fill" style="width:${pct}%"></div></div></td>
        </tr>`;
      })
      .join("");
    container.innerHTML = `<div class="result-summary"><strong>${fmtNum(rows.length)}</strong> group${rows.length === 1 ? "" : "s"} returned <span>· sorted by patient_count desc</span></div>
      <div class="table-wrap">
        <table class="data-table" aria-label="Aggregate query results">
          <thead><tr><th class="rank-cell">#</th><th>Key</th><th>Label</th><th class="num">Patients</th><th>Relative count</th></tr></thead>
          <tbody>${tableRows}</tbody>
        </table>
      </div>`;
    return;
  }

  if (result.status === 403 && body?.error === "privacy_refusal") {
    container.innerHTML = `<div class="result-card is-danger" role="status">
      <svg class="icon" aria-hidden="true"><use href="#i-shield"></use></svg>
      <div>
        <h3>Privacy refusal · HTTP 403</h3>
        <p>At least one group cell is below the configured minimum group size. The whole query is refused — no partial rows, counts or threshold numbers are returned.</p>
        <div class="result-facts">
          <span class="chip chip-danger">${esc(body.error)}</span>
          <span class="chip chip-neutral">${esc(body.reason || "count below minimum group size")}</span>
          <span class="chip chip-neutral">audit: denied · k_anonymity</span>
        </div>
      </div>
    </div>`;
    return;
  }

  if (result.status === 422) {
    const detail = body?.detail || "invalid request";
    const cause = body?.cause || "validation";
    container.innerHTML = `<div class="result-card is-warning" role="status">
      <svg class="icon" aria-hidden="true"><use href="#i-alert"></use></svg>
      <div>
        <h3>Validation error · HTTP 422</h3>
        <p>${esc(detail)}. The response body is static and does not echo raw input values.</p>
        <div class="result-facts">
          <span class="chip chip-warning">detail: ${esc(detail)}</span>
          <span class="chip chip-neutral">cause: ${esc(cause)}</span>
          ${cause === "validation" ? '<span class="chip chip-neutral">audited: denied</span>' : ""}
        </div>
      </div>
    </div>`;
    return;
  }

  if (result.status === 429) {
    container.innerHTML = `<div class="result-card is-warning" role="status">
      <svg class="icon" aria-hidden="true"><use href="#i-cpu"></use></svg>
      <div>
        <h3>Rate limit exceeded · HTTP 429</h3>
        <p>${esc(body?.reason || "Client query rate limit exceeded.")} Wait for the sliding window to reset, then retry. Audited with cause <code>rate_limited</code>.</p>
      </div>
    </div>`;
    return;
  }

  if (result.status === 0) {
    container.innerHTML = `<div class="result-card is-danger" role="status">
      <svg class="icon" aria-hidden="true"><use href="#i-alert"></use></svg>
      <div><h3>Request failed</h3><p>${esc(result.error || "Network error")}</p></div>
    </div>`;
    return;
  }

  const detail = body?.detail || body?.reason || body?.error || `Unexpected response (HTTP ${result.status}).`;
  container.innerHTML = `<div class="result-card is-warning" role="status">
    <svg class="icon" aria-hidden="true"><use href="#i-alert"></use></svg>
    <div><h3>HTTP ${esc(result.status)}</h3><p>${esc(detail)}</p></div>
  </div>`;
}

async function runAggregate(event) {
  if (event) event.preventDefault();
  const payload = buildAggregatePayload();
  updateRequestPreview();
  const button = $("#btn-aggregate");
  const container = $("#aggregate-result");
  button.disabled = true;
  button.classList.add("is-busy");
  container.innerHTML = `<div class="empty-state"><p>Running aggregate query…</p><small>Whitelisted SQL with bound parameters.</small></div>`;
  try {
    const result = await api(`${API}/queries/aggregate`, { method: "POST", body: payload });
    renderAggregateResult(result);
    showResponse("aggregate-response", result);
    state.reportsStale = true;
  } finally {
    button.disabled = false;
    button.classList.remove("is-busy");
  }
}

/* ---------- Guardrails ---------- */

function renderGuardResult(result, test, echoFound) {
  const container = $("#guard-result");
  if (result.status === 422) {
    const detail = result.body?.detail || "invalid request";
    const cause = result.body?.cause || "validation";
    const echoChip = echoFound
      ? '<span class="chip chip-danger">input echoed in body</span>'
      : '<span class="chip chip-ok">input not echoed</span>';
    container.innerHTML = `<div class="result-card is-info" role="status">
      <svg class="icon" aria-hidden="true"><use href="#i-shield"></use></svg>
      <div>
        <h3>Rejected safely · HTTP 422</h3>
        <p>Static error body returned for <strong>${esc(test.label)}</strong>. The raw input value does not appear in the response.</p>
        <div class="result-facts">
          <span class="chip chip-warning">detail: ${esc(detail)}</span>
          <span class="chip chip-neutral">cause: ${esc(cause)}</span>
          <span class="chip chip-neutral">audit: denied · validation</span>
          ${echoChip}
        </div>
      </div>
    </div>`;
    return;
  }

  if (result.status === 429) {
    container.innerHTML = `<div class="result-card is-warning" role="status">
      <svg class="icon" aria-hidden="true"><use href="#i-cpu"></use></svg>
      <div>
        <h3>Rate limited before validation · HTTP 429</h3>
        <p>The rate limiter runs before whitelist validation, so this test consumed a slot and hit the budget first. Wait for the window to reset and retry.</p>
      </div>
    </div>`;
    return;
  }

  if (result.status === 0) {
    container.innerHTML = `<div class="result-card is-danger" role="status">
      <svg class="icon" aria-hidden="true"><use href="#i-alert"></use></svg>
      <div><h3>Request failed</h3><p>${esc(result.error || "Network error")}</p></div>
    </div>`;
    return;
  }

  const detail = result.body?.detail || result.body?.reason || result.body?.error || `Unexpected response (HTTP ${result.status}).`;
  container.innerHTML = `<div class="result-card is-warning" role="status">
    <svg class="icon" aria-hidden="true"><use href="#i-alert"></use></svg>
    <div><h3>Unexpected response · HTTP ${esc(result.status)}</h3><p>${esc(detail)}</p></div>
  </div>`;
}

async function runGuardTest(kind) {
  const test = GUARD_TESTS[kind];
  if (!test) return;
  const buttons = [$("#btn-test-group"), $("#btn-test-injection")];
  buttons.forEach((button) => {
    button.disabled = true;
  });
  $("#guard-request-preview").textContent = pretty(test.payload);
  $("#guard-result").innerHTML = `<div class="empty-state"><p>Sending ${esc(test.label)}…</p><small>Checking safe rejection behaviour.</small></div>`;
  try {
    const result = await api(`${API}/queries/aggregate`, { method: "POST", body: test.payload });
    const rawText = result.status === 0 ? result.error || "" : result.body === null ? "" : typeof result.body === "string" ? result.body : JSON.stringify(result.body);
    const echoFound = rawText.includes(test.echoToken);
    renderGuardResult(result, test, echoFound);
    showResponse("guard-response", result);
    state.reportsStale = true;
  } finally {
    buttons.forEach((button) => {
      button.disabled = false;
    });
  }
}

async function runRateTest() {
  if (state.rateRunning) return;
  const input = $("#rate-count");
  const count = Math.max(1, Math.min(150, parseInt(input.value, 10) || 65));
  input.value = String(count);
  const button = $("#btn-rate-test");
  const resultBox = $("#rate-result");
  const progressBox = $("#rate-progress");
  const fill = $("#rate-progress-fill");
  const bar = $("#rate-progress-bar");
  const progressText = $("#rate-progress-text");
  const progressPct = $("#rate-progress-pct");

  state.rateRunning = true;
  button.disabled = true;
  button.classList.add("is-busy");
  resultBox.innerHTML = "";
  progressBox.hidden = false;
  fill.style.width = "0%";
  bar.setAttribute("aria-valuenow", "0");
  progressPct.textContent = "0%";
  progressText.textContent = `Preparing ${count} requests…`;

  let ok = 0;
  let limited = 0;
  let other = 0;
  let first429 = null;
  let lastResult = null;
  let networkError = null;

  try {
    for (let index = 1; index <= count; index += 1) {
      const result = await api(`${API}/queries/metformin-hba1c`);
      lastResult = result;
      if (result.status === 200) ok += 1;
      else if (result.status === 429) {
        limited += 1;
        if (!first429) first429 = result;
      } else other += 1;

      const percent = Math.round((index / count) * 100);
      fill.style.width = `${percent}%`;
      progressPct.textContent = `${percent}%`;
      bar.setAttribute("aria-valuenow", String(percent));
      progressText.textContent = `Sent ${index} of ${count} · 200: ${ok} · 429: ${limited}${other ? ` · other: ${other}` : ""}`;

      if (result.status === 0) {
        networkError = result.error || "Network error";
        break;
      }
    }

    const sent = ok + limited + other;
    if (networkError) {
      resultBox.innerHTML = `<div class="result-card is-danger" role="status">
        <svg class="icon" aria-hidden="true"><use href="#i-alert"></use></svg>
        <div><h3>Rate test stopped</h3><p>${esc(networkError)} after ${fmtNum(sent)} request(s).</p></div>
      </div>`;
    } else {
      let heading = "Rate test complete";
      let tone = "is-info";
      let message = `Sent ${fmtNum(sent)} requests: ${fmtNum(ok)} returned 200 OK and ${fmtNum(limited)} returned 429 rate_limited${other ? `, ${fmtNum(other)} returned another status` : ""}.`;
      if (limited > 0) {
        tone = "is-warning";
        heading = `Rate limit triggered · ${fmtNum(limited)} of ${fmtNum(sent)} refused`;
        message += " Over-budget requests were refused with HTTP 429 and audited as denied with cause rate_limited.";
      } else if (ok > 0) {
        message += " No 429 appeared — the budget may be set higher than the number sent, or a new window started.";
      }
      resultBox.innerHTML = `<div class="result-card ${tone}" role="status">
        <svg class="icon" aria-hidden="true"><use href="#i-cpu"></use></svg>
        <div>
          <h3>${esc(heading)}</h3>
          <p>${esc(message)}</p>
          <div class="result-facts">
            <span class="chip chip-ok">200 OK: ${fmtNum(ok)}</span>
            <span class="chip chip-warning">429 rate_limited: ${fmtNum(limited)}</span>
            ${other ? `<span class="chip chip-danger">other: ${fmtNum(other)}</span>` : ""}
          </div>
        </div>
      </div>`;
    }
    if (first429 || lastResult) {
      showResponse("rate-response", first429 || lastResult, first429 ? "first 429 response" : "last response");
    }
    state.reportsStale = true;
  } finally {
    state.rateRunning = false;
    button.disabled = false;
    button.classList.remove("is-busy");
  }
}

/* ---------- Copy, theme, events ---------- */

async function copyText(text) {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
    } else {
      const area = document.createElement("textarea");
      area.value = text;
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.appendChild(area);
      area.select();
      const copied = document.execCommand("copy");
      area.remove();
      if (!copied) throw new Error("copy failed");
    }
    toast("Copied to clipboard");
  } catch (error) {
    toast("Copy failed — select the text manually");
  }
}

function initTheme() {
  const button = $("#btn-theme");
  const update = () => {
    const dark = document.documentElement.dataset.theme === "dark";
    const label = dark ? "Switch to light theme" : "Switch to dark theme";
    button.setAttribute("aria-label", label);
    button.title = label;
  };
  update();
  button.addEventListener("click", () => {
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    try {
      localStorage.setItem("mcdp-theme", next);
    } catch (error) {
      /* ignore storage failures */
    }
    update();
  });
}

function initEvents() {
  $$(".nav-item").forEach((button) => {
    button.addEventListener("click", () => showView(button.dataset.view));
  });

  document.addEventListener("click", (event) => {
    const gotoButton = event.target.closest("[data-goto]");
    if (gotoButton) {
      showView(gotoButton.dataset.goto);
      return;
    }
    const copyCommand = event.target.closest(".copy-btn");
    if (copyCommand) {
      copyText(copyCommand.dataset.copy || "");
      return;
    }
    const copyJson = event.target.closest(".copy-json");
    if (copyJson) {
      const viewer = copyJson.closest(".response-viewer");
      const block = viewer ? $("[data-body]", viewer) : null;
      copyText(block ? block.textContent : "");
    }
  });

  $("#btn-refresh").addEventListener("click", refreshAll);
  $("#btn-refresh-reports").addEventListener("click", async () => {
    const button = $("#btn-refresh-reports");
    button.disabled = true;
    button.classList.add("is-busy");
    try {
      await loadReports();
      toast("Reports reloaded");
    } finally {
      button.disabled = false;
      button.classList.remove("is-busy");
    }
  });

  $("#btn-research").addEventListener("click", runResearch);

  const form = $("#aggregate-form");
  form.addEventListener("change", (event) => {
    if (event.target.name === "group_by") {
      renderAggregateFilters();
      return;
    }
    const filterName = event.target.dataset?.filter;
    if (filterName) {
      state.aggregateDrafts[state.aggregateDimension][filterName] = event.target.value;
      updateRequestPreview();
    }
  });
  form.addEventListener("input", (event) => {
    const filterName = event.target.dataset?.filter;
    if (filterName) {
      state.aggregateDrafts[state.aggregateDimension][filterName] = event.target.value;
      updateRequestPreview();
    }
  });
  form.addEventListener("submit", runAggregate);

  $("#btn-preset").addEventListener("click", () => {
    const dimension = currentDimension();
    state.aggregateDrafts[dimension] = { ...DIMENSIONS[dimension].preset };
    renderAggregateFilters();
  });
  $("#btn-clear").addEventListener("click", () => {
    state.aggregateDrafts[state.aggregateDimension] = {};
    renderAggregateFilters();
  });

  $("#agent-form").addEventListener("submit", askAgent);
  $("#agent-question").addEventListener("keydown", (event) => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      $("#agent-form").requestSubmit();
    }
  });

  $("#btn-rate-test").addEventListener("click", runRateTest);
  $("#btn-test-group").addEventListener("click", () => runGuardTest("group"));
  $("#btn-test-injection").addEventListener("click", () => runGuardTest("injection"));
}

async function init() {
  initTheme();
  initEvents();
  renderAggregateFilters();

  const hash = window.location.hash.replace(/^#/, "");
  const initialView = VIEW_META[hash] ? hash : "overview";
  showView(initialView, { updateHash: false, load: false });
  await Promise.all([checkHealth(), loadReports(), loadAgentStatus()]);
}

document.addEventListener("DOMContentLoaded", init);
