// Maintain tab (Phase 2, Step 5): rescan the page, see what changed with the evidence,
// answer ambiguous matches, approve the locator repairs (gate G3), then rerun the
// affected tests in the Run tab (gate G2).
// Uses $, el, state, showStage, shotUrl (app.js), api, planUI (plan.js), codeUI (code.js),
// runUI (run.js). Everything from the page is shown with textContent.

const maintainUI = {
  planId: null,
  plan: null,
  rescans: [],
  rescan: null, // the rescan being shown, with its comparison
  choices: {}, // {old element id: candidate element id, or null for "none of these"}
  selected: null, // element id highlighted on the screenshots
  applied: null, // the answer of the last "Approve repairs", for this rescan
  busy: false,
};

const STATUS_TEXT = {
  unchanged: "Unchanged", changed: "Locator changed", ambiguous: "Ambiguous: your answer is needed",
  missing: "Missing", new: "New",
};

// ---------- stage button ----------

function updateMaintainStage(plan, code) {
  const btn = document.querySelector('.stage[data-stage="maintain"]');
  const open = Boolean(plan && code && code.page_object_version);
  btn.disabled = !open;
  btn.title = open ? "Rescan the page and repair broken locators" : "Generate the code first";
}

// ---------- loading ----------

async function openMaintain() {
  const planId = planUI.plan?.id;
  if (!planId) return;
  if (maintainUI.planId !== planId) {
    Object.assign(maintainUI, { planId, rescan: null, choices: {}, selected: null, applied: null });
  }
  await loadMaintain();
}

async function loadMaintain(showId) {
  const [plan, rescans] = await Promise.all([
    api(`/api/plans/${maintainUI.planId}`),
    api(`/api/plans/${maintainUI.planId}/rescans`),
  ]);
  maintainUI.plan = plan;
  maintainUI.rescans = rescans;
  const id = showId ?? maintainUI.rescan?.id ?? rescans[0]?.id;
  if (id && id !== maintainUI.rescan?.id) {
    maintainUI.rescan = await api(`/api/rescans/${id}`);
    maintainUI.choices = { ...(maintainUI.rescan.choices || {}) };
    maintainUI.selected = firstToShow(maintainUI.rescan);
    if (maintainUI.applied?.rescan.id !== id) maintainUI.applied = null;
  } else if (id) {
    maintainUI.rescan = await api(`/api/rescans/${id}`);
  }
  renderMaintain();
}

function firstToShow(rescan) {
  const items = rescan?.comparison.items || [];
  const order = ["ambiguous", "changed", "missing", "unchanged"];
  for (const status of order) {
    const found = items.find((i) => i.used_by.length && i.status === status);
    if (found) return found.element_id;
  }
  return items[0]?.element_id ?? null;
}

// ---------- actions ----------

async function startRescan() {
  maintainUI.busy = true;
  renderMaintain();
  const status = $("rescan-status");
  status.className = "";
  const started = Date.now();
  const tick = () => { status.textContent = `Inspecting the page again... ${Math.round((Date.now() - started) / 1000)}s`; };
  tick();
  const timer = setInterval(tick, 1000);
  try {
    const rescan = await api(`/api/plans/${maintainUI.planId}/rescan`, { method: "POST" });
    maintainUI.applied = null;
    maintainUI.rescan = null;
    status.textContent = `Rescan #${rescan.id} done in ${Math.round((Date.now() - started) / 1000)}s. Nothing has changed yet: review it and approve the repairs.`;
    await loadMaintain(rescan.id);
  } catch (err) {
    status.className = "error";
    status.textContent = "Error: " + err.message;
  } finally {
    clearInterval(timer);
    maintainUI.busy = false;
    renderMaintain();
  }
}

