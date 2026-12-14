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

async function loadDashboard() {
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
