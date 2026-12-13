// Code tab (Phase 2, Step 3): generate the page object and tests from the approved plan,
// review them in an editor, see the checks, edit and save new versions.
// Uses $, el, describe, state, scrollWithin (app.js) and api, planUI, loadPlan (plan.js).

const CODE_FILES = {
  page_object: { label: "Page object", name: () => (codeUI.module || "page_object") + ".py" },
  tests: { label: "Tests", name: () => "test_" + (codeUI.module || "page").replace(/_page$/, "") + ".py" },
};
const CODEMIRROR = "https://cdnjs.cloudflare.com/ajax/libs/codemirror/5.65.18/";

const codeUI = {
  planId: null,
  plan: null, // plan row: status, approved_version
  code: null, // checks of the newest code (GET /api/plans/{id} → code)
  files: { page_object: null, tests: null }, // newest saved versions
  text: { page_object: "", tests: "" }, // what is in the editor
  active: "tests",
  module: null,
  busy: false,
  calls: null, // usage of the last generation
};
const codeBoxes = new Map();
let codeHoverId = null;
let editor = null; // { kind, show(file), value(file), setAll(), jump(file, line), mark(problems) }

// ---------- editor: CodeMirror from a CDN, or a plain textarea with line numbers ----------

function loadScript(src) {
  return new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = src;
    script.onload = resolve;
    script.onerror = () => reject(new Error("Could not load " + src));
    document.head.append(script);
  });
}

async function loadCodeMirror() {
  const css = document.createElement("link");
  css.rel = "stylesheet";
  css.href = CODEMIRROR + "codemirror.min.css";
  document.head.append(css);
  const timeout = new Promise((_, reject) => setTimeout(() => reject(new Error("timeout")), 5000));
  await Promise.race([loadScript(CODEMIRROR + "codemirror.min.js"), timeout]);
  await Promise.race([loadScript(CODEMIRROR + "mode/python/python.min.js"), timeout]);
}

function codeMirrorEditor(host) {
  const docs = {};
  for (const file of Object.keys(CODE_FILES)) {
    docs[file] = CodeMirror.Doc(codeUI.text[file], "python");
  }
  const cm = CodeMirror(host, {
    value: docs.tests,
    lineNumbers: true,
    indentUnit: 4,
    tabSize: 4,
    indentWithTabs: false,
    extraKeys: { Tab: (c) => c.replaceSelection("    ") },
  });
  for (const [file, doc] of Object.entries(docs)) {
    doc.on("change", () => { codeUI.text[file] = doc.getValue(); renderCodeDirty(); });
  }
  let marked = [];
  return {
    kind: "CodeMirror",
    show(file) { cm.swapDoc(docs[file]); cm.refresh(); },
    setAll() {
      for (const [file, doc] of Object.entries(docs)) {
        if (doc.getValue() !== codeUI.text[file]) doc.setValue(codeUI.text[file]);
      }
    },
    jump(file, line) {
      this.show(file);
      const at = { line: Math.max(0, line - 1), ch: 0 };
      cm.setCursor(at);
      cm.scrollIntoView(at, 120);
      cm.focus();
    },
    mark(problems) {
      for (const [doc, line, cls] of marked) doc.removeLineClass(line, "background", cls);
      marked = [];
      for (const p of problems) {
        if (!p.line || !docs[p.file]) continue;
        const cls = p.level === "error" ? "line-error" : "line-warning";
        docs[p.file].addLineClass(p.line - 1, "background", cls);
        marked.push([docs[p.file], p.line - 1, cls]);
      }
    },
  };
}