async function applyRepairs() {
  const rescan = maintainUI.rescan;
  maintainUI.busy = true;
  renderMaintain();
  const status = $("repair-status");
  status.className = "";
  status.textContent = "Applying the repairs (G3)...";
  try {
    const result = await api(`/api/rescans/${rescan.id}/apply`, {
      method: "POST",
      body: JSON.stringify({ choices: maintainUI.choices }),
    });
    maintainUI.applied = result;
    $("rescan-status").textContent = "";
    const n = result.changes.length;
    status.textContent = n
      ? `Approved. Page object v${result.rescan.page_object_version} repairs ${n} locator${n === 1 ? "" : "s"}; `
        + "the plan and the tests file are unchanged."
      : "Approved. No locator needed a change; the code is now checked against this rescan.";
    // The plan and code now work with the rescan: reload the page data the other tabs use.
    const response = await fetch(`/api/inspections/${encodeURIComponent(state.data.inspection_id)}?current=true`);
    if (response.ok) state.data = await response.json();
    planUI.inspectionId = null;
    codeUI.planId = null;
    runUI.checked = new Set(result.affected_tests);
    updateRunStage(maintainUI.plan, result.code);
    await loadMaintain(rescan.id);
  } catch (err) {
    status.className = "error";
    status.textContent = "Error: " + err.message;
  } finally {
    maintainUI.busy = false;
    renderMaintain();
  }
}

function goRerun() {
  if (maintainUI.applied) runUI.checked = new Set(maintainUI.applied.affected_tests);
  runUI.run = null;
  showStage("run");
}

// ---------- rendering ----------

function renderMaintain() {
  const plan = maintainUI.plan;
  const rescan = maintainUI.rescan;
  const url = state.data?.url || "";
  const scanned = (state.data?.scanned_at || "").replace("T", " ").slice(0, 16);
  $("maintain-what").textContent = url
    ? `Inspects ${url} again and compares it with the inspection the code uses now (scanned ${scanned}). Plain code, no model.`
    : "";
  $("rescan-btn").disabled = maintainUI.busy || !plan?.code?.page_object_version;
  $("rescan-btn").textContent = maintainUI.busy && !rescan ? "Rescanning..." : "Rescan page";
  renderRescanHistory();
  $("maintain-empty").hidden = Boolean(rescan);
  $("maintain-body").hidden = !rescan;
  $("repair-card").hidden = !rescan;
  if (!rescan) return;
  renderMaintainSummary(rescan);
  renderRepairCard(rescan);
  renderUsedItems(rescan);
  renderOtherItems(rescan);
  renderCompareShots(rescan);
}

function renderRescanHistory() {
  const list = maintainUI.rescans;
  $("rescan-history-empty").hidden = list.length > 0;
  $("rescan-history").replaceChildren(...list.map((r) => {
    const li = el("li");
    const btn = el("button", "run-item" + (maintainUI.rescan?.id === r.id ? " current" : ""));
    btn.type = "button";
    btn.append(
      el("span", "badge rescan-" + r.status, r.status),
      el("span", "", `Rescan #${r.id}`),
      el("span", "muted", (r.created_at || "").replace("T", " ").slice(5, 16)
        + (r.page_object_version ? ` · page object v${r.page_object_version}` : ""))
    );
    btn.addEventListener("click", () => loadMaintain(r.id));
    li.append(btn);
    return li;
  }));
}

function renderMaintainSummary(rescan) {
  const counts = rescan.comparison.counts;
  const head = el("div", "run-head");
  head.append(el("h2", "", `Rescan #${rescan.id}`), el("span", "badge rescan-" + rescan.status, rescan.status));
  const chips = el("div", "status-chips");
  for (const key of ["unchanged", "changed", "ambiguous", "missing", "new"]) {
    chips.append(el("span", `status-chip ${key}`, `${counts[key] ?? 0} ${STATUS_TEXT[key].split(":")[0].toLowerCase()}`));
  }
  const when = (s) => (s || "").replace("T", " ").slice(0, 16);
  const base = rescan.base;
  const now = rescan.new;
  $("maintain-summary").replaceChildren(
    head,
    el("p", "muted", `Compared the inspection the code uses (${base ? when(base.scanned_at) + ", " + base.element_count + " elements" : "missing"}) `
      + `with the page now (${now ? when(now.scanned_at) + ", " + now.element_count + " elements" : "missing"}). `
      + "Elements are matched by id, name, test id, label, text, placeholder, type, link, form and position."),
    chips
  );
}

