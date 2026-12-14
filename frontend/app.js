const $ = (id) => document.getElementById(id);

const form = $("inspect-form");
const urlInput = $("url");
const goalInput = $("goal");
const button = $("inspect-btn");
const statusEl = $("status");
const emptyEl = $("empty");
const reportEl = $("report");
const tbody = document.querySelector("#results tbody");
const filterInput = $("filter");
const selectAll = $("select-all");
const selectionCard = $("selection-card");

const state = { data: null, selected: new Set() };
const modelCard = $("model-card");
const shotImg = $("shot");
const shotLayer = $("shot-boxes");
const boxes = new Map();
const rowsById = new Map();
let hoveredId = null;
const askButton = $("ask-btn");

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function elementCell(item) {
  const td = el("td");
  td.append(el("div", "tag", `<${item.tag}>`));
  const text = [item.text, item.label && `(label: ${item.label})`]
    .filter(Boolean)
    .join(" ");
  if (text) td.append(el("div", "label-text", text));
  return td;
}

function attributesCell(item) {
  const lines = Object.entries(item.attributes).map(([k, v]) => `${k}="${v}"`);
  return el("td", "attrs", lines.join("\n"));
}

function locatorsCell(locators) {
  const td = el("td");
  if (!locators.length) {
    td.append(el("span", "none", "none found"));
    return td;
  }
  for (const loc of locators) {
    const row = el("div", "loc");
    const badge = el(
      "span",
      "badge " + (loc.unique ? "ok" : "warn"),
      loc.unique ? "unique" : `${loc.match_count} matches`
    );
    row.append(badge, el("code", "", loc.code));
    td.append(row);
  }
  return td;
}

// Why an element that isn't a button, link or field was collected (runner/inspector.py)
const FOUND_BY_TIPS = {
  onclick: "Not a button or link, but it has an onclick attribute. Check that it really does something.",
  tabindex: "Not a button or link, but it can get keyboard focus (tabindex). Check that it really does something.",
  pointer_cursor: "Not a button or link, but the mouse pointer turns into a hand over it, so a script probably handles its click. Check that it really does something.",
};

function chipWithTip(cls, text, tip) {
  const chip = el("span", cls, text);
  chip.title = tip;
  return chip;
}

function stateCell(item) {
  const td = el("td", "state");
  td.append(
    el("span", "chip" + (item.visible ? "" : " off"), item.visible ? "visible" : "hidden"),
    el("span", "chip" + (item.enabled ? "" : " off"), item.enabled ? "enabled" : "disabled"),
    ...(item.clipped ? [chipWithTip("chip off", "inside a hidden area",
      "It has a size, but lies outside the area that shows it, so it can't be seen yet (e.g. an overlay shown on hover). A test may need a hover first.")] : []),
    ...(item.found_by ? [chipWithTip("chip guess", "clickable?", FOUND_BY_TIPS[item.found_by] || item.found_by)] : []),
    // kept after a repair (Step 5): the code still uses it, but the last rescan didn't find it
    ...(item.missing ? [el("span", "chip off", "not found in the last rescan")] : [])
  );
  if (item.form) td.append(el("span", "chip", `form: ${item.form}`));
  return td;
}

function matchesFilter(item, query) {
  if (!query) return true;
  const haystack = [
    item.tag,
    item.text,
    item.label,
    ...Object.entries(item.attributes).flat(),
  ]
    .join(" ")
    .toLowerCase();
  return haystack.includes(query);
}

function renderRows() {
  const query = filterInput.value.trim().toLowerCase();
  const rows = state.data.elements.filter((item) => matchesFilter(item, query));

  tbody.replaceChildren();
  rowsById.clear();
  for (const item of rows) {
    const tr = el("tr");
    rowsById.set(item.id, tr);
    tr.classList.toggle("hover", item.id === hoveredId);
    tr.addEventListener("mouseenter", () => setHover(item.id, true));
    tr.addEventListener("mouseleave", () => setHover(null));
    tr.classList.toggle("selected", state.selected.has(item.id));

    const checkCell = el("td", "check");
    const box = document.createElement("input");
    box.type = "checkbox";
    box.checked = state.selected.has(item.id);
    box.setAttribute("aria-label", `Select element ${item.id}`);
    box.addEventListener("change", () => {
      if (box.checked) state.selected.add(item.id);
      else state.selected.delete(item.id);
      tr.classList.toggle("selected", box.checked);
      updateSelection(rows);
    });
    checkCell.append(box);

    tr.append(
      checkCell,
      el("td", "", String(item.id)),
      elementCell(item),
      attributesCell(item),
      locatorsCell(item.locators),
      stateCell(item)
    );
    tbody.append(tr);
  }

  $("count").textContent =
    `${rows.length} of ${state.data.elements.length} shown`;
  updateSelection(rows);
}

