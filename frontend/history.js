// Step 6: version history of the plan and the code files. Diff any two versions and
// restore an earlier one. Restoring never overwrites: it saves the old content again as
// the newest version (source "restore"), and the usual gates apply to it (a restored plan
// is a draft that needs approval, G1; restored code is checked before it can run, G2).

const KIND_NAMES = { plan: "Test plan", page_object: "Page object", tests: "Tests" };
const SOURCE_TEXT = {
  model: "written by the model",
  tester: "edited by the tester",
  generator: "built from the inspection",
  repair: "repaired after a rescan",
  restore: "restored",
};

// One history panel per tab: { node, planId, kinds, kind, versions, a, b, isDirty, onRestored }
const historyPanels = {};

function versionHistoryPanel(name) {
  return historyPanels[name];
}

// Opens (or refreshes) the history panel in `node` for one plan.
// kinds: the artifacts it can show; kind: the one to show first.
// isDirty(): unsaved edits would be lost by a restore. onRestored(kind): reload the tab.
async function openHistory(name, node, { planId, kinds, kind, isDirty, onRestored }) {
  const panel = historyPanels[name] || { node };
  Object.assign(panel, { node, planId, kinds, isDirty, onRestored });
  if (panel.kind !== kind || panel.planId !== planId) Object.assign(panel, { kind, a: null, b: null });
  historyPanels[name] = panel;
  node.hidden = false;
  await loadVersionHistory(panel);
}

function closeHistory(name) {
  const panel = historyPanels[name];
  if (panel) panel.node.hidden = true;
}

// Called by the tabs whenever they (re)load a plan, so an open panel stays current.
// Another plan (a different page) closes the panel.
function refreshHistory(name, planId) {
  const panel = historyPanels[name];
  if (!panel || panel.node.hidden || panel.restoring) return;
  if (panel.planId !== planId) {
    panel.node.hidden = true;
    return;
  }
  loadVersionHistory(panel, true);
}

async function loadVersionHistory(panel, keepPair = false) {
  panel.node.replaceChildren(el("p", "muted", "Loading the history..."));
  try {
    const plan = await api(`/api/plans/${panel.planId}`);
    panel.plan = plan;
    panel.versions = await api(`/api/plans/${panel.planId}/versions?kind=${panel.kind}`);
  } catch (err) {
    panel.node.replaceChildren(el("p", "error", "Error: " + err.message));
    return;
  }
  const numbers = panel.versions.map((v) => v.version);
  const newest = numbers[numbers.length - 1];
  if (!keepPair || !numbers.includes(panel.a) || !numbers.includes(panel.b) || panel.b !== newest) {
    panel.b = newest ?? null;
    panel.a = numbers.length > 1 ? numbers[numbers.length - 2] : newest ?? null;
  }
  renderVersionHistory(panel);
  await showVersionDiff(panel);
}

function versionMarks(panel, v) {
  const marks = [];
  const newest = panel.versions[panel.versions.length - 1]?.version;
  if (v.version === newest) marks.push(["current", "newest"]);
  if (panel.kind === "plan" && panel.plan?.approved_version === v.version) marks.push(["ok", "approved (G1)"]);
  if (v.runs?.length) marks.push(["", `used in run${v.runs.length > 1 ? "s" : ""} #${v.runs.join(", #")}`]);
  return marks;
}