function usedItems(rescan) {
  return rescan.comparison.items.filter((i) => i.used_by.length);
}

function renderRepairCard(rescan) {
  const open = rescan.status === "open";
  const used = usedItems(rescan);
  const repairs = used.filter((i) => i.status === "changed"
    || (i.status === "ambiguous" && chosenCandidate(i) && chosenCandidate(i).locator !== i.old_locator));
  const unanswered = used.filter((i) => i.status === "ambiguous" && !(i.element_id in maintainUI.choices));
  const lost = used.filter((i) => i.status === "missing"
    || (i.status === "ambiguous" && i.element_id in maintainUI.choices && maintainUI.choices[i.element_id] === null));

  const lines = [];
  if (open) {
    lines.push(el("li", "", `${repairs.length} locator repair${repairs.length === 1 ? "" : "s"} in a new page object version`));
    if (unanswered.length) lines.push(el("li", "warn", `${unanswered.length} ambiguous element${unanswered.length === 1 ? "" : "s"} to answer first`));
    for (const i of lost) lines.push(el("li", "warn", `#${i.element_id} ${i.element.name}: not found, so ${i.used_by.join(", ")} will likely fail`));
    lines.push(el("li", "muted", "The plan and the tests file don't change, so what the tests do and check stays the same."));
  } else if (rescan.status === "applied") {
    const done = rescan.repairs?.changes || [];
    lines.push(el("li", "", `Applied ${when(rescan.applied_at)}: ${done.length} locator repair${done.length === 1 ? "" : "s"}`
      + (rescan.page_object_version ? ` (page object v${rescan.page_object_version})` : "")));
    for (const u of rescan.repairs?.unresolved || []) {
      lines.push(el("li", "warn", `#${u.element_id} ${u.name}: not found, so ${u.used_by.join(", ")} will likely fail`));
    }
  } else {
    lines.push(el("li", "muted", "A newer rescan replaced this one. Rescan again to repair from the page as it is now."));
  }
  $("repair-plan").replaceChildren(...lines);

  const btn = $("repair-btn");
  btn.hidden = !open;
  btn.disabled = !open || maintainUI.busy || unanswered.length > 0;
  btn.textContent = repairs.length ? `Approve ${repairs.length} repair${repairs.length === 1 ? "" : "s"} (G3)` : "Approve (G3)";
  $("repair-hint").textContent = !open ? ""
    : unanswered.length ? "Answer the ambiguous elements below to approve."
    : "Approving saves the repaired page object as a new version. Running the tests is still your approval in the Run tab (G2).";
  const affected = maintainUI.applied?.rescan.id === rescan.id ? maintainUI.applied.affected_tests : null;
  $("rerun-btn").hidden = !affected;
  if (affected) {
    $("rerun-btn").textContent = affected.length
      ? `Rerun the ${affected.length} affected test${affected.length === 1 ? "" : "s"} (Run tab)`
      : "Go to the Run tab";
  }
}

function when(s) {
  return (s || "").replace("T", " ").slice(0, 16);
}

function chosenCandidate(item) {
  const id = maintainUI.choices[item.element_id];
  return id == null ? null : item.candidates.find((c) => c.element_id === id) || null;
}

function renderUsedItems(rescan) {
  const used = usedItems(rescan);
  const warnings = rescan.comparison.warnings || [];
  const appliedWarnings = rescan.repairs?.warnings || [];
  const box = $("maintain-used");
  const heading = el("h2", "section-title", `Elements the tests use (${used.length})`);
  box.replaceChildren(heading, ...used.map((item) => usedItemCard(rescan, item,
    [...warnings, ...appliedWarnings].filter((w, i, all) => w.element_id === item.element_id
      && all.findIndex((x) => x.message === w.message) === i))));
}

