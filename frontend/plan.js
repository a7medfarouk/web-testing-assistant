// Plan tab (Phase 2, Step 2): design test cases with the model, edit them, approve (G1).
// Uses $, el, describe and state from app.js. All page text is shown with textContent.

// Keep these in sync with backend/plan_design.py (ACTIONS, CHECKS, BASES, UPLOAD_FILES).
// Step actions, grouped for the drop-down: [value, label, description].
const ACTION_GROUPS = [
  ["Typing", [
    ["fill", "fill", "Replace the field's text with the value."],
    ["type", "type key by key", "Type the value one key at a time, for fields that react to each key (autocomplete)."],
    ["clear", "clear", "Empty the field."],
    ["press", "press a key", "Press one key, e.g. Enter, Tab, Escape."],
    ["select", "select option", "Choose an option of a drop-down list."],
    ["upload", "upload a file", "Upload one of the runner's sample files."],
  ]],
  ["Mouse", [
    ["click", "click", "Click the element."],
    ["double_click", "double-click", "Double-click the element."],
    ["hover", "hover", "Move the mouse over the element, e.g. to open a menu or show an overlay."],
  ]],
  ["Checkboxes", [
    ["check", "check", "Tick a checkbox or choose a radio button."],
    ["uncheck", "uncheck", "Untick a checkbox."],
  ]],
  ["Focus", [
    ["focus", "focus", "Put the cursor in the field."],
    ["blur", "leave field (blur)", "Take the focus away, for checks that run when you leave a field."],
  ]],
];
const ACTIONS = ACTION_GROUPS.flatMap(([, items]) => items.map(([value]) => value));
const ACTION_NEEDS_VALUE = { fill: true, type: true, select: true, press: true, upload: true };
const UPLOAD_FILES = ["sample.txt", "sample.png", "sample.pdf"];

// check: [needs element, needs value]
const CHECKS = {
  visible: [true, false], hidden: [true, false], enabled: [true, false], disabled: [true, false],
  checked: [true, false], unchecked: [true, false], editable: [true, false], read_only: [true, false],
  focused: [true, false], empty: [true, false],
  element_text: [true, true], element_text_is: [true, true], element_text_absent: [true, true],
  element_value: [true, true], attribute: [true, true], has_class: [true, true],
  invalid: [true, false], validation_message: [true, true],
  url_contains: [false, true], url_is: [false, true], title_contains: [false, true], title_is: [false, true],
  page_text: [false, true], page_text_absent: [false, true], alert_text: [false, true],
};
// Expected-result checks, grouped for the drop-down: [value, label, description].
const CHECK_GROUPS = [
  ["Element state", [
    ["visible", "is visible", "The element is shown."],
    ["hidden", "is hidden", "The element isn't shown (or isn't there)."],
    ["enabled", "is enabled", "The element can be used."],
    ["disabled", "is disabled", "The element is greyed out and can't be used."],
    ["checked", "is checked", "The checkbox is ticked, or the radio button chosen."],
    ["unchecked", "is unchecked", "The checkbox isn't ticked."],
    ["editable", "is editable", "You can type in the field."],
    ["read_only", "is read-only", "You can't type in the field."],
    ["focused", "has focus", "The cursor is in this element."],
    ["empty", "is empty", "The field has no value (or the element no text)."],
  ]],
  ["Element content", [
    ["element_text", "text contains", "The element's text contains the value."],
    ["element_text_is", "text is exactly", "The element's whole text is the value."],
    ["element_text_absent", "text doesn't contain", "The element's text doesn't contain the value."],
    ["element_value", "value is", "The field's value. Empty = the field is empty."],
    ["attribute", "attribute is", "An attribute has this value, e.g. aria-expanded = true."],
    ["has_class", "has CSS class", "The element has this CSS class, e.g. active."],
  ]],
  ["Form validation (the browser's own)", [
    ["invalid", "is rejected", "The browser rejects the field, e.g. a required field left empty or a wrong email."],
    ["validation_message", "browser message is", "The browser's own message for the field, e.g. 'Please fill out this field.'"],
  ]],
  ["Page", [
    ["url_contains", "URL contains", "The page address contains the value."],
    ["url_is", "URL is exactly", "The page address is the value."],
    ["title_contains", "title contains", "The page title contains the value."],
    ["title_is", "title is exactly", "The page title is the value."],
    ["page_text", "page shows text", "The page's text contains the value."],
    ["page_text_absent", "page doesn't show text", "The page's text doesn't contain the value."],
  ]],
  ["Browser dialog", [
    ["alert_text", "alert says", "A browser alert (not a box in the page) contains the value."],
  ]],
];
const BASES = ["observed", "requirement", "assumption"];
const VALUE_HINTS = {
  fill: "text to type", type: "text to type", select: "option", press: "key, e.g. Enter",
};
const DEFAULT_WAIT_S = 5; // backend/plan_design.py DEFAULT_TIMEOUT_S
const MAX_WAIT_S = 60;