function plainEditor(host) {
  const wrap = el("div", "plain-editor");
  const gutter = el("pre", "gutter");
  const area = document.createElement("textarea");
  area.spellcheck = false;
  area.wrap = "off";
  area.setAttribute("aria-label", "Code editor");
  wrap.append(gutter, area);
  host.append(wrap);
  let current = "tests";
  let problemLines = new Map();
  const numbers = () => {
    const count = area.value.split("\n").length;
    gutter.replaceChildren(...Array.from({ length: count }, (_, i) => {
      const level = problemLines.get(i + 1);
      return el("span", level ? "line-" + level : "", String(i + 1) + "\n");
    }));
    gutter.scrollTop = area.scrollTop;
  };
  area.addEventListener("input", () => { codeUI.text[current] = area.value; numbers(); renderCodeDirty(); });
  area.addEventListener("scroll", () => { gutter.scrollTop = area.scrollTop; });
  area.addEventListener("keydown", (event) => {
    if (event.key !== "Tab") return;
    event.preventDefault();
    area.setRangeText("    ", area.selectionStart, area.selectionEnd, "end");
    area.dispatchEvent(new Event("input"));
  });
  return {
    kind: "plain",
    show(file) { current = file; area.value = codeUI.text[file]; this.mark(codeUI.code?.problems || []); },
    setAll() { area.value = codeUI.text[current]; numbers(); },
    jump(file, line) {
      this.show(file);
      const lines = area.value.split("\n");
      const start = lines.slice(0, line - 1).reduce((n, l) => n + l.length + 1, 0);
      area.focus();
      area.setSelectionRange(start, start + (lines[line - 1] || "").length);
      area.scrollTop = Math.max(0, (line - 4) * parseFloat(getComputedStyle(area).lineHeight));
    },
    mark(problems) {
      problemLines = new Map();
      for (const p of problems) {
        if (p.file === current && p.line && problemLines.get(p.line) !== "error") problemLines.set(p.line, p.level);
      }
      numbers();
    },
  };
}

async function ensureEditor() {
  if (editor) return;
  const host = $("code-editor");
  try {
    await loadCodeMirror();
    editor = codeMirrorEditor(host);
  } catch {
    editor = plainEditor(host);
  }
  $("editor-kind").textContent = editor.kind === "CodeMirror"
    ? "Editor: CodeMirror (syntax highlighting)"
    : "Editor: plain (CodeMirror couldn't load)";
  editor.show(codeUI.active);
}

// ---------- stage button ----------

function updateCodeStage(plan, code) {
  const btn = document.querySelector('.stage[data-stage="code"]');
  const open = plan && ((plan.status === "approved" && plan.approved_version) || code);
  btn.disabled = !open;
  btn.title = open ? "Generate and review the test code" : "Approve a test plan first";
  updateRunStage(plan, code); // in run.js
}

// ---------- loading ----------

function isDirty(file) {
  const saved = codeUI.files[file];
  return codeUI.text[file] !== (saved ? saved.content : "");
}

function anyDirty() {
  return Object.keys(CODE_FILES).some(isDirty);
}

async function openCode() {
  const planId = planUI.plan?.id;
  if (!planId) return;
  if (codeUI.planId !== planId) {
    Object.assign(codeUI, { planId, calls: null, active: "tests" });
    renderCodePreview();
  }
  if (!anyDirty()) await loadCode();
  else renderCode();
  editor?.show(codeUI.active); // CodeMirror measures itself only while visible
}

async function loadCode() {
  const body = await api(`/api/plans/${codeUI.planId}`);
  codeUI.plan = body;
  codeUI.code = body.code;
  for (const file of Object.keys(CODE_FILES)) {
    codeUI.files[file] = body.latest[file];
    codeUI.text[file] = body.latest[file]?.content || "";
  }
  const cls = /^class\s+(\w+)/m.exec(codeUI.text.page_object);
  codeUI.module = cls ? cls[1].replace(/(?<!^)(?=[A-Z])/g, "_").toLowerCase() : null;
  await ensureEditor();
  editor.setAll();
  renderCode();
  editor.show(codeUI.active);
  updateRunStage(body, body.code); // in run.js
  refreshHistory("code", codeUI.planId); // in history.js
}

function toggleCodeHistory() {
  const node = $("code-history");
  if (!codeUI.planId) return;
  if (!node.hidden) {
    closeHistory("code");
    return;
  }
  openHistory("code", node, {
    planId: codeUI.planId, kinds: ["page_object", "tests"], kind: codeUI.active,
    isDirty: anyDirty,
    onRestored: async (kind) => {
      codeUI.text = { page_object: "", tests: "" }; // the confirm said unsaved edits are lost
      await loadCode();
      showCodeFile(kind);
    },
  });
  node.scrollIntoView({ behavior: "smooth", block: "start" });
}