function usedItemCard(rescan, item, warnings) {
  const card = el("section", `card maintain-item ${item.status}` + (maintainUI.selected === item.element_id ? " selected" : ""));
  card.addEventListener("click", (event) => {
    if (event.target.closest("input, label, button")) return;
    maintainUI.selected = item.element_id;
    renderMaintain();
  });
  const head = el("div", "result-head");
  let label = STATUS_TEXT[item.status];
  if (item.status === "ambiguous" && rescan.status !== "open") {
    const chosen = chosenCandidate(item);
    label = item.element_id in maintainUI.choices
      ? `Ambiguous: you chose ${chosen ? chosen.element.name : "none of these"}` : "Ambiguous: not answered";
  }
  head.append(
    el("span", `status-chip ${item.status}`, label),
    el("b", "", `#${item.element_id} <${item.element.tag}> ${item.element.name}`),
    el("span", "muted", `used by ${item.used_by.join(", ")}` + (item.property ? ` · ${item.property}` : ""))
  );
  card.append(head);

  const locators = el("div", "locator-change");
  locators.append(el("span", "muted", "Locator now: "), el("code", "", item.old_locator || "(none)"));
  card.append(locators);

  if (item.status === "unchanged") {
    card.append(el("p", "muted small", "The old locator still finds this element, and it is the best match."));
    card.append(evidenceList(item.candidates[0]));
  } else if (item.status === "changed") {
    const best = item.candidates[0];
    const fix = el("div", "locator-change");
    fix.append(el("span", "muted", "Proposed: "), el("code", "new", best.locator),
      el("span", "score", `match ${Math.round(best.score * 100)}%`));
    card.append(fix);
    if (item.located_id != null) {
      card.append(el("p", "warn small", `The old locator now finds another element (#${item.located_id} in the rescan), which matches less well.`));
    }
    card.append(evidenceList(best));
  } else if (item.status === "ambiguous") {
    card.append(ambiguousQuestion(rescan, item));
  } else if (item.status === "missing") {
    card.append(el("p", "warn small",
      `No element of the same kind matches well enough. ${item.used_by.join(", ")} will likely fail: `
      + "if the page changed on purpose, revise the case (Run tab feedback or Plan tab)."));
  }
  if (item.note) card.append(el("p", "warn small", item.note));
  for (const w of warnings) card.append(el("p", "warn small", w.message));
  return card;
}

function evidenceList(candidate) {
  const ul = el("ul", "evidence");
  for (const line of candidate?.evidence || []) {
    const good = line.startsWith("same") || line.startsWith("the old locator");
    ul.append(el("li", good ? "same" : "diff", line));
  }
  return ul;
}

function ambiguousQuestion(rescan, item) {
  const open = rescan.status === "open";
  const wrap = el("div", "ambiguous");
  wrap.append(el("p", "question",
    `Which element is “${item.element.name}” now? The evidence doesn't decide it: `
    + (item.candidates.length > 1 ? "the candidates score too close, or none scores high enough." : "the best candidate scores too low.")));
  const name = `choice-${rescan.id}-${item.element_id}`;
  const options = [...item.candidates.map((c, n) => ({ value: c.element_id, candidate: c, n })), { value: null }];
  for (const opt of options) {
    const label = el("label", "candidate");
    const input = document.createElement("input");
    input.type = "radio";
    input.name = name;
    input.disabled = !open || maintainUI.busy;
    input.checked = item.element_id in maintainUI.choices && maintainUI.choices[item.element_id] === opt.value;
    input.addEventListener("change", () => {
      maintainUI.choices[item.element_id] = opt.value;
      maintainUI.selected = item.element_id;
      renderMaintain();
    });
    label.append(input);
    const body = el("div", "candidate-body");
    if (opt.candidate) {
      const c = opt.candidate;
      const title = el("div", "");
      title.append(
        el("span", "cand-num", String(opt.n + 1)),
        el("b", "", ` <${c.element.tag}> ${c.element.name}`),
        el("span", "score", `match ${Math.round(c.score * 100)}%`)
      );
      body.append(title, el("code", "", c.locator || "(no unique locator)"), evidenceList(c));
    } else {
      body.append(el("b", "", "None of these: the element is gone"),
        el("p", "muted small", `${item.used_by.join(", ")} keeps the old locator and will likely fail.`));
    }
    label.append(body);
    wrap.append(label);
  }
  return wrap;
}

