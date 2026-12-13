// Run tab (Phase 2, Step 4): approve and run the generated tests (gate G2), see the results
// with screenshots and videos, give feedback, revise a test and approve the rerun.
// Uses $, el, state (app.js), api, planUI, loadPlan (plan.js) and codeUI, loadCode (code.js).
// Everything from the page, the run and the model is shown with textContent.

const runUI = {
  planId: null,
  plan: null, // plan row with latest versions and code state
  code: null,
  runs: [],
  run: null, // the run being shown, with results
  checked: new Set(), // tests ticked for the next run
  busy: false,
  revision: null, // { testName, caseId, version (plan version + problems + changes), reasons, usage, code }
};

// ---------- stage button ----------

function updateRunStage(plan, code) {
  const btn = document.querySelector('.stage[data-stage="run"]');
  const open = Boolean(plan && code && (code.ready || code.tests_version));
  btn.disabled = !open;
  btn.title = open ? "Approve and run the tests, see results" : "Generate code that passes the checks first";
  updateMaintainStage(plan, code); // maintain.js
}

// ---------- loading ----------

async function openRun() {
  const planId = planUI.plan?.id;
  if (!planId) return;
  if (runUI.planId !== planId) {
    Object.assign(runUI, { planId, run: null, revision: null, checked: new Set() });
  }
  await loadRun();
}

async function loadRun(showRunId) {
  const [plan, runs] = await Promise.all([
    api(`/api/plans/${runUI.planId}`),
    api(`/api/plans/${runUI.planId}/runs`),
  ]);
  runUI.plan = plan;
  runUI.code = plan.code;
  runUI.runs = runs;
  const tests = testList();
  // Keep the ticks the tester made; tick everything for code we haven't seen yet.
  const known = new Set(tests.map((t) => t.name));
  for (const name of [...runUI.checked]) if (!known.has(name)) runUI.checked.delete(name);
  if (runUI.checked.size === 0) for (const t of tests) runUI.checked.add(t.name);
  const id = showRunId ?? runUI.run?.id ?? runs[0]?.id;
  runUI.run = id ? await api(`/api/runs/${id}`) : null;
  renderRun();
}

function testList() {
  // [{name, caseId, title}] in plan order, from the code checks (case → test function).
  const byCase = runUI.code?.tests_by_case || {};
  const cases = planCases();
  return Object.entries(byCase).map(([caseId, name]) => ({
    name, caseId, title: cases.find((c) => c.id === caseId)?.title || "",
  }));
}

function planCases() {
  try {
    return JSON.parse(runUI.plan?.latest?.plan?.content || "{}").cases || [];
  } catch {
    return [];
  }
}

// ---------- actions ----------

function setRunStatus(text, isError = false) {
  const node = $("run-status");
  node.className = isError ? "error" : "";
  node.textContent = text;
}

async function startRun(onlyTests) {
  const code = runUI.code;
  const all = testList().map((t) => t.name);
  const chosen = onlyTests || all.filter((n) => runUI.checked.has(n));
  if (!chosen.length) return;
  runUI.busy = true;
  renderRun();
  const started = Date.now();
  const label = chosen.length === all.length ? "all tests" : `${chosen.length} of ${all.length} tests`;
  setRunStatus(`Running ${label} (headless)...`);
  const timer = setInterval(() => {
    setRunStatus(`Running ${label} (headless)... ${Math.round((Date.now() - started) / 1000)}s`);
  }, 1000);
  try {
    const run = await api(`/api/plans/${runUI.planId}/runs`, {
      method: "POST",
      body: JSON.stringify({
        page_object_version: code.page_object_version,
        tests_version: code.tests_version,
        tests: chosen.length === all.length ? null : chosen,
      }),
    });
    runUI.revision = null;
    await loadRun(run.id);
    const passed = run.results.filter((r) => r.outcome === "passed").length;
    setRunStatus(run.status === "error"
      ? `Run #${run.id} stopped with an error.`
      : `Run #${run.id}: ${passed} of ${run.results.length} passed.`, run.status === "error");
  } catch (err) {
    setRunStatus("Error: " + err.message, true);
    await loadRun().catch(() => {});
  } finally {
    clearInterval(timer);
    runUI.busy = false;
    renderRun();
  }
}

async function markRealFailure(result, note) {
  try {
    await api(`/api/runs/${runUI.run.id}/results/${encodeURIComponent(result.test_name)}/review`, {
      method: "POST",
      body: JSON.stringify({ note: note || null }),
    });
    await loadRun(runUI.run.id);
  } catch (err) {
    setRunStatus("Error: " + err.message, true);
  }
}