function renderVersionHistory(panel) {
  const head = el("div", "history-head");
  head.append(el("h2", "", "History"));
  if (panel.kinds.length > 1) {
    const switcher = el("span", "history-kinds");
    for (const k of panel.kinds) {
      const b = el("button", "file-tab" + (k === panel.kind ? " active" : ""), KIND_NAMES[k]);
      b.type = "button";
      b.addEventListener("click", () => {
        if (k === panel.kind) return;
        Object.assign(panel, { kind: k, a: null, b: null });
        loadVersionHistory(panel);
      });
      switcher.append(b);
    }
    head.append(switcher);
  } else {
    head.append(el("span", "muted", KIND_NAMES[panel.kind]));
  }
  const close = el("button", "secondary small", "Close");
  close.type = "button";
  close.addEventListener("click", () => { panel.node.hidden = true; });
  head.append(close);

  const help = el("p", "helper",
    "Every save, generation, repair and restore is a new version; nothing is overwritten. " +
    "Click a version to compare it with the one before it, or pick any two below. " +
    "Restore saves the old content again as the newest version.");

  const table = el("table", "compact history-table");
  const hr = el("tr");
  for (const h of ["Version", "Source", "Note", panel.kind === "plan" ? "" : "From plan", "Saved (UTC)", ""]) hr.append(el("th", "", h));
  table.append(hr);
  const newest = panel.versions[panel.versions.length - 1]?.version;
  for (const v of [...panel.versions].reverse()) {
    const tr = el("tr", v.version === panel.b ? "selected" : "");
    const num = el("td", "");
    num.append(el("b", "", `v${v.version}`));
    for (const [cls, text] of versionMarks(panel, v)) num.append(" ", el("span", "chip " + cls, text));
    tr.append(num);
    const src = el("td", "");
    src.append(el("span", "source-chip " + v.source, v.source));
    src.title = SOURCE_TEXT[v.source] || "";
    tr.append(src, el("td", "", v.note || ""),
      el("td", "", panel.kind === "plan" ? "" : v.plan_version ? `v${v.plan_version}` : ""),
      el("td", "muted", when(v.created_at)));
    const tools = el("td", "history-tools");
    if (v.version !== newest) {
      const restore = el("button", "secondary small", "Restore");
      restore.type = "button";
      restore.title = `Save v${v.version} again as the newest version`;
      restore.addEventListener("click", (e) => { e.stopPropagation(); restoreVersion(panel, v.version); });
      tools.append(restore);
    }
    tr.append(tools);
    tr.addEventListener("click", () => {
      const index = panel.versions.findIndex((x) => x.version === v.version);
      panel.b = v.version;
      panel.a = index > 0 ? panel.versions[index - 1].version : v.version;
      renderVersionHistory(panel);
      showVersionDiff(panel);
    });
    table.append(tr);
  }
  const tableWrap = el("div", "table-wrap history-list");
  tableWrap.append(table);

  const picker = el("div", "diff-picker");
  const select = (value, onChange) => {
    const s = el("select", "");
    for (const v of panel.versions) {
      const o = el("option", "", `v${v.version} (${v.source})`);
      o.value = String(v.version);
      o.selected = v.version === value;
      s.append(o);
    }
    s.addEventListener("change", () => { onChange(Number(s.value)); renderVersionHistory(panel); showVersionDiff(panel); });
    return s;
  };
  picker.append(el("span", "", "Compare"), select(panel.a, (n) => { panel.a = n; }),
    el("span", "", "→"), select(panel.b, (n) => { panel.b = n; }));
  const swap = el("button", "secondary small", "Swap");
  swap.type = "button";
  swap.addEventListener("click", () => { [panel.a, panel.b] = [panel.b, panel.a]; renderVersionHistory(panel); showVersionDiff(panel); });
  const view = el("button", "secondary small", "Show the full text");
  view.type = "button";
  view.addEventListener("click", () => showFullVersion(panel, panel.b));
  picker.append(swap, view);

  panel.diffNode = el("div", "diff-area");
  panel.status = el("p", "", "");
  panel.status.setAttribute("role", "status");
  panel.node.replaceChildren(head, help, tableWrap, picker, panel.status, panel.diffNode);
  if (!panel.versions.length) panel.node.replaceChildren(head, el("p", "muted", "No versions yet."));
}

async function showVersionDiff(panel) {
  if (!panel.diffNode || panel.a == null || panel.b == null) return;
  if (panel.a === panel.b) {
    panel.diffNode.replaceChildren(el("p", "muted",
      `v${panel.b} is the first version, so there is nothing before it to compare. Pick two versions above, or show the full text.`));
    return;
  }
  panel.diffNode.replaceChildren(el("p", "muted", "Comparing..."));
  let result;
  try {
    result = await api(`/api/plans/${panel.planId}/diff?kind=${panel.kind}&a=${panel.a}&b=${panel.b}`);
  } catch (err) {
    panel.diffNode.replaceChildren(el("p", "error", "Error: " + err.message));
    return;
  }
  const parts = [];
  if (panel.kind === "plan") {
    const changes = result.changes || [];
    const box = el("div", "intent-changes");
    box.append(el("p", "helper", changes.length
      ? `What changes for the tests, from v${panel.a} to v${panel.b}:`
      : `Nothing the tests do or check changes from v${panel.a} to v${panel.b} (titles, notes or confirmations only, if anything).`));
    if (changes.length) {
      const ul = el("ul", "intent-list");
      for (const c of changes) {
        const text = c.message.startsWith(c.case) ? c.message : `${c.case}: ${c.message}`;
        ul.append(el("li", c.weakens ? "weakens" : "", text + (c.weakens ? " — removes or loosens a check" : "")));
      }
      box.append(ul);
    }
    parts.push(box);
  }
  parts.push(versionDiffTable(result.diff, panel.a, panel.b));
  panel.diffNode.replaceChildren(...parts);
}