// ---------- actions ----------

function setCodeStatus(text, isError = false) {
  const node = $("code-status");
  node.classList.toggle("error", isError); // keeps "working" (model progress bar)
  node.textContent = text;
}

function setCodeBusy(busy) {
  codeUI.busy = busy;
  renderCode();
}

// fresh: "Ask again", skip the cache of identical model requests (Step 6).
async function generateCode(fresh = false) {
  if (anyDirty() && !confirm("You have unsaved code edits. Generate new code anyway? Your edits will be lost.")) return;
  setCodeBusy(true);
  setWorking($("code-status"), true);
  try {
    const result = await withModelProgress((callId) => api(`/api/plans/${codeUI.planId}/code${fresh ? "?fresh=true" : ""}`, {
      method: "POST",
      headers: { "X-Call-Id": callId },
    }), (text) => setCodeStatus(text));
    setWorking($("code-status"), false);
    codeUI.calls = result.calls;
    codeUI.callsVersion = result.tests.version;
    codeUI.text = { page_object: "", tests: "" }; // not dirty any more
    codeUI.files = { page_object: null, tests: null };
    await loadCode();
    const s = result.code.summary;
    setCodeStatus(
      result.code.ready
        ? "Code generated. All checks passed."
        : `Code generated with ${s.errors} error(s). Review them below.`,
      !result.code.ready
    );
  } catch (err) {
    setWorking($("code-status"), false);
    setCodeStatus("Error: " + err.message, true);
  } finally {
    setCodeBusy(false);
  }
}

async function saveCode() {
  setCodeBusy(true);
  try {
    let last = null;
    for (const file of Object.keys(CODE_FILES)) {
      if (!isDirty(file)) continue;
      last = await api(`/api/plans/${codeUI.planId}/versions`, {
        method: "POST",
        body: JSON.stringify({ kind: file, content: codeUI.text[file], note: "Edited by the tester" }),
      });
    }
    await loadCode();
    const s = codeUI.code.summary;
    setCodeStatus(`Saved as a new version. ${s.errors} error(s), ${s.warnings} warning(s).`, s.errors > 0);
    return last;
  } catch (err) {
    setCodeStatus("Error: " + err.message, true);
  } finally {
    setCodeBusy(false);
  }
}

// ---------- rendering ----------

function renderCode() {
  const has = Boolean(codeUI.files.page_object || codeUI.files.tests);
  $("code-empty").hidden = has;
  $("code-body").hidden = !has;
  renderCodeSource();
  renderCodeTabs();
  renderCodeChecks();
  renderCodeDirty();
  renderLocators();
  renderCodeUsage();
  if (editor) editor.mark(codeUI.code?.problems || []);
}

function renderCodeSource() {
  const plan = codeUI.plan || planUI.plan;
  const code = codeUI.code;
  const approved = plan?.status === "approved" && plan.approved_version;
  $("code-plan").textContent = approved
    ? `Approved test plan: version ${plan.approved_version}` + (code ? ` · code from version ${code.plan_version ?? "?"}` : "")
    : "The test plan is not approved.";
  const stale = $("code-stale");
  stale.hidden = !code?.stale;
  if (code?.stale) {
    stale.textContent = plan.status === "approved"
      ? `This code is from plan version ${code.plan_version ?? "?"}, but version ${plan.approved_version} is approved now. Generate the code again.`
      : `The plan changed after version ${code.plan_version ?? "?"} was approved. Approve it again in the Plan tab, then generate the code again.`;
  }
  const btn = $("generate-code");
  btn.textContent = code ? "Generate code again" : "Generate code";
  btn.disabled = codeUI.busy || !approved;
}

function renderCodeTabs() {
  const counts = { page_object: 0, tests: 0 };
  for (const p of codeUI.code?.problems || []) if (p.level === "error" && p.file in counts) counts[p.file] += 1;
  for (const [file, info] of Object.entries(CODE_FILES)) {
    const tab = $("tab-" + file);
    tab.classList.toggle("active", codeUI.active === file);
    tab.setAttribute("aria-selected", String(codeUI.active === file));
    const saved = codeUI.files[file];
    tab.replaceChildren(
      el("span", "", info.label),
      el("span", "muted", ` ${info.name()}` + (saved ? ` · v${saved.version}` : "")),
      ...(counts[file] ? [el("span", "tab-errors", String(counts[file]))] : []),
      ...(isDirty(file) ? [el("span", "tab-dirty", "●")] : [])
    );
    if (saved) tab.title = `${saved.source} · ${saved.note || ""}`;
  }
}