const planUI = {
  inspectionId: null,
  plan: null, // the plan row (status, approved_version, ...)
  version: null, // the newest saved plan version, with problems and summary
  draft: null, // the plan JSON being edited
  dirty: false,
  busy: false,
  usage: null, // usage of the last design/refine call made here (fresh or reused)
  lastRequest: null, // { planId, body } of that call, to ask again without the cache
};
const planBoxes = new Map();
let planHoverId = null;

// ---------- helpers ----------

async function api(url, options = {}) {
  const response = await fetch(url, {
    ...options,
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = data.detail;
    const err = new Error(
      typeof detail === "string" ? detail : detail?.message || `Request failed (${response.status})`
    );
    err.detail = detail;
    throw err;
  }
  return data;
}

function selectBox(options, value, onChange, placeholder) {
  const select = document.createElement("select");
  if (placeholder) {
    const opt = el("option", "", placeholder);
    opt.value = "";
    select.append(opt);
  }
  for (const [optValue, label] of options) {
    const opt = el("option", "", label);
    opt.value = String(optValue);
    select.append(opt);
  }
  select.value = value === null || value === undefined ? "" : String(value);
  select.addEventListener("change", () => onChange(select.value));
  return select;
}

function textBox(value, placeholder, onInput) {
  const input = document.createElement("input");
  input.type = "text";
  input.value = value || "";
  input.placeholder = placeholder || "";
  input.addEventListener("input", () => onInput(input.value));
  return input;
}

function smallButton(label, title, onClick, className = "icon") {
  const btn = el("button", className, label);
  btn.type = "button";
  btn.title = title;
  btn.setAttribute("aria-label", title);
  btn.addEventListener("click", onClick);
  return btn;
}

function elementOptions(current) {
  const options = state.data.elements.map((e) => {
    const unique = e.locators.some((l) => l.unique);
    return [e.id, describe(e) + (unique ? "" : "  ⚠ no unique locator")];
  });
  // Keep an id the model invented visible, so the tester sees what is wrong.
  if (current !== null && current !== undefined && current !== "" &&
      !state.data.elements.some((e) => String(e.id) === String(current))) {
    options.unshift([current, `#${current} ⚠ not in the inspection`]);
  }
  return options;
}

function setStatus(text, isError = false) {
  const node = $("plan-status");
  node.classList.toggle("error", isError); // keeps "working" (model progress bar)
  node.textContent = text;
}

function markDirty() {
  planUI.dirty = true;
  renderToolbar();
  renderApproval();
}

// ---------- loading ----------

async function openPlan() {
  const data = state.data;
  if (!data) return;
  updateElementsPill();
  if (planUI.inspectionId === data.inspection_id) {
    // The goal is typed after the inspection, so it may arrive after the Plan tab was
    // first opened: fill an empty Plan goal, never overwrite one the tester wrote.
    if (!planUI.draft && !$("plan-goal").value.trim()) $("plan-goal").value = goalInput.value.trim();
    return;
  }

  Object.assign(planUI, {
    inspectionId: data.inspection_id, plan: null, version: null, draft: null,
    dirty: false, usage: null,
  });
  updateCodeStage(null, null); // in code.js: locked until this inspection's plan says otherwise
  $("plan-page").textContent = `${data.title || "(untitled page)"} · ${data.elements.length} elements`;
  $("plan-goal").value = goalInput.value.trim();
  $("plan-reqs").value = "";
  setStatus("");
  renderPlanPreview();
  try {
    const plans = await api(`/api/plans?inspection_id=${encodeURIComponent(data.inspection_id)}`);
    if (plans.length) await loadPlan(plans[0].id);
    else renderPlan();
  } catch (err) {
    setStatus("Error: " + err.message, true);
    renderPlan();
  }
}

async function loadPlan(planId) {
  const body = await api(`/api/plans/${planId}`);
  const { latest, ...plan } = body;
  planUI.plan = plan;
  planUI.version = latest.plan;
  planUI.draft = null;
  planUI.dirty = false;
  if (latest.plan) {
    try {
      planUI.draft = JSON.parse(latest.plan.content);
    } catch {
      setStatus("The saved plan is not valid JSON. Design new tests to start again.", true);
    }
  }
  if (planUI.draft) {
    $("plan-goal").value = planUI.draft.goal || plan.goal || "";
    $("plan-reqs").value = planUI.draft.requirements || "";
  }
  renderPlan();
  updateCodeStage(plan, plan.code); // in code.js
  refreshHistory("plan", plan.id); // in history.js
}

function togglePlanHistory() {
  const node = $("plan-history");
  if (!planUI.plan) return;
  if (!node.hidden) {
    closeHistory("plan");
    return;
  }
  openHistory("plan", node, {
    planId: planUI.plan.id, kinds: ["plan"], kind: "plan",
    isDirty: () => planUI.dirty,
    onRestored: () => loadPlan(planUI.plan.id),
  });
  node.scrollIntoView({ behavior: "smooth", block: "start" });
}

function updateElementsPill() {
  const n = state.selected.size;
  $("plan-elements").textContent = n
    ? `Using the ${n} ticked element${n === 1 ? "" : "s"}`
    : `Using all ${state.data.elements.length} elements`;
}

// ---------- actions ----------

function setBusy(busy) {
  planUI.busy = busy;
  for (const id of ["design-btn", "refine-btn", "save-plan", "add-case"]) $(id).disabled = busy;
  renderToolbar();
  renderApproval();
}

async function ensurePlan() {
  if (planUI.plan) return planUI.plan.id;
  const plan = await api("/api/plans", {
    method: "POST",
    body: JSON.stringify({ inspection_id: planUI.inspectionId, goal: $("plan-goal").value.trim() || null }),
  });
  planUI.plan = plan;
  return plan.id;
}

async function saveDraft(note) {
  const planId = await ensurePlan();
  await api(`/api/plans/${planId}/versions`, {
    method: "POST",
    body: JSON.stringify({ kind: "plan", content: planUI.draft, note }),
  });
  await loadPlan(planId);
}

async function design(refine, again = null) {
  if ((!refine || again) && planUI.dirty &&
      !confirm("You have unsaved edits. Design a new plan anyway? Your edits will be lost.")) return;
  setBusy(true);
  setWorking($("plan-status"), true);
  try {
    const planId = again ? again.planId : await ensurePlan();
    if (refine && !again && planUI.dirty) await saveDraft("Edited by the tester (before refine)");
    // again: the exact request of the last call, sent with fresh=true so the cache is skipped
    const body = again ? again.body : {
      goal: $("plan-goal").value.trim() || null,
      requirements: $("plan-reqs").value.trim() || null,
      element_ids: [...state.selected],
      base: refine ? planUI.draft : null,
    };
    const result = await withModelProgress((callId) => api(`/api/plans/${planId}/generate${again ? "?fresh=true" : ""}`, {
      method: "POST",
      headers: { "X-Call-Id": callId },
      body: JSON.stringify(body),
    }), (text) => setStatus(text));
    setWorking($("plan-status"), false);
    planUI.usage = result.usage;
    planUI.usageVersion = result.version ?? null;
    planUI.lastRequest = { planId, body, refine };
    await loadPlan(planId);
    const s = result.summary;
    setStatus(
      `${planUI.draft.cases.length} case(s), ${planUI.draft.clarifications.filter((c) => !c.answer && !c.dismissed).length} open question(s)` +
      (s.errors ? `, ${s.errors} error(s) to fix` : "") + "."
    );
  } catch (err) {
    setWorking($("plan-status"), false);
    setStatus("Error: " + err.message, true);
  } finally {
    setBusy(false);
  }
}

async function savePlan() {
  setBusy(true);
  try {
    await saveDraft("Edited by the tester");
    setStatus("Saved as a new version.");
  } catch (err) {
    setStatus("Error: " + err.message, true);
  } finally {
    setBusy(false);
  }
}

// Throw away every unsaved edit (cases, answers, confirmations, goal, requirements) and go
// back to the newest saved version. Saved versions are never touched.
function discardChanges() {
  if (!planUI.dirty) return;
  const v = planUI.version;
  if (!confirm(v ? `Discard all unsaved changes and go back to saved version ${v.version}?`
                 : "Discard all unsaved changes?")) return;
  planUI.draft = null;
  if (v) {
    try {
      planUI.draft = JSON.parse(v.content);
    } catch {
      setStatus("The saved plan is not valid JSON. Design new tests to start again.", true);
    }
  }
  $("plan-goal").value = planUI.draft?.goal || planUI.plan?.goal || "";
  $("plan-reqs").value = planUI.draft?.requirements || "";
  planUI.dirty = false;
  renderPlan();
  if (v) setStatus(`Unsaved changes discarded. Back to version ${v.version}.`);
}

async function approvePlan() {
  setBusy(true);
  try {
    await api(`/api/plans/${planUI.plan.id}/approve`, {
      method: "POST",
      body: JSON.stringify({ version: planUI.version.version, acknowledge_changes: $("plan-ack").checked }),
    });
    await loadPlan(planUI.plan.id);
    setStatus(`Plan version ${planUI.version.version} approved.`);
  } catch (err) {
    setStatus("Error: " + err.message, true);
  } finally {
    setBusy(false);
  }
}

// ---------- rendering ----------

function renderPlan() {
  const has = Boolean(planUI.draft);
  $("plan-empty").hidden = has;
  $("plan-body").hidden = !has;
  $("refine-btn").hidden = !has;
  if (has) {
    renderProblems();
    renderQuestions();
    renderCases();
  }
  renderToolbar();
  renderApproval();
}

function problemsFor(caseId) {
  if (!planUI.version?.problems || planUI.dirty) return [];
  return planUI.version.problems.filter((p) => p.case === caseId);
}

function problemList(problems) {
  const ul = el("ul", "problems");
  for (const p of problems) {
    const li = el("li", p.level);
    if (p.where) li.append(el("b", "", p.where + ": "));
    li.append(document.createTextNode(p.message));
    ul.append(li);
  }
  return ul;
}

function renderProblems() {
  const box = $("plan-problems");
  const list = problemsFor(null).filter((p) => p.where !== "questions");
  box.replaceChildren(...problemList(list).children);
  box.hidden = list.length === 0;
}

function renderQuestions() {
  const list = planUI.draft.clarifications || [];
  $("questions-card").hidden = list.length === 0;
  const box = $("questions");
  box.replaceChildren();
  list.forEach((c) => {
    const item = el("div", "question" + (c.dismissed ? " dismissed" : ""));
    const head = el("div", "question-head");
    head.append(el("span", "question-text", c.question));
    head.append(smallButton(c.dismissed ? "Undo dismiss" : "Dismiss",
      c.dismissed ? "Ask this question again" : "This question doesn't matter for the plan",
      () => { c.dismissed = !c.dismissed; markDirty(); renderQuestions(); }, "link"));
    item.append(head);
    if (!c.dismissed) {
      const answer = document.createElement("textarea");
      answer.rows = 2;
      answer.value = c.answer || "";
      answer.placeholder = "Your answer";
      answer.setAttribute("aria-label", `Answer to: ${c.question}`);
      answer.addEventListener("input", () => { c.answer = answer.value; markDirty(); });
      item.append(answer);
    }
    box.append(item);
  });
}

function stepRow(caseObj, step, index) {
  const row = el("div", "row");
  row.addEventListener("mouseenter", () => setPlanHover(step.element_id));
  row.addEventListener("mouseleave", () => setPlanHover(null));
  row.append(el("span", "row-num", String(index + 1)));
  row.append(groupedSelect(ACTION_GROUPS, step.action, (v) => {
    step.action = v;
    if (!ACTION_NEEDS_VALUE[v]) step.value = "";
    if (v === "upload" && !UPLOAD_FILES.includes(step.value)) step.value = UPLOAD_FILES[0];
    markDirty();
    renderCases();
  }));
  row.append(selectBox(elementOptions(step.element_id), step.element_id, (v) => {
    step.element_id = v === "" ? null : Number(v);
    setPlanHover(step.element_id);
    markDirty();
  }, "Choose element"));
  if (step.action === "upload") {
    const file = selectBox(UPLOAD_FILES.map((f) => [f, f]), step.value, (v) => { step.value = v; markDirty(); },
      "Choose a sample file");
    file.title = "The runner creates these files for every run. No file of this computer is uploaded.";
    row.append(file);
  } else if (ACTION_NEEDS_VALUE[step.action]) {
    row.append(textBox(step.value, VALUE_HINTS[step.action], (v) => { step.value = v; markDirty(); }));
  } else {
    row.append(el("span", "spacer"));
  }
  const tools = el("span", "row-tools");
  tools.append(
    smallButton("↑", "Move step up", () => moveItem(caseObj.steps, index, -1)),
    smallButton("↓", "Move step down", () => moveItem(caseObj.steps, index, 1)),
    smallButton("✕", "Remove step", () => { caseObj.steps.splice(index, 1); markDirty(); renderCases(); })
  );
  row.append(tools);
  return row;
}

function expectedRow(caseObj, exp, index) {
  const row = el("div", "row");
  row.addEventListener("mouseenter", () => setPlanHover(exp.element_id));
  row.addEventListener("mouseleave", () => setPlanHover(null));
  row.append(el("span", "row-num", String(index + 1)));
  row.append(groupedSelect(CHECK_GROUPS, exp.check, (v) => {
    exp.check = v;
    const [needsElement, needsValue] = CHECKS[v] || [false, false];
    if (!needsElement) exp.element_id = null;
    if (!needsValue) exp.value = "";
    if (v === "attribute") exp.attribute = exp.attribute || "";
    else delete exp.attribute;
    markDirty();
    renderCases();
  }));
  const [needsElement, needsValue] = CHECKS[exp.check] || [true, true];
  row.append(needsElement
    ? selectBox(elementOptions(exp.element_id), exp.element_id, (v) => {
        exp.element_id = v === "" ? null : Number(v);
        setPlanHover(exp.element_id);
        markDirty();
      }, "Choose element")
    : el("span", "spacer muted", "whole page"));
  const valueBox = needsValue
    ? textBox(exp.value, VALUE_PLACEHOLDERS[exp.check] || "expected text",
        (v) => { exp.value = v; markDirty(); })
    : el("span", "spacer");
  if (exp.check === "attribute") {
    const pair = el("span", "attribute-pair");
    const name = textBox(exp.attribute, "attribute, e.g. href", (v) => { exp.attribute = v; markDirty(); });
    name.className = "attribute-name";
    pair.append(name, valueBox);
    row.append(pair);
  } else {
    row.append(valueBox);
  }
  row.append(waitBox(exp));
  const basis = selectBox(BASES.map((b) => [b, b]), exp.basis, (v) => {
    exp.basis = v;
    exp.confirmed = false;
    markDirty();
    renderCases();
  });
  basis.className = "basis basis-" + (exp.basis || "none");
  basis.title = "observed: seen on the page · requirement: from you · assumption: the model's guess";
  row.append(basis);
  const tools = el("span", "row-tools");
  if (exp.basis === "assumption") {
    if (exp.confirmed) {
      tools.append(el("span", "chip ok", "confirmed"), smallButton("Undo", "Take the confirmation back",
        () => { exp.confirmed = false; markDirty(); renderCases(); }, "link"));
    } else {
      tools.append(smallButton("Confirm", "I confirm this expected result is right",
        () => { exp.confirmed = true; markDirty(); renderCases(); }, "confirm"));
    }
  }
  tools.append(smallButton("✕", "Remove expected result",
    () => { caseObj.expected.splice(index, 1); markDirty(); renderCases(); }));
  row.append(tools);
  return row;
}

const VALUE_PLACEHOLDERS = {
  element_value: "empty = the field is empty",
  attribute: "value (empty = no value)",
  has_class: "class, e.g. active",
  validation_message: "the browser's message",
  url_contains: "part of the address",
  url_is: "the whole address",
};

// "wait up to [ ] s": how long the expected result may take to come true (timeout_s).
// Empty = the default wait. Stored only when set, like the backend does.
function waitBox(exp) {
  const box = el("label", "wait");
  box.title = `How long this result may take to appear. Empty = ${DEFAULT_WAIT_S} s (the default). ` +
    `At most ${MAX_WAIT_S} s. Playwright checks again and again until it is true or the time runs out.`;
  const input = document.createElement("input");
  input.type = "number";
  input.min = "1";
  input.max = String(MAX_WAIT_S);
  input.step = "1";
  input.placeholder = String(DEFAULT_WAIT_S);
  input.value = exp.timeout_s ?? "";
  input.setAttribute("aria-label", "Wait up to (seconds)");
  input.addEventListener("input", () => {
    const text = input.value.trim();
    if (text === "") delete exp.timeout_s;
    else exp.timeout_s = Number.isInteger(Number(text)) ? Number(text) : text;
    markDirty();
  });
  box.append(el("span", "wait-label", "wait"), input, el("span", "wait-label", "s"));
  return box;
}

// A drop-down with option groups; each option's description is its tooltip.
// A value that isn't in the groups (e.g. a check the model made up) is kept and shown.
function groupedSelect(groups, value, onChange) {
  const select = document.createElement("select");
  let found = false;
  for (const [groupLabel, items] of groups) {
    const group = document.createElement("optgroup");
    group.label = groupLabel;
    for (const [optValue, label, description] of items) {
      const opt = el("option", "", label);
      opt.value = optValue;
      opt.title = `${optValue}: ${description}`;
      group.append(opt);
      found = found || optValue === value;
    }
    select.append(group);
  }
  if (!found && value) {
    const opt = el("option", "", `${value} (unknown)`);
    opt.value = value;
    select.prepend(opt);
  }
  select.value = value || "";
  const item = groups.flatMap(([, items]) => items).find(([v]) => v === select.value);
  select.title = item ? `${item[0]}: ${item[2]}` : "";
  select.addEventListener("change", () => onChange(select.value));
  return select;
}

function moveItem(list, index, delta) {
  const target = index + delta;
  if (target < 0 || target >= list.length) return;
  [list[index], list[target]] = [list[target], list[index]];
  markDirty();
  renderCases();
}

function nextCaseId() {
  const used = new Set(planUI.draft.cases.map((c) => c.id));
  let n = planUI.draft.cases.length + 1;
  while (used.has(`TC${n}`)) n += 1;
  return `TC${n}`;
}

function caseCard(caseObj, index) {
  const card = el("section", "card case");
  const head = el("div", "case-head");
  head.append(el("span", "case-id", caseObj.id));
  const title = textBox(caseObj.title, "Case title", (v) => { caseObj.title = v; markDirty(); });
  title.className = "case-title";
  title.setAttribute("aria-label", `Title of ${caseObj.id}`);
  head.append(title);
  head.append(smallButton("Delete case", `Delete ${caseObj.id}`, () => {
    if (!confirm(`Delete ${caseObj.id}?`)) return;
    planUI.draft.cases.splice(index, 1);
    markDirty();
    renderCases();
  }, "link danger"));
  card.append(head);

  card.append(el("h3", "", "Steps"));
  caseObj.steps.forEach((s, i) => card.append(stepRow(caseObj, s, i)));
  card.append(smallButton("+ Add step", "Add a step", () => {
    caseObj.steps.push({ action: "click", element_id: null, value: "" });
    markDirty();
    renderCases();
  }, "link"));

  card.append(el("h3", "", "Expected results"));
  caseObj.expected.forEach((e, i) => card.append(expectedRow(caseObj, e, i)));
  card.append(smallButton("+ Add expected result", "Add an expected result", () => {
    caseObj.expected.push({ check: "page_text", element_id: null, value: "", basis: "requirement", confirmed: false });
    markDirty();
    renderCases();
  }, "link"));

  if (caseObj.assumptions?.length) {
    card.append(el("h3", "", "Assumed business rules"));
    caseObj.assumptions.forEach((a, i) => {
      const row = el("div", "assumption");
      row.append(el("span", "", a.text));
      const tools = el("span", "row-tools");
      if (a.confirmed) {
        tools.append(el("span", "chip ok", "confirmed"), smallButton("Undo", "Take the confirmation back",
          () => { a.confirmed = false; markDirty(); renderCases(); }, "link"));
      } else {
        tools.append(smallButton("Confirm", "This rule is right",
          () => { a.confirmed = true; markDirty(); renderCases(); }, "confirm"));
      }
      tools.append(smallButton("✕", "Remove this assumption",
        () => { caseObj.assumptions.splice(i, 1); markDirty(); renderCases(); }));
      row.append(tools);
      card.append(row);
    });
  }

  const problems = problemsFor(caseObj.id);
  if (problems.length) card.append(problemList(problems));
  return card;
}

function renderCases() {
  const box = $("cases");
  box.replaceChildren(...planUI.draft.cases.map(caseCard));
}

function renderToolbar() {
  $("dirty-note").hidden = !planUI.dirty;
  $("save-plan").disabled = planUI.busy || !planUI.dirty;
  $("discard-plan").disabled = planUI.busy || !planUI.dirty;
}

function renderApproval() {
  const badge = $("plan-badge");
  const summaryEl = $("plan-summary");
  const approve = $("approve-btn");
  const hint = $("approve-hint");
  const v = planUI.version;
  const plan = planUI.plan;

  if (!v) {
    badge.className = "plan-badge none";
    badge.textContent = "No plan yet";
    summaryEl.hidden = true;
    approve.disabled = true;
    hint.textContent = "";
    $("plan-changes").hidden = true;
  } else {
    const approved = plan.status === "approved" && plan.approved_version === v.version;
    badge.className = "plan-badge " + (approved ? "approved" : "draft");
    badge.textContent = approved
      ? `Approved · v${v.version}`
      : `Draft · v${v.version}` + (plan.approved_version ? ` (v${plan.approved_version} was approved)` : "");
    const s = v.summary;
    summaryEl.replaceChildren(
      el("li", s.errors ? "error" : "ok", `${s.errors} error${s.errors === 1 ? "" : "s"}`),
      el("li", s.to_confirm ? "confirm" : "ok", `${s.to_confirm} to answer or confirm`),
      el("li", s.warnings ? "warning" : "ok", `${s.warnings} warning${s.warnings === 1 ? "" : "s"}`)
    );
    summaryEl.hidden = false;
    const changes = approved ? [] : v.changes || [];
    renderPlanChanges(changes, v.version);
    const needsAck = changes.length > 0 && !$("plan-ack").checked;
    approve.disabled = planUI.busy || planUI.dirty || approved || !s.can_approve || needsAck;
    hint.textContent = approved
      ? "Approved. Next: generate the code in the Code tab. Any change makes a new draft version that needs approval again."
      : planUI.dirty
        ? "Save your changes first."
        : s.can_approve
          ? "Ready: approving records exactly this version."
          : "Fix the errors and answer or confirm what's open (marked in yellow) to approve.";
    if (!approved && s.can_approve && !planUI.dirty && needsAck) {
      hint.textContent = "Review the changes above and confirm them to approve.";
    }
  }

  renderPlanUsage();
}

// The model call behind the newest plan version: made here (fresh or reused, with "Ask
// again" for a reused one), or, after a reload, the stored result from the usage log.
function renderPlanUsage() {
  const node = $("plan-usage");
  const latest = planUI.version;
  let u = null;
  let how = "fresh";
  if (planUI.usage && planUI.usageVersion === latest?.version) {
    u = planUI.usage;
  } else if (latest && latest.source === "model" && planUI.plan) {
    u = storedCalls((c) => c.plan_id === planUI.plan.id && c.version === latest.version &&
      (c.purpose === "plan_design" || c.purpose === "plan_refine") && !c.error).pop() || null;
    how = "stored";
  }
  node.hidden = !u;
  if (!u) return;
  const again = planUI.lastRequest && planUI.usage === u && u.reused
    ? () => design(planUI.lastRequest.refine, planUI.lastRequest) : null;
  node.replaceChildren(el("span", "", "Model call for this version: "), ...usageNodes(u, { how, askAgain: again }));
}
usageState.listeners.push(() => { if (planUI.plan) renderPlanUsage(); });

// Intent changes since the last approved version (Step 4). Approval needs them confirmed.
let planAckVersion = null;
function renderPlanChanges(changes, version) {
  const box = $("plan-changes");
  box.hidden = changes.length === 0;
  if (planAckVersion !== version) {
    $("plan-ack").checked = false; // a new version needs a new confirmation
    planAckVersion = version;
  }
  $("plan-changes-list").replaceChildren(...changes.map((c) => {
    const li = el("li", c.weakens ? "weakens" : "", `${c.case}: ${c.message}`);
    if (c.weakens) li.title = "This removes or loosens something the approved tests checked.";
    return li;
  }));
}

// ---------- page preview ----------

function renderPlanPreview() {
  const data = state.data;
  const img = $("plan-shot");
  $("plan-shot-boxes").replaceChildren();
  planBoxes.clear();
  $("plan-preview-card").hidden = !data.has_screenshot;
  if (!data.has_screenshot) return;
  img.onload = drawPlanBoxes;
  img.src = shotUrl(data);
}

function drawPlanBoxes() {
  const img = $("plan-shot");
  const layer = $("plan-shot-boxes");
  const width = img.naturalWidth;
  const height = img.naturalHeight;
  layer.replaceChildren();
  planBoxes.clear();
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
    planBoxes.set(item.id, node);
  }
}