function updateSelection(visibleRows) {
  const count = state.selected.size;
  const summary = $("selection-summary");
  summary.textContent = `${count} element${count === 1 ? "" : "s"} selected`;
  summary.hidden = count === 0;
  $("clear-selection").hidden = count === 0;

  const visibleSelected = visibleRows.filter((r) => state.selected.has(r.id)).length;
  selectAll.checked = visibleRows.length > 0 && visibleSelected === visibleRows.length;
  selectAll.indeterminate =
    visibleSelected > 0 && visibleSelected < visibleRows.length;

  for (const [id, node] of boxes) node.classList.toggle("selected", state.selected.has(id));
}

function scrollWithin(container, node, topGap = 16) {
  const c = container.getBoundingClientRect();
  const n = node.getBoundingClientRect();
  if (n.top < c.top + topGap) container.scrollTop -= c.top + topGap - n.top;
  else if (n.bottom > c.bottom - 16) container.scrollTop += n.bottom - c.bottom + 16;
}

function setHover(id, fromTable = false) {
  boxes.get(hoveredId)?.classList.remove("hover");
  rowsById.get(hoveredId)?.classList.remove("hover");
  hoveredId = id;
  if (id === null) return;
  const node = boxes.get(id);
  node?.classList.add("hover");
  rowsById.get(id)?.classList.add("hover");
  if (fromTable && node) scrollWithin($("shot-wrap"), node);
}

function toggleFromPreview(id) {
  if (state.selected.has(id)) state.selected.delete(id);
  else state.selected.add(id);
  if (!rowsById.has(id)) filterInput.value = "";
  renderRows();
  const tr = rowsById.get(id);
  scrollWithin(document.querySelector(".table-wrap"), tr, 48);
  tr.classList.remove("flash");
  void tr.offsetWidth;
  tr.classList.add("flash");
}

function describe(item) {
  const name = item.label || item.text || item.attributes["aria-label"] ||
    item.attributes.placeholder || item.attributes.name || "";
  return `#${item.id} <${item.tag}>${name ? " " + name : ""}`;
}

function drawBoxes() {
  const width = shotImg.naturalWidth;
  const height = shotImg.naturalHeight;
  shotLayer.replaceChildren();
  boxes.clear();
  for (const item of state.data.elements) {
    const b = item.box;
    if (!b || !item.visible || b.y >= height) continue;
    const node = el("button", "shot-box");
    node.type = "button";
    node.title = describe(item);
    node.style.left = `${(b.x / width) * 100}%`;
    node.style.top = `${(b.y / height) * 100}%`;
    node.style.width = `${(b.w / width) * 100}%`;
    node.style.height = `${(Math.min(b.h, height - b.y) / height) * 100}%`;
    node.append(el("span", "shot-num", String(item.id)));
    node.addEventListener("click", () => toggleFromPreview(item.id));
    node.addEventListener("mouseenter", () => setHover(item.id));
    node.addEventListener("mouseleave", () => setHover(null));
    node.classList.toggle("selected", state.selected.has(item.id));
    shotLayer.append(node);
    boxes.set(item.id, node);
  }
}

function renderPreview(data) {
  shotLayer.replaceChildren();
  boxes.clear();
  $("preview-card").hidden = !data.has_screenshot;
  if (!data.has_screenshot) {
    shotImg.removeAttribute("src");
    return;
  }
  shotImg.onload = drawBoxes;
  shotImg.src = shotUrl(data);
  $("shot-wrap").scrollTop = 0;
}