function renderCodeChecks() {
  const code = codeUI.code;
  const badge = $("code-badge");
  const summary = $("code-summary");
  const hint = $("code-hint");
  if (!code) {
    badge.className = "plan-badge none";
    badge.textContent = "No code yet";
    summary.hidden = true;
    hint.textContent = "";
  } else {
    const s = code.summary;
    const dirty = anyDirty();
    badge.className = "plan-badge " + (code.ready && !dirty ? "approved" : "draft");
    badge.textContent = dirty ? "Unsaved edits" : code.ready ? "Ready to run" : code.stale ? "Out of date" : "Not ready";
    summary.replaceChildren(
      el("li", s.errors ? "error" : "ok", `${s.errors} error${s.errors === 1 ? "" : "s"}`),
      el("li", s.warnings ? "warning" : "ok", `${s.warnings} warning${s.warnings === 1 ? "" : "s"}`),
      el("li", "ok", `${Object.keys(code.tests_by_case || {}).length} of ${planCaseCount()} cases have a test`)
    );
    summary.hidden = false;
    hint.textContent = dirty
      ? "Save your edits to check them."
      : code.ready
        ? "All checks passed. Next: approve and run the tests (gate G2) in the Run tab."
        : "Fix the errors (click one to jump to its line), then save.";
  }

  const list = $("code-problems");
  const problems = code?.problems || [];
  list.hidden = problems.length === 0;
  list.replaceChildren(...problems.map((p) => {
    const item = el("li", p.level);
    const where = [p.file ? CODE_FILES[p.file].label : null, p.line ? `line ${p.line}` : null, p.case]
      .filter(Boolean).join(" · ");
    item.append(el("b", "", p.level === "error" ? "Error" : "Warning"));
    if (where) item.append(el("span", "where", where));
    item.append(el("span", "", p.message));
    if (p.hint) item.append(el("code", "hint", p.hint));
    if (p.file && p.line) {
      item.classList.add("clickable");
      item.tabIndex = 0;
      item.title = "Show this line";
      const go = () => showCodeFile(p.file, p.line);
      item.addEventListener("click", go);
      item.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
    }
    return item;
  }));
}

function planCaseCount() {
  return planUI.draft?.cases?.length ?? "?";
}

function renderCodeDirty() {
  const dirty = anyDirty();
  $("code-dirty").hidden = !dirty;
  $("save-code").disabled = codeUI.busy || !dirty;
  for (const file of Object.keys(CODE_FILES)) {
    const tab = $("tab-" + file);
    const dot = tab.querySelector(".tab-dirty");
    if (isDirty(file) && !dot) tab.append(el("span", "tab-dirty", "●"));
    if (!isDirty(file) && dot) dot.remove();
  }
  if (codeUI.code) {
    const badge = $("code-badge");
    if (dirty) { badge.className = "plan-badge draft"; badge.textContent = "Unsaved edits"; }
  }
}

function renderLocators() {
  const rows = codeUI.code?.locators || [];
  $("locators-card").hidden = rows.length === 0;
  const body = $("locators").querySelector("tbody");
  body.replaceChildren(...rows.map((l) => {
    const tr = document.createElement("tr");
    const element = state.data?.elements.find((e) => e.id === l.element_id);
    tr.title = `${element ? describe(element) : "#" + l.element_id} · page.${l.code}`;
    tr.append(
      el("td", "mono", l.property),
      el("td", "", "#" + l.element_id),
      el("td", "", l.strategy || "?"),
      el("td", l.unique && l.stable ? "ok" : "warning",
        (l.unique ? "unique" : "NOT unique") + " · " + (l.stable ? "stable" : "fragile"))
    );
    tr.tabIndex = 0;
    tr.addEventListener("mouseenter", () => setCodeHover(l.element_id));
    tr.addEventListener("mouseleave", () => setCodeHover(null));
    tr.addEventListener("click", () => showCodeFile("page_object", l.line));
    return tr;
  }));
}