function renderOtherItems(rescan) {
  const other = rescan.comparison.items.filter((i) => !i.used_by.length);
  const fresh = rescan.comparison.new;
  const section = $("maintain-other");
  const parts = [el("h2", "", "Other changes on the page")];
  parts.push(el("p", "muted small", "The tests don't use these, so nothing is repaired. Listed so you can see everything that changed."));
  const table = el("table", "compact");
  const changed = other.filter((i) => i.status !== "unchanged");
  for (const i of changed) {
    const tr = el("tr");
    const best = i.candidates[0];
    tr.append(el("td", "", `#${i.element_id} <${i.element.tag}> ${i.element.name}`),
      el("td", "", STATUS_TEXT[i.status].split(":")[0]),
      el("td", "muted", best ? `best match: ${best.element.name} (${Math.round(best.score * 100)}%)` : ""));
    table.append(tr);
  }
  for (const n of fresh) {
    const tr = el("tr");
    tr.append(el("td", "", `<${n.tag}> ${n.name}`), el("td", "", "New"),
      el("td", "muted", n.candidate_for?.length ? `also a candidate for #${n.candidate_for.join(", #")}` : ""));
    table.append(tr);
  }
  const unchanged = other.length - changed.length;
  if (changed.length || fresh.length) parts.push(table);
  parts.push(el("p", "muted small", `${unchanged} other element${unchanged === 1 ? "" : "s"} unchanged.`));
  section.replaceChildren(...parts);
}

// ---------- before / after screenshots ----------

function renderCompareShots(rescan) {
  const item = rescan.comparison.items.find((i) => i.element_id === maintainUI.selected);
  $("compare-caption").textContent = item
    ? `#${item.element_id} ${item.element.name}: before (left) and its match or candidates now (right)`
    : "Click an element below to find it on both pages";
  $("old-shot-caption").textContent = `Before · ${when(rescan.base?.scanned_at)}`;
  $("new-shot-caption").textContent = `Now · ${when(rescan.new?.scanned_at)}`;
  const boxesOld = item?.element.box ? [{ box: item.element.box, label: String(item.element_id), cls: "selected" }] : [];
  let boxesNew = [];
  if (item) {
    const chosen = maintainUI.choices[item.element_id];
    const shown = item.status === "unchanged" || item.status === "changed" ? item.candidates.slice(0, 1) : item.candidates;
    boxesNew = shown.filter((c) => c.element.box).map((c, n) => ({
      box: c.element.box,
      label: item.status === "ambiguous" ? String(n + 1) : "✓",
      cls: item.status !== "ambiguous" || chosen === c.element_id ? "selected" : "",
    }));
  }
  showShot($("old-shot"), $("old-shot-boxes"), rescan.base, boxesOld);
  showShot($("new-shot"), $("new-shot-boxes"), rescan.new, boxesNew);
}

function showShot(img, layer, inspection, boxes) {
  layer.replaceChildren();
  if (!inspection?.has_screenshot) {
    img.removeAttribute("src");
    img.alt = "No screenshot for this scan";
    return;
  }
  const draw = () => {
    const width = img.naturalWidth;
    const height = img.naturalHeight;
    if (!width) return;
    layer.replaceChildren(...boxes.filter((b) => b.box.y < height).map((b) => {
      const node = el("div", "shot-box " + b.cls);
      node.style.left = `${(b.box.x / width) * 100}%`;
      node.style.top = `${(b.box.y / height) * 100}%`;
      node.style.width = `${(b.box.w / width) * 100}%`;
      node.style.height = `${(Math.min(b.box.h, height - b.box.y) / height) * 100}%`;
      node.append(el("span", "shot-num", b.label));
      return node;
    }));
  };
  const src = shotUrl({ inspection_id: inspection.inspection_id });
  if (img.getAttribute("src") === src && img.complete) draw();
  else {
    img.onload = draw;
    img.src = src;
  }
}

$("rescan-btn").addEventListener("click", startRescan);
$("repair-btn").addEventListener("click", applyRepairs);
$("rerun-btn").addEventListener("click", goRerun);