function renderReport(data) {
  state.data = data;
  state.selected.clear();
  refreshUsage(); // the usage bar now shows this page's averages (Step 6)
  if ($("stage-dashboard").hidden) setCaseStamp(pageCaseStamp());

  const unique = data.elements.filter((e) => e.locators.some((l) => l.unique)).length;
  $("page-title").textContent = data.title || "(untitled page)";
  const link = $("page-url");
  link.textContent = data.url;
  link.href = data.url;
  $("page-meta").textContent =
    `HTTP ${data.http_status ?? "?"} · ${data.scan_seconds}s · ${data.browser}`;
  $("stat-total").textContent = data.element_count;
  $("stat-unique").textContent = unique;
  $("stat-weak").textContent = data.elements.length - unique;

  const warnings = $("warnings");
  warnings.replaceChildren(...data.warnings.map((w) => el("li", "", w)));
  warnings.hidden = data.warnings.length === 0;

  $("raw").textContent = JSON.stringify(data, null, 2);
  filterInput.value = "";
  emptyEl.hidden = true;
  reportEl.hidden = false;
  selectionCard.hidden = false;
  modelCard.hidden = true;
  hoveredId = null;
  renderRows();
  renderPreview(data);
  enablePlanStage();
  openPlan(); // loads this inspection's plan, so Code and Run unlock when they can (plan.js)
}

// ---------- stages (Inspect, Plan, ...) ----------

const stageButtons = document.querySelectorAll(".stage[data-stage]");
const stageViews = {
  dashboard: $("stage-dashboard"),
  inspect: $("stage-inspect"), plan: $("stage-plan"), code: $("stage-code"), run: $("stage-run"),
  maintain: $("stage-maintain"),
};

// The screenshot of an inspection. After a repair (Step 5) the plan works with a rescan:
// screenshot_id then names the rescan, while inspection_id stays the plan's own.
function shotUrl(data) {
  return `/api/inspections/${encodeURIComponent(data.screenshot_id || data.inspection_id)}/screenshot`;
}

// The brass stamp in the header: the site under investigation, or on the dashboard how many
// pages there are (set by renderDashboard).
function setCaseStamp(text) {
  $("case-stamp").textContent = text || "";
  $("case-stamp").hidden = !text;
}

function pageCaseStamp() {
  if (!state.data) return "";
  try { return "Case · " + new URL(state.data.url).host; } catch { return ""; }
}

function showStage(name) {
  $("pipeline-nav").hidden = name === "dashboard";
  setCaseStamp(name === "dashboard" ? "" : pageCaseStamp());
  $("usage-bar").hidden = name === "dashboard" || !usageState.report;
  for (const btn of stageButtons) {
    const active = btn.dataset.stage === name;
    btn.classList.toggle("active", active);
    if (active) btn.setAttribute("aria-current", "step");
    else btn.removeAttribute("aria-current");
  }
  for (const [key, view] of Object.entries(stageViews)) view.hidden = key !== name;
  if (name === "dashboard" && typeof loadDashboard === "function") loadDashboard(); // in dashboard.js
  if (name === "plan") openPlan(); // in plan.js
  if (name === "code") openCode(); // in code.js
  if (name === "run") openRun(); // in run.js
  if (name === "maintain") openMaintain(); // in maintain.js
}

for (const btn of stageButtons) {
  btn.addEventListener("click", () => showStage(btn.dataset.stage));
}

function enablePlanStage() {
  const btn = document.querySelector('.stage[data-stage="plan"]');
  btn.disabled = false;
  btn.title = "Design test cases for this inspection";
}

// ---------- model progress (used by every tab) ----------

// While a request that calls the model runs, poll GET /api/progress/{id} and describe it.
// Ollama doesn't know how long a reply will be, so this shows the stage, the time and a
// live count of streamed chunks (about one token each, labelled as an estimate).
const PROGRESS_POLL_MS = 700;

