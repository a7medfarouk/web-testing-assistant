// Root Dashboard view: KPI summary, quick inspect, search/filter, paginated tested-page cards.

const dashState = {
  page: 1,
  pageSize: 6,
  q: "",
  status: "all",
  timer: null,
  busy: false,
};

function dashTimeAgo(iso) {
  if (!iso) return "";
  const ms = Date.now() - Date.parse(iso);
  if (!Number.isFinite(ms) || ms < 0) return iso.replace("T", " ").slice(0, 16);
  const mins = Math.floor(ms / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins}m ago`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  return `${days}d ago`;
}

function dashBadge(kind, text) {
  return el("span", `dash-badge ${kind}`, text);
}

function dashCard(item) {
  const card = el("article", "card dash-card");
  card.tabIndex = 0;
  card.setAttribute("role", "button");
  card.setAttribute("aria-label", `Open pipeline for ${item.title || item.url || item.inspection_id}`);

  const thumbWrap = el("div", "dash-thumb");
  if (item.has_screenshot) {
    const img = document.createElement("img");
    img.src = `/api/inspections/${encodeURIComponent(item.screenshot_id || item.inspection_id)}/screenshot`;
    img.alt = "";
    img.loading = "lazy";
    thumbWrap.append(img);
  } else {
    thumbWrap.append(el("span", "muted", "No preview"));
  }

  const body = el("div", "dash-card-body");

  const head = el("div", "dash-card-head");
  const titleWrap = el("div", "dash-card-titles");
  titleWrap.append(
    el("div", "dash-card-title", item.title || "(untitled page)"),
    el("div", "dash-card-url mono muted", item.url || "")
  );
  const metaParts = [];
  if (item.element_count != null) metaParts.push(`${item.element_count} elements`);
  const ago = dashTimeAgo(item.scanned_at);
  if (ago) metaParts.push(ago);
  head.append(titleWrap, el("div", "dash-card-meta muted", metaParts.join(" · ")));

  const goalText = item.plan?.goal || "";
  const goalEl = el("p", "dash-card-goal", goalText || "No testing goal set yet.");
  if (!goalText) goalEl.classList.add("muted");

  const footer = el("div", "dash-card-footer");
  const badges = el("div", "dash-badges");

  if (item.plan) {
    const p = item.plan;
    if (p.status === "approved") {
      badges.append(dashBadge("ok", `Plan v${p.approved_version || p.version || 1} Approved`));
    } else {
      badges.append(dashBadge("warn", `Plan v${p.version || 1} Draft`));
    }
  } else {
    badges.append(dashBadge("neutral", "Inspected only"));
  }

  if (item.code) {
    if (item.code.ready) badges.append(dashBadge("ok", "Code Ready"));
    else if (item.code.stale) badges.append(dashBadge("warn", "Code Stale"));
    else badges.append(dashBadge("danger", `Code: ${item.code.errors} error${item.code.errors === 1 ? "" : "s"}`));
  } else if (item.plan) {
    badges.append(dashBadge("neutral", "No code yet"));
  }

  if (item.last_run) {
    const r = item.last_run;
    const allGood = r.failed === 0 && r.status === "finished" && r.total > 0;
    badges.append(dashBadge(allGood ? "ok" : "danger", `Run: ${r.passed}/${r.total} passed`));
  }

  if (item.maintenance?.open_rescan_id) {
    badges.append(dashBadge("warn", "Rescan open"));
  } else if (item.maintenance?.repairs_applied > 0) {
    const n = item.maintenance.repairs_applied;
    badges.append(dashBadge("info", `${n} repair${n === 1 ? "" : "s"}`));
  }

  const openLink = el("span", "dash-open-link", "Open pipeline →");
  footer.append(badges, openLink);

  body.append(head, goalEl, footer);
  card.append(thumbWrap, body);

  const open = () => reopenInspection(item.inspection_id);
  card.addEventListener("click", open);
  card.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      open();
    }
  });
  return card;
}

function renderDashPagination(data) {
  const nav = $("dash-pagination");
  if (data.total <= data.page_size) {
    nav.hidden = true;
    nav.replaceChildren();
    return;
  }
  nav.hidden = false;
  const nodes = [];

  const prev = el("button", "secondary small", "Previous");
  prev.type = "button";
  prev.disabled = data.page <= 1;
  prev.addEventListener("click", () => {
    dashState.page = Math.max(1, data.page - 1);
    loadDashboard();
  });
  nodes.push(prev);

  for (let p = 1; p <= data.total_pages; p++) {
    const btn = el("button", p === data.page ? "dash-page-btn active" : "dash-page-btn", String(p));
    btn.type = "button";
    if (p === data.page) btn.setAttribute("aria-current", "page");
    btn.addEventListener("click", () => {
      dashState.page = p;
      loadDashboard();
    });
    nodes.push(btn);
  }

  const next = el("button", "secondary small", "Next");
  next.type = "button";
  next.disabled = data.page >= data.total_pages;
  next.addEventListener("click", () => {
    dashState.page = Math.min(data.total_pages, data.page + 1);
    loadDashboard();
  });
  nodes.push(next);

  nodes.push(el("span", "muted dash-page-info", `Page ${data.page} of ${data.total_pages} · ${data.total} pages total`));
  nav.replaceChildren(...nodes);
}

function renderDashboard(data) {
  const s = data.summary;
  $("dash-kpi-pages").textContent = String(s.pages_tested);
  $("dash-case-no").textContent = `Case Nº ${String(s.pages_tested + 1).padStart(3, "0")}`; // the next page's number
  $("dash-case-no").hidden = false;
  if (!$("stage-dashboard").hidden) {
    setCaseStamp(`Case files · ${s.pages_tested} page${s.pages_tested === 1 ? "" : "s"}`); // in app.js
  }
  $("dash-kpi-approved").textContent = String(s.approved_plans);
  $("dash-kpi-passing").textContent = `${s.latest_passed} / ${s.latest_total}`;
  $("dash-kpi-repairs").textContent = String(s.repairs_applied);

  const labels = {
    all: `All (${data.counts.all})`,
    approved: data.counts.approved ? `Approved (${data.counts.approved})` : "Approved",
    failing: data.counts.failing ? `Failing (${data.counts.failing})` : "Failing",
    needs_repair: data.counts.needs_repair ? `Needs repair (${data.counts.needs_repair})` : "Needs repair",
  };
  for (const btn of document.querySelectorAll(".dash-filter")) {
    const key = btn.dataset.status;
    btn.textContent = labels[key] || btn.textContent;
    btn.classList.toggle("active", key === dashState.status);
  }

  const start = data.total ? (data.page - 1) * data.page_size + 1 : 0;
  const end = data.total ? start + data.items.length - 1 : 0;
  $("dash-showing").textContent = data.total
    ? `Showing ${start}–${end} of ${data.total} page${data.total === 1 ? "" : "s"}`
    : "0 pages";

  $("dash-empty").hidden = data.items.length > 0;
  $("dash-grid").replaceChildren(...data.items.map(dashCard));
  renderDashPagination(data);
}

// All-time model usage in the KPI cards and the token charts. Fresh calls only (reused answers apart).
async function loadDashboardUsage() {
  try {
    const response = await fetch("/api/usage?points=true");
    if (!response.ok) return;
    const r = await response.json();
    const all = r.all;
    const spent = (all.total_prompt_tokens ?? NaN) + (all.total_output_tokens ?? NaN);
    $("dash-kpi-spent").textContent = Number.isFinite(spent) ? shortNumber(spent) : "—";
    $("dash-kpi-spent").title = Number.isFinite(spent) ? `${spent.toLocaleString("en-US")} tokens` : "";
    $("dash-kpi-calls").textContent = String(all.calls);
    $("dash-kpi-response").textContent = all.avg_response_time_s == null ? "—" : `${all.avg_response_time_s}s`;
    $("dash-kpi-tokens").textContent = all.avg_prompt_tokens == null ? "—"
      : `${all.avg_prompt_tokens} / ${all.avg_output_tokens ?? "—"}`;
    chartState.report = r;
    drawTokenCharts();
  } catch {
    /* ignore transient load errors */
  }
}

// ---------- token charts (plain SVG; colours come from --chart-in / --chart-out in style.css) ----------

const STEP_NAMES = { summarize: "Summarize", plan_design: "Plan design", plan_refine: "Plan refine",
  code_generate: "Code generation", code_fix: "Code fix", run_revise: "Run revision" };
const chartState = { report: null, timer: null };

function svgNode(tag, attrs = {}) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, String(value));
  return node;
}

// 950, 14.3K, 1.2M: the KPI card shows the size, not the exact count (that is in its tooltip).
function shortNumber(n) {
  if (n >= 1e6) return `${(n / 1e6).toFixed(1).replace(/\.0$/, "")}M`;
  if (n >= 1000) return `${(n / 1000).toFixed(1).replace(/\.0$/, "")}K`;
  return String(n);
}

function compactNumber(n) {
  return n >= 10000 ? `${(n / 1000).toFixed(n >= 100000 ? 0 : 1)}K` : n.toLocaleString("en-US");
}

// A clean axis: about `ticks` steps of 1, 2 or 5 times a power of ten, covering `value`.
function niceScale(value, ticks = 4) {
  if (!(value > 0)) return { max: 1, step: 1 };
  const raw = value / ticks;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const norm = raw / mag;
  const step = (norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 5 ? 5 : 10) * mag;
  return { max: step * Math.ceil(value / step), step };
}

// rows: [value, label, swatch class or null]; the value leads, the label follows.
function showChartTip(anchor, title, rows) {
  const tip = $("chart-tip");
  const nodes = [el("div", "chart-tip-title", title)];
  for (const [value, label, swatch] of rows) {
    const row = el("div", "chart-tip-row");
    if (swatch) row.append(el("i", `chart-swatch ${swatch}`));
    row.append(el("strong", "", value), el("span", "muted", ` ${label}`));
    nodes.push(row);
  }
  tip.replaceChildren(...nodes);
  tip.hidden = false;
  const box = $("dash-charts").getBoundingClientRect();
  const x = anchor.x - box.left + 14;
  const y = anchor.y - box.top + 14;
  tip.style.left = `${Math.min(x, box.width - tip.offsetWidth - 8)}px`;
  tip.style.top = `${y}px`;
}

function hideChartTip() {
  $("chart-tip").hidden = true;
}

// A bar with its data end (right) rounded and its baseline end square.
function barPath(x, y, w, h, rounded) {
  const r = rounded ? Math.min(4, w, h / 2) : 0;
  return `M${x},${y} H${x + w - r} Q${x + w},${y} ${x + w},${y + r} V${y + h - r} `
    + `Q${x + w},${y + h} ${x + w - r},${y + h} H${x} Z`;
}

function drawStepsChart(byPurpose) {
  const box = $("chart-steps");
  const steps = Object.entries(byPurpose || {})
    .map(([purpose, s]) => ({ name: STEP_NAMES[purpose] || purpose, s,
      in: s.total_prompt_tokens || 0, out: s.total_output_tokens || 0 }))
    .filter((d) => d.in + d.out > 0)
    .sort((a, b) => (b.in + b.out) - (a.in + a.out));
  const width = box.clientWidth;
  const labelW = 112, endW = 48, rowH = 32, barH = 18, axisH = 22;
  const plotW = Math.max(60, width - labelW - endW);
  const height = steps.length * rowH + axisH;
  const scale = niceScale(Math.max(...steps.map((d) => d.in + d.out), 1));
  const x = (v) => labelW + (v / scale.max) * plotW;
  const svg = svgNode("svg", { width, height, class: "chart-svg", role: "group", "aria-label": "Tokens by step" });

  for (let v = 0; v <= scale.max; v += scale.step) {
    svg.append(svgNode("line", { x1: x(v), x2: x(v), y1: 0, y2: height - axisH, class: "chart-grid" }));
    const tick = svgNode("text", { x: x(v), y: height - 6, class: "chart-tick", "text-anchor": "middle" });
    tick.textContent = compactNumber(v);
    svg.append(tick);
  }
  steps.forEach((d, i) => {
    const y = i * rowH + (rowH - barH) / 2;
    const row = svgNode("g", { class: "chart-row", tabindex: 0,
      "aria-label": `${d.name}: ${d.in + d.out} tokens, ${d.in} in and ${d.out} out, over ${d.s.calls} calls` });
    row.append(svgNode("rect", { x: 0, y: i * rowH, width, height: rowH, class: "chart-hit" }));
    const name = svgNode("text", { x: labelW - 10, y: y + barH / 2 + 4, class: "chart-label", "text-anchor": "end" });
    name.textContent = d.name;
    row.append(name);
    const inW = x(d.in) - labelW, outW = x(d.in + d.out) - x(d.in);
    if (inW > 0) row.append(svgNode("path", { d: barPath(labelW, y, Math.max(0, inW - (outW > 0 ? 1 : 0)), barH, outW <= 0), class: "bar-in" }));
    if (outW > 0) row.append(svgNode("path", { d: barPath(x(d.in) + (inW > 0 ? 1 : 0), y, Math.max(1, outW - (inW > 0 ? 1 : 0)), barH, true), class: "bar-out" }));
    const end = svgNode("text", { x: x(d.in + d.out) + 6, y: y + barH / 2 + 4, class: "chart-value" });
    end.textContent = compactNumber(d.in + d.out);
    row.append(end);
    const tipRows = [[d.in.toLocaleString("en-US"), "prompt tokens", "in"], [d.out.toLocaleString("en-US"), "output tokens", "out"],
      [String(d.s.calls), `fresh call${d.s.calls === 1 ? "" : "s"}, ${d.s.avg_prompt_tokens ?? "—"} / ${d.s.avg_output_tokens ?? "—"} avg per call`, null]];
    row.addEventListener("pointermove", (e) => showChartTip({ x: e.clientX, y: e.clientY }, d.name, tipRows));
    row.addEventListener("focus", () => { const b = row.getBoundingClientRect(); showChartTip({ x: b.left + labelW, y: b.top + rowH / 2 }, d.name, tipRows); });
    row.addEventListener("pointerleave", hideChartTip);
    row.addEventListener("blur", hideChartTip);
    svg.append(row);
  });
  box.replaceChildren(svg);
}

function drawSpeedChart(points) {
  const box = $("chart-speed");
  const width = box.clientWidth, height = 220;
  const m = { left: 40, right: 12, top: 18, bottom: 34 };
  const xs = niceScale(Math.max(...points.map((p) => p.output_tokens), 1));
  const ys = niceScale(Math.max(...points.map((p) => p.response_time_s), 1));
  const x = (v) => m.left + (v / xs.max) * (width - m.left - m.right);
  const y = (v) => height - m.bottom - (v / ys.max) * (height - m.top - m.bottom);
  const svg = svgNode("svg", { width, height, class: "chart-svg", role: "img",
    "aria-label": `Output tokens against response time for ${points.length} model calls` });

  for (let v = 0; v <= ys.max; v += ys.step) {
    svg.append(svgNode("line", { x1: m.left, x2: width - m.right, y1: y(v), y2: y(v), class: "chart-grid" }));
    const tick = svgNode("text", { x: m.left - 6, y: y(v) + 4, class: "chart-tick", "text-anchor": "end" });
    tick.textContent = `${v}s`;
    svg.append(tick);
  }
  for (let v = 0; v <= xs.max; v += xs.step) {
    const tick = svgNode("text", { x: x(v), y: height - m.bottom + 16, class: "chart-tick", "text-anchor": "middle" });
    tick.textContent = compactNumber(v);
    svg.append(tick);
  }
  const title = svgNode("text", { x: width - m.right, y: height - 4, class: "chart-tick", "text-anchor": "end" });
  title.textContent = "output tokens";
  svg.append(title);

  const dots = points.map((p) => {
    const dot = svgNode("circle", { cx: x(p.output_tokens), cy: y(p.response_time_s), r: 4, class: "chart-dot" });
    svg.append(dot);
    return { p, dot, cx: x(p.output_tokens), cy: y(p.response_time_s) };
  });
  let active = null;
  svg.addEventListener("pointermove", (e) => {
    const b = svg.getBoundingClientRect();
    const px = e.clientX - b.left, py = e.clientY - b.top;
    let best = null, bestD = 24 * 24; // the nearest dot within 24px
    for (const d of dots) {
      const dist = (d.cx - px) ** 2 + (d.cy - py) ** 2;
      if (dist < bestD) { best = d; bestD = dist; }
    }
    if (active && active !== best) active.dot.setAttribute("r", 4);
    active = best;
    if (!best) { hideChartTip(); return; }
    best.dot.setAttribute("r", 6);
    showChartTip({ x: b.left + best.cx, y: b.top + best.cy }, STEP_NAMES[best.p.purpose] || best.p.purpose || "Model call", [
      [`${best.p.response_time_s}s`, "response time", null],
      [best.p.output_tokens.toLocaleString("en-US"), "output tokens", "out"],
      [best.p.time ? String(best.p.time).slice(0, 16).replace("T", " ") : "—", "UTC", null]]);
  });
  svg.addEventListener("pointerleave", () => { if (active) active.dot.setAttribute("r", 4); active = null; hideChartTip(); });
  box.replaceChildren(svg);
}

function drawTokenCharts() {
  const r = chartState.report;
  const points = (r && r.points) || [];
  $("dash-charts").hidden = points.length === 0;
  if (!points.length || !$("dash-charts").open) return; // drawn when opened: a closed section has no width
  hideChartTip();
  drawStepsChart(r.all.by_purpose);
  drawSpeedChart(points);
}

// The charts start folded so the page list stays in view; opening the section draws them.
$("dash-charts").addEventListener("toggle", () => {
  if ($("dash-charts").open) drawTokenCharts();
  else hideChartTip();
});

window.addEventListener("resize", () => {
  clearTimeout(chartState.timer);
  chartState.timer = setTimeout(() => { if (!$("stage-dashboard").hidden) drawTokenCharts(); }, 150);
});

async function loadDashboard() {
  loadDashboardUsage();
  const params = new URLSearchParams({
    page: String(dashState.page),
    page_size: String(dashState.pageSize),
    status: dashState.status,
  });
  if (dashState.q) params.set("q", dashState.q);
  try {
    const response = await fetch(`/api/dashboard?${params}`);
    if (!response.ok) return;
    const data = await response.json();
    dashState.page = data.page;
    renderDashboard(data);
  } catch {
    /* ignore transient load errors */
  }
}

$("dash-search").addEventListener("input", () => {
  clearTimeout(dashState.timer);
  dashState.timer = setTimeout(() => {
    dashState.q = $("dash-search").value.trim();
    dashState.page = 1;
    loadDashboard();
  }, 180);
});

for (const btn of document.querySelectorAll(".dash-filter")) {
  btn.addEventListener("click", () => {
    dashState.status = btn.dataset.status;
    dashState.page = 1;
    loadDashboard();
  });
}

$("dash-inspect-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const url = $("dash-url").value.trim();
  if (!url) return;
  const btn = $("dash-inspect-btn");
  const statusNode = $("dash-status");
  btn.disabled = true;
  statusNode.className = "";
  statusNode.textContent = "Inspecting...";
  try {
    const response = await fetch("/api/inspect", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || "Inspection failed");
    $("url").value = data.url || url;
    $("dash-url").value = "";
    statusNode.textContent = "";
    renderReport(data);
    loadRecent();
    showStage("inspect");
  } catch (err) {
    statusNode.className = "error";
    statusNode.textContent = "Error: " + err.message;
  } finally {
    btn.disabled = false;
  }
});

loadDashboard();