// A unified diff as a table: old line number, new line number, the line.
function versionDiffTable(text, a, b) {
  if (!text.trim()) return el("p", "muted", `v${a} and v${b} have the same text.`);
  const table = el("table", "diff-table");
  let oldNo = 0;
  let newNo = 0;
  let added = 0;
  let removed = 0;
  for (const line of text.split("\n")) {
    if (line.startsWith("---") || line.startsWith("+++")) continue;
    const hunk = /^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/.exec(line);
    if (hunk) {
      oldNo = Number(hunk[1]);
      newNo = Number(hunk[2]);
      const tr = el("tr", "hunk");
      const td = el("td", "", line);
      td.colSpan = 3;
      tr.append(td);
      table.append(tr);
      continue;
    }
    const sign = line[0];
    const body = line.slice(1);
    let cls = "";
    let left = "";
    let right = "";
    if (sign === "+") { cls = "add"; right = newNo++; added++; }
    else if (sign === "-") { cls = "del"; left = oldNo++; removed++; }
    else { left = oldNo++; right = newNo++; }
    const tr = el("tr", cls);
    tr.append(el("td", "ln", String(left)), el("td", "ln", String(right)),
      el("td", "code", (sign === "+" ? "+ " : sign === "-" ? "- " : "  ") + body));
    table.append(tr);
  }
  const wrap = el("div", "diff-wrap");
  wrap.append(el("p", "muted", `v${a} → v${b}: ${added} line${added === 1 ? "" : "s"} added, ${removed} removed.`), table);
  return wrap;
}

async function showFullVersion(panel, version) {
  try {
    const found = await api(`/api/plans/${panel.planId}/versions/${panel.kind}/${version}`);
    const pre = el("pre", "version-text", found.content);
    panel.diffNode.replaceChildren(el("p", "muted", `Full text of ${KIND_NAMES[panel.kind]} v${version} (${found.source}).`), pre);
  } catch (err) {
    panel.diffNode.replaceChildren(el("p", "error", "Error: " + err.message));
  }
}

async function restoreVersion(panel, version) {
  const what = KIND_NAMES[panel.kind].toLowerCase();
  if (panel.isDirty?.() && !confirm(`You have unsaved edits. Restore ${what} v${version} anyway? Your edits will be lost.`)) return;
  const after = panel.kind === "plan"
    ? "The restored plan is a draft: it needs your approval (G1) before code can be generated from it."
    : "The restored code is checked again; it can run only if it passes the checks and matches the approved plan.";
  if (!confirm(`Restore ${what} v${version}? It is saved again as a new, newest version; no version is deleted. ${after}`)) return;
  panel.status.className = "";
  panel.status.textContent = `Restoring v${version}...`;
  let restored;
  panel.restoring = true; // the tab reloads below; this panel reloads itself once, after it
  try {
    restored = await api(`/api/plans/${panel.planId}/versions/${panel.kind}/${version}/restore`, { method: "POST" });
    await panel.onRestored?.(panel.kind, restored);
  } catch (err) {
    panel.status.className = "error";
    panel.status.textContent = "Error: " + err.message;
    return;
  } finally {
    panel.restoring = false;
  }
  await loadVersionHistory(panel);
  panel.status.className = "ok-note";
  panel.status.textContent = `Restored: v${version} is saved again as v${restored.version}. ` +
    (panel.kind === "plan"
      ? "Review it and approve it (G1) to generate code from it."
      : restored.code?.ready ? "All checks passed." : `${restored.code?.summary?.errors ?? "Some"} error(s): see the checks.`);
}