function newCallId() {
  return crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

function progressText(p, started) {
  const seconds = Math.round((Date.now() - started) / 1000);
  if (!p || p.state === "waiting") return `Preparing the request... ${seconds}s`;
  if (p.state === "done") return `Finishing... ${seconds}s`;
  const stage = p.stage || "Model";
  const call = p.calls > 1 ? ` (model call ${p.calls})` : "";
  if (p.state === "reading_prompt") {
    return `${stage}${call}: the model is reading the prompt... ${seconds}s`;
  }
  return `${stage}${call}: writing, ~${p.chunks} tokens so far... ${seconds}s`;
}

// Runs request(callId); the request must send callId in the X-Call-Id header.
// show(text) is called with a progress line until the request settles.
async function withModelProgress(request, show) {
  const callId = newCallId();
  const started = Date.now();
  let running = true;
  show(progressText(null, started));
  const timer = setInterval(async () => {
    let p = null;
    try {
      const response = await fetch(`/api/progress/${encodeURIComponent(callId)}`);
      if (response.ok) p = await response.json();
    } catch { /* keep the last line; the request itself reports errors */ }
    if (running) show(progressText(p, started));
  }, PROGRESS_POLL_MS);
  try {
    return await request(callId);
  } finally {
    running = false;
    clearInterval(timer);
    refreshUsage(); // the averages include this call now (Step 6)
  }
}

// Marks a status line as "model working" (animated bar) and explains the token estimate.
function setWorking(node, working) {
  node.classList.toggle("working", working);
  node.title = working
    ? "Live count of streamed chunks (about one token each). The exact token counts from Ollama are shown when the call ends."
    : "";
}

function showModelResult(answer, usage, isError) {
  modelCard.className = isError ? "card error" : "card";
  $("model-answer").textContent = answer;
  $("model-usage").replaceChildren(...(usage ? usageNodes(usage, { askAgain: () => askModel(true) }) : []));
  modelCard.hidden = false;
}

// ---------- model usage labels and averages (Step 6) ----------

function tokenText(value) {
  return value == null ? "not reported by Ollama" : String(value);
}

// "2026-12-13T19:55:27+00:00" → "2026-12-13 19:55" (shared by usage, history and maintain.js)
function when(iso) {
  return (iso || "").replace("T", " ").slice(0, 16);
}

// One usage line: tokens and time from Ollama, and whether this was a fresh call, an
// answer reused from the cache (an identical request), or a stored result shown again.
function usageText(u, how) {
  const head = `${u.model}${u.model_digest ? ` (${u.model_digest})` : ""}` +
    ` · Prompt tokens: ${tokenText(u.prompt_tokens)} · Output tokens: ${tokenText(u.output_tokens)}`;
  const attempts = u.attempts > 1 ? ` · ${u.attempts} attempts` : "";
  if (u.reused) {
    return `${head} · Reused: an identical request was answered from the cache in ${u.response_time_s}s, ` +
      `no model time (the original call, ${when(u.reused_from)}, took ${u.original_response_time_s ?? "?"}s)`;
  }
  if (how === "stored") {
    return `${head} · Response time: ${u.response_time_s}s${attempts} · Stored result` +
      (u.time ? ` of the call on ${when(u.time)}` : "") + ": no new model call";
  }
  return `${head} · Response time: ${u.response_time_s}s${attempts} · Fresh call`;
}

// The usage line with its kind chip, plus "Ask again" when the answer was reused.
function usageNodes(u, { how, askAgain } = {}) {
  const kind = u.reused ? "reused" : how === "stored" ? "stored" : "fresh";
  const nodes = [el("span", "usage-kind " + kind, kind), el("span", "", " " + usageText(u, how))];
  if (u.reused && askAgain) {
    const btn = el("button", "link", "Ask again (fresh call)");
    btn.type = "button";
    btn.title = "Skip the cache and call the model again; the new answer replaces the stored one";
    btn.addEventListener("click", askAgain);
    nodes.push(el("span", "", " "), btn);
  }
  return nodes;
}

const usageState = { report: null, listeners: [] }; // listeners: tabs that show stored usage

async function refreshUsage() {
  const id = state.data?.inspection_id;
  try {
    const response = await fetch("/api/usage" + (id ? `?inspection_id=${encodeURIComponent(id)}` : ""));
    if (!response.ok) return;
    usageState.report = await response.json();
  } catch {
    return; // the bar is a convenience
  }
  renderUsageBar();
  if ($("usage-dialog").open) renderUsageDialog();
  for (const listener of usageState.listeners) listener();
}

// The logged calls that made a stored result (to label it "stored" after a reload).
function storedCalls(match) {
  return (usageState.report?.calls || []).filter(match).reverse(); // oldest first
}

function avgText(s) {
  return s && s.calls ? `${s.avg_response_time_s}s avg over ${s.calls} call${s.calls === 1 ? "" : "s"}` : "no calls yet";
}

function renderUsageBar() {
  const r = usageState.report;
  if (!r) return;
  const parts = [];
  if (r.page) parts.push(`This page: ${avgText(r.page)}` + (r.page.reused ? ` + ${r.page.reused} reused` : ""));
  parts.push(`Session: ${avgText(r.session)}` + (r.session.reused ? ` + ${r.session.reused} reused` : ""));
  const b = r.browser;
  const browser = [];
  if (b?.inspections.count) browser.push(`scan ${b.inspections.avg_scan_s}s`);
  if (b?.runs.tests) browser.push(`test ${b.runs.avg_test_s}s`);
  const nodes = [el("span", "usage-bar-label", "Model time"), el("span", "", parts.join(" · "))];
  if (browser.length) nodes.push(el("span", "usage-bar-label browser", "Browser time"), el("span", "", browser.join(", ") + " avg"));
  nodes.push(el("span", "usage-bar-more", "Details"));
  $("usage-bar").replaceChildren(...nodes);
  $("usage-bar").hidden = !$("stage-dashboard").hidden;
}

function statsRow(label, s) {
  const tr = el("tr");
  tr.append(el("th", "", label));
  const values = s
    ? [s.calls, s.avg_response_time_s == null ? "—" : `${s.avg_response_time_s}s`,
      s.total_response_time_s ? `${s.total_response_time_s}s` : "—",
      s.avg_prompt_tokens ?? "—", s.avg_output_tokens ?? "—", s.tokens_not_reported, s.errors,
      s.reused ? `${s.reused} (saved ${s.saved_time_s}s)` : "0"]
    : ["—", "—", "—", "—", "—", "—", "—", "—"];
  for (const value of values) tr.append(el("td", "", String(value)));
  return tr;
}

function renderUsageDialog() {
  const r = usageState.report;
  if (!r) return;
  const table = el("table", "compact usage-table");
  const head = el("tr");
  for (const h of ["", "Fresh calls", "Avg response", "Total", "Avg prompt tok.", "Avg output tok.",
    "Tokens not reported", "Errors", "Reused"]) head.append(el("th", "", h));
  table.append(head, statsRow("This page", r.page), statsRow("This session", r.session), statsRow("All time", r.all));
  const parts = [
    el("p", "helper", "Averages count fresh model calls only. A reused answer (an identical request answered "
      + "from the cache) took no model time, so it is counted apart, with the model time it saved. "
      + "Token counts are Ollama's own; none are estimated."),
    el("div", "table-wrap", ""),
  ];
  parts[1].append(table);
  const b = r.browser;
  if (b) {
    parts.push(el("h3", "", "Browser time (not model time)"),
      el("p", "", `Inspections: ${b.inspections.count}, ${b.inspections.avg_scan_s ?? "—"}s avg per scan. `
        + `Test runs: ${b.runs.count}, ${b.runs.avg_run_s ?? "—"}s avg per run, `
        + `${b.runs.avg_test_s ?? "—"}s avg per test (${b.runs.tests} tests).`));
  }
  if (r.page) {
    const by = Object.entries(r.page.by_purpose || {});
    parts.push(el("h3", "", "This page by purpose"), el("p", "", by.length
      ? by.map(([p, s]) => `${p}: ${s.calls} fresh${s.avg_response_time_s != null ? ` (${s.avg_response_time_s}s avg)` : ""}`
        + (s.reused ? `, ${s.reused} reused` : "")).join(" · ")
      : "No model calls for this page yet."));
    const calls = el("table", "compact usage-calls");
    const ch = el("tr");
    for (const h of ["Time (UTC)", "Purpose", "Plan, version", "Prompt tok.", "Output tok.", "Response", "Kind"]) ch.append(el("th", "", h));
    calls.append(ch);
    for (const c of r.calls) {
      const tr = el("tr", c.error ? "error-row" : c.reused ? "reused-row" : "");
      const kind = c.error ? `error: ${c.error}` : c.reused ? `reused (original ${c.original_response_time_s ?? "?"}s)` : "fresh";
      const version = c.version ?? c.plan_version;
      for (const value of [when(c.time), c.purpose, c.plan_id ? `#${c.plan_id}${version ? ` v${version}` : ""}` : "—",
        tokenText(c.prompt_tokens), tokenText(c.output_tokens),
        c.response_time_s != null ? `${c.response_time_s}s` : "—", kind]) {
        tr.append(el("td", "", String(value)));
      }
      calls.append(tr);
    }
    const wrap = el("div", "table-wrap", "");
    wrap.append(calls);
    parts.push(el("h3", "", `Model calls for this page (${r.calls.length})`), wrap);
  }
  parts.push(el("p", "muted", `Session ${r.session_id} (since the backend started). Cache: ${r.cache.entries} `
    + `stored answer${r.cache.entries === 1 ? "" : "s"}, reused ${r.cache.hits} time${r.cache.hits === 1 ? "" : "s"}.`));
  $("usage-body").replaceChildren(...parts);
}

$("usage-bar").addEventListener("click", () => {
  renderUsageDialog();
  $("usage-dialog").showModal();
});
$("usage-close").addEventListener("click", () => $("usage-dialog").close());

// "Summarize" on the Inspect tab. fresh: skip the cache ("Ask again").
async function askModel(fresh = false) {
  askButton.disabled = true;
  const answerNode = $("model-answer");
  showModelResult("Summarizing...", null, false);
  setWorking(answerNode, true);
  try {
    const data = await withModelProgress(async (callId) => {
      const response = await fetch("/api/summarize" + (fresh ? "?fresh=true" : ""), {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Call-Id": callId },
        body: JSON.stringify({
          inspection_id: state.data.inspection_id,
          goal: goalInput.value.trim() || null,
          element_ids: [...state.selected],
        }),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail || "Model call failed");
      return body;
    }, (text) => { answerNode.textContent = text; });
    setWorking(answerNode, false);
    showModelResult(data.answer, data.usage, false);
  } catch (err) {
    setWorking(answerNode, false);
    showModelResult("Error: " + err.message, null, true);
  } finally {
    askButton.disabled = false;
  }
}

askButton.addEventListener("click", () => askModel(false));

filterInput.addEventListener("input", renderRows);

selectAll.addEventListener("change", () => {
  const query = filterInput.value.trim().toLowerCase();
  for (const item of state.data.elements.filter((i) => matchesFilter(i, query))) {
    if (selectAll.checked) state.selected.add(item.id);
    else state.selected.delete(item.id);
  }
  renderRows();
});

$("clear-selection").addEventListener("click", () => {
  state.selected.clear();
  renderRows();
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  button.disabled = true;
  statusEl.className = "";
  statusEl.textContent = "Inspecting...";

  try {
    const response = await fetch("/api/inspect", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        url: urlInput.value.trim(),
      }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || "Inspection failed");
    renderReport(data);
    statusEl.textContent = "";
    loadRecent();
  } catch (err) {
    statusEl.className = "error";
    statusEl.textContent = "Error: " + err.message;
  } finally {
    button.disabled = false;
  }
});

// ---------- recent inspections (Step 4) ----------

async function loadRecent() {
  try {
    const response = await fetch("/api/inspections");
    if (!response.ok) return;
    const items = await response.json();
    $("recent-card").hidden = items.length === 0;
    $("recent-list").replaceChildren(...items.slice(0, 12).map((item) => {
      const li = el("li");
      const btn = el("button", "recent-item");
      btn.type = "button";
      btn.title = item.url || "";
      const host = (() => { try { return new URL(item.url).host; } catch { return item.url || ""; } })();
      btn.append(
        el("span", "recent-title", item.title || "(untitled page)"),
        el("span", "muted", `${host} · ${(item.scanned_at || "").replace("T", " ").slice(0, 16)}`)
      );
      // A rescan (Step 5) belongs to a plan: clicking it opens that plan's inspection.
      const opens = item.rescan_of?.inspection_id || item.inspection_id;
      if (item.rescan_of) {
        btn.append(el("span", "recent-plan rescan", `rescan for plan #${item.rescan_of.plan_id} · ${item.rescan_of.status}`));
      } else if (item.plan) {
        btn.append(el("span", "recent-plan " + item.plan.status, `plan ${item.plan.status}`));
      }
      if (state.data?.inspection_id === item.inspection_id) btn.classList.add("current");
      btn.addEventListener("click", () => reopenInspection(opens));
      li.append(btn);
      return li;
    }));
  } catch {
    /* the list is a convenience; ignore errors */
  }
}

refreshUsage();

async function reopenInspection(id) {
  statusEl.className = "";
  statusEl.textContent = "Opening...";
  try {
    // current=true: after a repair, the rescan with the plan's element numbers (Step 5)
    const response = await fetch(`/api/inspections/${encodeURIComponent(id)}?current=true`);
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || "Could not open it");
    urlInput.value = data.url;
    renderReport(data);
    statusEl.textContent = "";
    loadRecent();
    showStage("inspect");
  } catch (err) {
    statusEl.className = "error";
    statusEl.textContent = "Error: " + err.message;
  }
}

loadRecent();