function setPlanHover(id) {
  planBoxes.get(planHoverId)?.classList.remove("hover");
  planHoverId = id;
  const node = planBoxes.get(id);
  if (!node) return;
  node.classList.add("hover");
  scrollWithin($("plan-shot-wrap"), node);
}

// ---------- events ----------

$("design-btn").addEventListener("click", () => design(false));
$("refine-btn").addEventListener("click", () => design(true));
$("save-plan").addEventListener("click", savePlan);
$("discard-plan").addEventListener("click", discardChanges);
$("plan-history-btn").addEventListener("click", togglePlanHistory);
$("approve-btn").addEventListener("click", approvePlan);
$("plan-ack").addEventListener("change", renderApproval);
$("add-case").addEventListener("click", () => {
  planUI.draft.cases.push({
    id: nextCaseId(),
    title: "",
    steps: [{ action: "click", element_id: null, value: "" }],
    expected: [{ check: "page_text", element_id: null, value: "", basis: "requirement", confirmed: false }],
    assumptions: [],
  });
  markDirty();
  renderCases();
});
for (const [id, key] of [["plan-goal", "goal"], ["plan-reqs", "requirements"]]) {
  $(id).addEventListener("input", () => {
    if (!planUI.draft) return;
    planUI.draft[key] = $(id).value;
    markDirty();
  });
}
window.addEventListener("beforeunload", (event) => {
  if (planUI.dirty) event.preventDefault();
});