// fresh: "Ask again", skip the cache of identical model requests (Step 6).
async function reviseTest(result, feedback, statusNode, buttons, fresh = false) {
  for (const b of buttons) b.disabled = true;
  statusNode.className = "";
  setWorking(statusNode, true);
  try {
    const version = await withModelProgress((callId) =>
      api(`/api/runs/${runUI.run.id}/results/${encodeURIComponent(result.test_name)}/revise${fresh ? "?fresh=true" : ""}`, {
        method: "POST",
        headers: { "X-Call-Id": callId },
        body: JSON.stringify({ feedback }),
      }), (text) => { statusNode.textContent = text; });
    runUI.revision = {
      testName: result.test_name, caseId: result.case_id, version,
      reasons: version.reasons, usage: version.usage, code: null, result, feedback,
    };
    planUI.inspectionId = null; // the Plan tab reloads the new draft next time
    await loadRun(runUI.run.id);
    $("revision-card").scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (err) {
    statusNode.className = "error";
    statusNode.textContent = "Error: " + err.message;
    for (const b of buttons) b.disabled = false;
  } finally {
    setWorking(statusNode, false);
  }
}

async function approveRevision(button, statusNode) {
  const rev = runUI.revision;
  button.disabled = true;
  statusNode.className = "";
  statusNode.textContent = "Approving the plan (G1)...";
  setWorking(statusNode, true);
  try {
    await api(`/api/plans/${runUI.planId}/approve`, {
      method: "POST",
      body: JSON.stringify({ version: rev.version.version, acknowledge_changes: true }),
    });
    const generated = await withModelProgress((callId) =>
      api(`/api/plans/${runUI.planId}/code`, { method: "POST", headers: { "X-Call-Id": callId } }),
      (text) => { statusNode.textContent = "Plan approved (G1). " + text; });
    rev.code = generated;
    codeUI.planId = null; // the Code tab reloads the new code next time
    planUI.inspectionId = null;
    runUI.checked = new Set([generated.code.tests_by_case?.[rev.caseId]].filter(Boolean));
    await loadRun(runUI.run?.id);
  } catch (err) {
    statusNode.className = "error";
    statusNode.textContent = "Error: " + err.message;
    button.disabled = false;
  } finally {
    setWorking(statusNode, false);
  }
}

// ---------- rendering ----------

function renderRun() {
  renderWhatWillRun();
  renderHistory();
  const run = runUI.run;
  $("run-empty").hidden = Boolean(run);
  $("run-body").hidden = !run;
  if (!run) return;
  renderSummary(run);
  renderRevision();
  const latest = runUI.runs[0]?.id === run.id;
  $("run-results").replaceChildren(...run.results.map((r) => resultCard(run, r, latest)));
}

function renderWhatWillRun() {
  const code = runUI.code;
  const plan = runUI.plan;
  const what = $("run-what");
  const box = $("run-tests");
  const btn = $("run-btn");
  const hint = $("run-hint");
  if (!code) {
    what.textContent = "No code yet: generate it in the Code tab.";
    box.replaceChildren();
    btn.disabled = true;
    hint.textContent = "";
    return;
  }
  let host = "";
  try { host = new URL(state.data?.url || "").host; } catch { host = ""; }
  what.textContent =
    `Plan v${code.plan_version ?? "?"} · page object v${code.page_object_version} · tests v${code.tests_version}` +
    (host ? ` · only ${host}` : "");
  const tests = testList();
  box.replaceChildren(...tests.map((t) => {
    const label = el("label", "run-test");
    const box = document.createElement("input");
    box.type = "checkbox";
    box.checked = runUI.checked.has(t.name);
    box.disabled = runUI.busy;
    box.addEventListener("change", () => {
      if (box.checked) runUI.checked.add(t.name);
      else runUI.checked.delete(t.name);
      renderWhatWillRun();
    });
    label.append(box, el("b", "", t.caseId), el("span", "", t.title || t.name));
    label.title = t.name;
    return label;
  }));
  const chosen = tests.filter((t) => runUI.checked.has(t.name)).length;
  btn.disabled = runUI.busy || !code.ready || chosen === 0;
  btn.textContent = runUI.runs.length ? "Approve and rerun (G2)" : "Approve and run (G2)";
  hint.textContent = code.stale
    ? `The code is out of date: plan v${plan.approved_version ?? "?"} is ${plan.status}. Approve the plan and generate the code again.`
    : !code.ready
      ? "The code has errors: fix them in the Code tab first."
      : chosen === 0
        ? "Tick at least one test."
        : `Approving records exactly these versions, then the runner runs ${chosen === tests.length ? "all" : chosen} test${chosen === 1 ? "" : "s"} headless.`;
}

function renderHistory() {
  const list = $("run-history");
  $("run-history-empty").hidden = runUI.runs.length > 0;
  list.replaceChildren(...runUI.runs.map((r) => {
    const li = el("li");
    const btn = el("button", "run-item" + (runUI.run?.id === r.id ? " current" : ""));
    btn.type = "button";
    const outcome = r.status === "error" ? "error" : r.failed ? "failed" : "passed";
    btn.append(
      el("span", "badge " + outcome, r.status === "error" ? "error" : `${r.passed}/${r.passed + r.failed}`),
      el("span", "", `Run #${r.id}`),
      el("span", "muted", `${(r.approved_at || "").replace("T", " ").slice(5, 16)} · tests v${r.tests_version}`)
    );
    btn.addEventListener("click", async () => {
      runUI.run = await api(`/api/runs/${r.id}`);
      renderRun();
    });
    li.append(btn);
    return li;
  }));
}

function renderSummary(run) {
  const box = $("run-summary");
  const passed = run.results.filter((r) => r.outcome === "passed").length;
  const failed = run.results.filter((r) => r.outcome === "failed" || r.outcome === "error").length;
  const head = el("div", "run-head");
  head.append(
    el("h2", "", `Run #${run.id}`),
    el("span", "badge " + (run.status === "error" ? "error" : failed ? "failed" : "passed"),
      run.status === "error" ? "Run error" : `${passed} passed · ${failed} failed`)
  );
  const facts = el("p", "muted",
    `Approved ${(run.approved_at || "").replace("T", " ").slice(0, 19)} · plan code: page object v${run.page_object_version}, tests v${run.tests_version}` +
    ` · ${run.selected ? `${run.selected.length} selected test(s)` : "all tests"} · target ${run.target || "?"}`);
  const timing = el("p", "timing",
    `Test execution (browser): ${run.duration_s ?? "?"} s, headless. ` +
    "Model time isn't part of this; it is shown with each model call.");
  box.replaceChildren(head, facts, timing);
  if (run.blocked?.length) {
    box.append(el("p", "blocked", `Blocked navigation to another host: ${run.blocked.join(", ")}`));
  }
  if (run.error) {
    box.append(el("pre", "run-error", run.error));
  }
}

function resultCard(run, r, latest) {
  const card = el("section", "card result " + r.outcome);
  const head = el("div", "result-head");
  const caseTitle = planCases().find((c) => c.id === r.case_id)?.title;
  head.append(
    el("span", "badge " + r.outcome, r.outcome),
    el("b", "", r.case_id ? `${r.case_id} · ${caseTitle || r.test_name}` : r.test_name),
    el("span", "muted", `${r.test_name} · ${r.duration_s ?? "?"} s`)
  );
  card.append(head);

  if (r.review === "real_failure") {
    card.append(el("p", "review real", "Confirmed by the tester as a real bug in the page." +
      (r.feedback ? ` Note: ${r.feedback}` : "")));
  } else if (r.review === "revised") {
    card.append(el("p", "review revised", `The tester said the test was wrong: “${r.feedback}”. A revised case was proposed.`));
  }

  const body = el("div", "result-body");
  const media = el("div", "result-media");
  if (r.screenshot) {
    const img = document.createElement("img");
    img.src = `/api/runs/${run.id}/files/${encodeURIComponent(r.screenshot)}`;
    img.alt = `Screenshot at the end of ${r.test_name}`;
    img.title = "Click to enlarge";
    img.addEventListener("click", () => img.classList.toggle("large"));
    media.append(img);
  }
  if (r.video) {
    const show = el("button", "link", "Show video");
    show.type = "button";
    show.addEventListener("click", () => {
      const video = document.createElement("video");
      video.controls = true;
      video.autoplay = true;
      video.src = `/api/runs/${run.id}/files/${encodeURIComponent(r.video)}`;
      show.replaceWith(video);
    });
    media.append(show);
  }
  body.append(media);

  const text = el("div", "result-text");
  if (r.message) text.append(el("pre", "failure-message", r.message));
  if (r.details) {
    const details = el("details");
    details.append(el("summary", "", "Full failure details"), el("pre", "failure-details", r.details));
    text.append(details);
  }
  if (!r.message && r.outcome === "passed") text.append(el("p", "muted", "All its steps and checks passed."));
  if ((r.outcome === "failed" || r.outcome === "error") && !r.review && latest && r.case_id) {
    text.append(feedbackBox(r));
  }
  body.append(text);
  card.append(body);
  return card;
}

function feedbackBox(r) {
  const box = el("div", "feedback");
  box.append(el("b", "", "Is this a bug in the page, or is the test wrong?"));
  const area = document.createElement("textarea");
  area.rows = 2;
  area.placeholder = "If the test is wrong, say what should change, e.g. “After a failed login both fields are cleared.”";
  const status = el("p", "");
  const wrong = el("button", "primary small", "The test is wrong: revise it");
  wrong.type = "button";
  const real = el("button", "secondary small", "Real bug in the page");
  real.type = "button";
  const buttons = [wrong, real];
  wrong.addEventListener("click", () => {
    const feedback = area.value.trim();
    if (!feedback) {
      status.className = "error";
      status.textContent = "Write what should change first.";
      return;
    }
    reviseTest(r, feedback, status, buttons);
  });
  real.addEventListener("click", () => markRealFailure(r, area.value.trim()));
  const row = el("div", "feedback-buttons");
  row.append(wrong, real);
  box.append(area, row, status);
  return box;
}

function renderRevision() {
  const card = $("revision-card");
  const rev = runUI.revision;
  card.hidden = !rev;
  if (!rev) return;
  const v = rev.version;
  const s = v.summary;
  card.replaceChildren(el("h2", "", `Proposed revision of ${rev.caseId} · plan v${v.version} (draft)`));

  const plan = runUI.plan;
  const approvedNow = plan.status === "approved" && plan.approved_version === v.version;
  if (rev.reasons?.length) {
    card.append(el("p", "helper", "What the model changed, and why:"));
    const ul = el("ul", "reasons");
    for (const r of rev.reasons) ul.append(el("li", "", r.why ? `${r.what} (${r.why})` : r.what));
    card.append(ul);
  }
  const changes = v.changes || [];
  card.append(el("p", "helper", changes.length
    ? "Changes to what the test does or checks, compared with the approved plan:"
    : "The model's answer changes nothing the test does or checks."));
  if (changes.length) {
    const ul = el("ul", "intent-list");
    for (const c of changes) {
      ul.append(el("li", c.weakens ? "weakens" : "", c.message + (c.weakens ? " — removes or loosens a check" : "")));
    }
    card.append(ul);
  }
  const u = rev.usage;
  if (u) {
    const line = el("p", "usage");
    const status = el("span", "");
    const again = u.reused && !approvedNow
      ? () => reviseTest(rev.result, rev.feedback, status, [], true) : null;
    line.append(el("span", "", "Model call (revision): "), ...usageNodes(u, { askAgain: again }), el("span", "", " "), status);
    card.append(line);
  }

  const status = el("p", "");
  if (approvedNow && rev.code) {
    const ready = rev.code.code.ready;
    const calls = rev.code.calls.map((c) => `${c.purpose === "code_fix" ? "fix" : "code"} ${c.response_time_s ?? "?"}s`).join(", ");
    card.append(el("p", ready ? "ok-note" : "error",
      ready
        ? `Plan v${v.version} approved and the code generated again (model: ${calls}). All checks passed. Next: Approve and rerun on the left; ${rev.caseId}'s test is ticked.`
        : `Plan v${v.version} approved, but the new code has ${rev.code.code.summary.errors} error(s). Review it in the Code tab.`));
    return;
  }
  if (!s.can_approve) {
    card.append(el("p", "error",
      `The revised plan has ${s.errors} error(s) and ${s.to_confirm} item(s) to answer or confirm ` +
      "(for example a guessed value). Open the Plan tab to fix or confirm them, then approve there."));
    const open = el("button", "secondary small", "Open the Plan tab");
    open.type = "button";
    open.addEventListener("click", () => showStage("plan"));
    card.append(open);
    return;
  }
  const ack = el("label", "ack");
  const box = document.createElement("input");
  box.type = "checkbox";
  ack.append(box, document.createTextNode(" I confirm these changes to the test"));
  const approve = el("button", "primary", "Approve revision (G1) and generate the code");
  approve.type = "button";
  approve.disabled = changes.length > 0;
  box.addEventListener("change", () => { approve.disabled = !box.checked; });
  approve.addEventListener("click", () => approveRevision(approve, status));
  if (changes.length) card.append(ack);
  card.append(approve, status);
}

// ---------- events ----------

$("run-btn").addEventListener("click", () => startRun());