// The model calls behind the newest tests: made here (fresh or reused, "Ask again" for a
// reused one), or after a reload, the stored result from the usage log (Step 6).
function renderCodeUsage() {
  const node = $("code-usage");
  const tests = codeUI.files.tests;
  let calls = null;
  let how = "fresh";
  if (codeUI.calls?.length && codeUI.callsVersion === tests?.version) {
    calls = codeUI.calls;
  } else if (tests && tests.source === "model") {
    const code = storedCalls((c) => c.plan_id === codeUI.planId &&
      (c.purpose === "code_generate" || c.purpose === "code_fix"));
    calls = code.filter((c) => c.tests_version === tests.version);
    if (!calls.length && code.length && code.every((c) => c.tests_version == null)) {
      // logged before Step 6 (no tests_version): the newest generation and its fix attempt
      const start = code.map((c) => c.purpose).lastIndexOf("code_generate");
      calls = start >= 0 && code[start].plan_version === tests.plan_version ? code.slice(start) : [];
    }
    how = "stored";
  }
  node.hidden = !calls?.length;
  if (!calls?.length) return;
  const reused = how === "fresh" && calls.some((c) => c.reused);
  node.replaceChildren(...calls.map((c, i) => {
    const row = el("div", "");
    row.append(el("span", "", c.purpose === "code_fix" ? "Fix attempt: " : "Model call: "));
    if (c.error) {
      row.append(el("span", "", `failed (${c.error})`));
      return row;
    }
    const last = i === calls.length - 1;
    row.append(...usageNodes(c, { how, askAgain: reused && last ? () => generateCode(true) : null }),
      el("span", "", ` · ${c.errors_after} error${c.errors_after === 1 ? "" : "s"} after`));
    return row;
  }));
}
usageState.listeners.push(() => { if (codeUI.planId && !codeUI.busy) renderCodeUsage(); });

function showCodeFile(file, line) {
  codeUI.active = file;
  renderCodeTabs();
  if (!editor) return;
  if (line) editor.jump(file, line);
  else editor.show(file);
}

// ---------- page preview (same boxes as the other tabs) ----------

function renderCodePreview() {
  const data = state.data;
  $("code-shot-boxes").replaceChildren();
  codeBoxes.clear();
  $("code-preview-card").hidden = !data?.has_screenshot;
  if (!data?.has_screenshot) return;
  const img = $("code-shot");
  img.onload = drawCodeBoxes;
  img.src = shotUrl(data);
}

function drawCodeBoxes() {
  const img = $("code-shot");
  const layer = $("code-shot-boxes");
  const width = img.naturalWidth;
  const height = img.naturalHeight;
  layer.replaceChildren();
  codeBoxes.clear();
  for (const item of state.data.elements) {
    const b = item.box;
    if (!b || !item.visible || b.y >= height) continue;
    const node = el("div", "shot-box");
    node.title = describe(item);
    node.style.left = `${(b.x / width) * 100}%`;
    node.style.top = `${(b.y / height) * 100}%`;
    node.style.width = `${(b.w / width) * 100}%`;
    node.style.height = `${(Math.min(b.h, height - b.y) / height) * 100}%`;
    node.append(el("span", "shot-num", String(item.id)));
    layer.append(node);
    codeBoxes.set(item.id, node);
  }
}

function setCodeHover(id) {
  codeBoxes.get(codeHoverId)?.classList.remove("hover");
  codeHoverId = id;
  const node = codeBoxes.get(id);
  if (!node) return;
  node.classList.add("hover");
  scrollWithin($("code-shot-wrap"), node);
}

// ---------- events ----------

$("generate-code").addEventListener("click", () => generateCode(false));
$("code-history-btn").addEventListener("click", toggleCodeHistory);
$("save-code").addEventListener("click", saveCode);
for (const file of Object.keys(CODE_FILES)) {
  $("tab-" + file).addEventListener("click", () => showCodeFile(file));
}
window.addEventListener("beforeunload", (event) => {
  if (anyDirty()) event.preventDefault();
});
