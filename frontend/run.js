// Run tab (Phase 2, Step 4): approve a run of the checked code (G2), see each test's
// result with its failure screenshot, give feedback, let the model revise one test, see
// the diff, and approve a rerun of just that test.
// Uses $, el, showStage, withModelProgress, setWorking (app.js), api, planUI (plan.js),
// codeUI, openCode, showCodeFile, anyDirty (code.js).

const runUI = {
  planId: null,
  plan: null, // GET /api/plans/{id}: status, approved_version, code (checks), latest
  runs: [], // newest first, without per-test results
  run: null, // the run on screen, with results
  busy: false,
  revisions: {}, // case id -> the last revision answer for it (decision, reason, diff, ...)
};

const OUTCOME_LABELS = { passed: "Passed", failed: "Failed", error: "Error", skipped: "Skipped" };

// ---------- stage button ----------

function updateRunStage(plan, code) {
  const btn = document.querySelector('.stage[data-stage="run"]');
  const open = Boolean(plan && code);
  btn.disabled = !open;
  btn.title = open ? "Approve a run of the tests and see the results" : "Generate code that passes the checks first";
}

// ---------- loading ----------

async function openRun() {
  const planId = planUI.plan?.id;
  if (!planId) return;
  if (runUI.planId !== planId) {
    Object.assign(runUI, { planId, run: null, runs: [], revisions: {} });
  }
  await loadRunPlan();
  await loadRuns(runUI.run?.id ?? null);
}

async function loadRunPlan() {
  runUI.plan = await api(`/api/plans/${runUI.planId}`);
  renderRunSetup();
}

async function loadRuns(showId) {
  runUI.runs = await api(`/api/plans/${runUI.planId}/runs`);
  renderRunHistory();
  const id = showId ?? runUI.runs[0]?.id;
  if (id) await showRun(id);
  else renderRun();
}

async function showRun(runId) {
  runUI.run = await api(`/api/runs/${runId}`);
  renderRunHistory();
  renderRunSetup(); // its browser mode comes from the run on screen
  renderRun();
}

// ---------- approve and run (G2) ----------

function runCases() {
  return Object.keys(runUI.plan?.code?.tests_by_case || {});
}

function caseTitle(caseId) {
  return planUI.draft?.cases?.find((c) => c.id === caseId)?.title || "";
}

function chosenCases() {
  return [...document.querySelectorAll("#run-case-list input:checked")].map((b) => b.value);
}

function setRunStatus(text, isError = false) {
  const node = $("run-status");
  node.classList.toggle("error", isError);
  node.textContent = text;
}

async function approveAndRun(cases) {
  const code = runUI.plan?.code;
  if (!code?.ready || runUI.busy) return;
  const all = cases.length === runCases().length;
  const what = all ? `all ${cases.length} test${cases.length === 1 ? "" : "s"}` : cases.join(", ");
  const target = state.data?.url || "the inspected page";
  if (!confirm(`Approve this run (G2)?\n\nRun ${what} from tests v${code.tests_version} and page object ` +
               `v${code.page_object_version} (plan v${code.plan_version}) against ${target}.`)) return;
  runUI.busy = true;
  renderRunSetup();
  const started = Date.now();
  const timer = setInterval(() => setRunStatus(
    `Running in the runner's browser... ${Math.round((Date.now() - started) / 1000)}s`), 500);
  setRunStatus("Running in the runner's browser... 0s");
  setWorking($("run-status"), true);
  $("run-status").title = "The runner is running the tests. Test time is measured by the runner.";
  try {
    const run = await api(`/api/plans/${runUI.planId}/runs`, {
      method: "POST",
      body: JSON.stringify({
        page_object_version: code.page_object_version,
        tests_version: code.tests_version,
        cases: all ? null : cases,
      }),
    });
    clearInterval(timer);
    setWorking($("run-status"), false);
    for (const c of cases) delete runUI.revisions[c]; // a new result replaces old feedback
    await loadRuns(run.id);
    const n = run.counts;
    setRunStatus(run.status === "error"
      ? "The run couldn't complete: " + (run.message || "unknown error")
      : `Run ${run.id} finished: ${n.passed} passed, ${n.failed} failed, ${n.error} error(s).`,
    run.status === "error");
  } catch (err) {
    clearInterval(timer);
    setWorking($("run-status"), false);
    setRunStatus("Error: " + err.message, true);
    await loadRunPlan().catch(() => {});
  } finally {
    runUI.busy = false;
    renderRunSetup();
    renderRun();
  }
}

// ---------- feedback and revision ----------

async function reviseTest(caseId, feedback, node) {
  if (!feedback.trim()) return;
  runUI.busy = true;
  renderRunSetup();
  const status = node.querySelector(".revise-status");
  setWorking(status, true);
  try {
    const answer = await withModelProgress((callId) => api(`/api/plans/${runUI.planId}/revise`, {
      method: "POST",
      headers: { "X-Call-Id": callId },
      body: JSON.stringify({ case_id: caseId, feedback, run_id: runUI.run?.id ?? null }),
    }), (text) => { status.textContent = text; });
    setWorking(status, false);
    runUI.revisions[caseId] = { ...answer, feedback };
    if (answer.tests) {
      await loadRunPlan();
      if (codeUI.planId === runUI.planId && !anyDirty()) codeUI.planId = null; // Code tab reloads
    }
  } catch (err) {
    setWorking(status, false);
    runUI.revisions[caseId] = { decision: "error", reason: err.message, feedback };
  } finally {
    runUI.busy = false;
    renderRunSetup();
    renderRun();
  }
}

async function restoreTests(version, caseId) {
  try {
    await api(`/api/plans/${runUI.planId}/versions/tests/${version}/restore`, { method: "POST" });
    runUI.revisions[caseId] = { decision: "restored", reason: `Tests version ${version} is the newest version again.` };
    await loadRunPlan();
    if (codeUI.planId === runUI.planId && !anyDirty()) codeUI.planId = null;
  } catch (err) {
    setRunStatus("Error: " + err.message, true);
  }
  renderRun();
}

async function goToTestLine(line) {
  showStage("code");
  await openCode();
  showCodeFile("tests", line);
}

// ---------- rendering: the setup card ----------

function renderRunSetup() {
  const plan = runUI.plan;
  const code = plan?.code;
  const what = $("run-what");
  if (!code) {
    what.textContent = "No code yet: generate it in the Code tab.";
  } else {
    const mode = runUI.run?.headless === true ? "headless (no window)" : "the runner's browser";
    what.textContent = `Plan v${code.plan_version} · page object v${code.page_object_version} · ` +
      `tests v${code.tests_version} · against ${state.data?.url || "the inspected page"} · in ${mode}. ` +
      "Pages on other hosts are blocked during the run.";
  }

  const blocked = $("run-blocked");
  const reasons = [];
  if (code && code.stale) reasons.push("The code is out of date: the plan changed after it was generated. Generate it again in the Code tab.");
  else if (code && !code.ready) reasons.push(`The code has ${code.summary.errors} error(s). Fix them in the Code tab first.`);
  if (codeUI.planId === runUI.planId && anyDirty()) reasons.push("The Code tab has unsaved edits. They are not part of a run until you save them.");
  blocked.hidden = reasons.length === 0;
  blocked.textContent = reasons.join(" ");

  const cases = runCases();
  const list = $("run-case-list");
  // Keep the tester's ticks across re-renders; a case that wasn't listed before starts ticked.
  const ticked = new Set(chosenCases());
  const listed = new Set([...list.querySelectorAll("input")].map((b) => b.value));
  $("run-cases").hidden = cases.length === 0;
  list.replaceChildren(...cases.map((c) => {
    const label = el("label", "run-case");
    const box = document.createElement("input");
    box.type = "checkbox";
    box.value = c;
    box.checked = !listed.has(c) || ticked.has(c);
    box.addEventListener("change", renderRunButton);
    label.append(box, el("b", "", c), el("span", "muted", " " + caseTitle(c)));
    return label;
  }));
  renderRunButton();
}

function renderRunButton() {
  const code = runUI.plan?.code;
  const chosen = chosenCases();
  const btn = $("run-btn");
  btn.disabled = runUI.busy || !code?.ready || chosen.length === 0;
  btn.textContent = chosen.length && chosen.length < runCases().length
    ? `Approve and run ${chosen.length} test${chosen.length === 1 ? "" : "s"} (G2)`
    : "Approve and run (G2)";
}

// ---------- rendering: history ----------

function renderRunHistory() {
  const list = $("run-history");
  $("run-history-empty").hidden = runUI.runs.length > 0;
  list.replaceChildren(...runUI.runs.map((r) => {
    const li = document.createElement("li");
    const btn = el("button", "run-item");
    btn.type = "button";
    if (runUI.run?.id === r.id) btn.classList.add("current");
    const verdict = r.status === "error" ? "error" : r.failed || r.errors ? "failed" : "passed";
    const label = r.status === "error" ? "Couldn't run"
      : `${r.passed}/${r.total} passed`;
    btn.append(
      el("span", "run-dot " + verdict, ""),
      el("span", "", `Run ${r.id} · ${label}`),
      el("span", "muted", ` tests v${r.tests_version}` + (r.selection ? ` · ${r.selection.join(", ")}` : "") +
        (r.duration_s != null ? ` · ${r.duration_s}s` : ""))
    );
    btn.addEventListener("click", () => showRun(r.id));
    li.append(btn);
    return li;
  }));
}

// ---------- rendering: one run ----------

function renderRun() {
  const run = runUI.run;
  $("run-empty").hidden = Boolean(run);
  $("run-body").hidden = !run;
  if (!run) return;

  $("run-title").textContent = `Run ${run.id}` + (run.selection ? ` · only ${run.selection.join(", ")}` : " · all tests");
  const when = run.finished_at ? new Date(run.finished_at).toLocaleString() : "";
  $("run-meta").textContent = [
    `Test time (browser): ${run.duration_s ?? "?"}s`,
    `plan v${run.plan_version ?? "?"} · page object v${run.page_object_version} · tests v${run.tests_version}`,
    run.headless == null ? null : run.headless ? "headless" : "visible browser",
    run.browser,
    when,
  ].filter(Boolean).join(" · ");
  $("run-passed").textContent = run.counts.passed;
  $("run-failed").textContent = run.counts.failed;
  $("run-errors").textContent = run.counts.error;

  const message = $("run-message");
  message.hidden = !run.message;
  message.textContent = run.message ? "The run couldn't complete: " + run.message : "";

  $("run-results").replaceChildren(...run.results.map(renderResult));
  renderNetwork(run.network);
  $("run-output").textContent = run.output || "(no output)";
}

function renderResult(r) {
  const card = el("section", "card run-result " + r.outcome);
  const head = el("div", "run-result-head");
  head.append(
    el("span", "outcome " + r.outcome, OUTCOME_LABELS[r.outcome] || r.outcome),
    el("b", "", r.case_id || ""),
    el("span", "", " " + caseTitle(r.case_id)),
    el("span", "muted mono", " " + r.test_name),
    el("span", "muted run-time", r.duration_s != null ? `${r.duration_s}s` : "")
  );
  card.append(head);

  if (r.message) {
    card.append(el("pre", "run-message", r.message));
  }
  if (r.line) {
    const newest = runUI.plan?.code?.tests_version;
    const version = runUI.run.tests_version;
    const go = el("button", "link", `Show line ${r.line} in the test file` +
      (newest && newest !== version ? ` (the run used tests v${version}; the Code tab shows v${newest})` : ""));
    go.type = "button";
    go.addEventListener("click", () => goToTestLine(r.line));
    card.append(go);
  }
  if (r.screenshot_url) {
    const link = document.createElement("a");
    link.href = r.screenshot_url;
    link.target = "_blank";
    link.rel = "noopener";
    link.className = "run-shot";
    link.title = "Open the full screenshot";
    const img = document.createElement("img");
    img.src = r.screenshot_url;
    img.alt = `Screenshot when ${r.test_name} failed`;
    img.loading = "lazy";
    link.append(img);
    card.append(el("div", "helper", "Screenshot when the test failed:"), link);
  }
  if (r.case_id) card.append(renderFeedback(r));
  return card;
}

function renderFeedback(r) {
  const box = el("div", "feedback");
  const id = `feedback-${r.case_id}`;
  const label = el("label", "", "Feedback on this test");
  label.htmlFor = id;
  const area = document.createElement("textarea");
  area.id = id;
  area.rows = 2;
  area.placeholder = r.outcome === "passed"
    ? "e.g. Also wait for the alert before checking the field"
    : "e.g. The alert appears after a short delay, wait for it";
  const revision = runUI.revisions[r.case_id];
  area.value = revision?.feedback || "";
  const btn = el("button", "secondary", "Revise test");
  btn.type = "button";
  btn.disabled = runUI.busy;
  btn.title = "The model revises only this test. Changes to what the case expects go back to the Plan tab.";
  btn.addEventListener("click", () => reviseTest(r.case_id, area.value, box));
  box.append(label, area, btn, el("p", "revise-status", ""));
  if (revision) box.append(renderRevision(r.case_id, revision));
  return box;
}

function renderRevision(caseId, rev) {
  const out = el("div", "revision " + rev.decision);
  const code = runUI.plan?.code;
  if (rev.decision === "revise") {
    const s = rev.code?.summary || { errors: 0, warnings: 0 };
    const ok = rev.code?.ready;
    out.append(el("p", "", `Revised: tests v${rev.previous_version} → v${rev.tests.version}. ${rev.reason || ""}`));
    out.append(renderDiff(rev.diff));
    if (ok) {
      const rerun = el("button", "primary", `Approve and rerun ${caseId} (G2)`);
      rerun.type = "button";
      rerun.disabled = runUI.busy || !code?.ready || code.tests_version !== rev.tests.version;
      rerun.addEventListener("click", () => approveAndRun([caseId]));
      out.append(el("p", "ok", "The revision passed every check."), rerun);
    } else {
      out.append(el("p", "error",
        `The revision failed the checks (${s.errors} error(s)), so it can't run. ` +
        "A revision may not change or weaken what the approved case does or expects."));
      const errors = (rev.code?.problems || []).filter((p) => p.level === "error").slice(0, 5);
      if (errors.length) {
        const ul = el("ul", "problems", "");
        ul.replaceChildren(...errors.map((p) => el("li", "error", p.message)));
        out.append(ul);
      }
      const back = el("button", "secondary", `Keep tests v${rev.previous_version} (restore it)`);
      back.type = "button";
      back.addEventListener("click", () => restoreTests(rev.previous_version, caseId));
      const plan = el("button", "link", "Change the plan instead");
      plan.type = "button";
      plan.title = "If the expected behaviour itself is wrong: edit the case, approve it (G1), generate the code again";
      plan.addEventListener("click", () => showStage("plan"));
      out.append(back, plan);
    }
  } else if (rev.decision === "plan_change") {
    out.append(el("p", "", "This feedback changes what the approved case does or expects, so the plan has to change, not just the code."));
    if (rev.reason) out.append(el("p", "muted", "Model: " + rev.reason));
    const go = el("button", "secondary", "Change the plan");
    go.type = "button";
    go.title = "Edit the case, approve the new plan version (G1), then generate the code again";
    go.addEventListener("click", () => showStage("plan"));
    out.append(go);
  } else if (rev.decision === "no_change") {
    out.append(el("p", "", "The model kept the test: it already matches the approved case, so the failure shows how the page really behaves."));
    if (rev.reason) out.append(el("p", "muted", "Model: " + rev.reason));
  } else if (rev.decision === "unchanged") {
    out.append(el("p", "", "The model returned the same test, so nothing was saved."));
    if (rev.reason) out.append(el("p", "muted", "Model: " + rev.reason));
  } else if (rev.decision === "restored") {
    out.append(el("p", "ok", rev.reason));
  } else {
    out.append(el("p", "error", "Error: " + rev.reason));
  }
  if (rev.usage) {
    const u = rev.usage;
    out.append(el("p", "usage",
      `Model: ${u.model} · Prompt tokens: ${u.prompt_tokens ?? "not reported by Ollama"} · ` +
      `Output tokens: ${u.output_tokens} · Response time (model): ${u.response_time_s}s`));
  }
  return out;
}

function renderDiff(text) {
  const pre = el("pre", "diff");
  for (const line of (text || "").split("\n")) {
    const cls = line.startsWith("+++") || line.startsWith("---") ? "diff-file"
      : line.startsWith("@@") ? "diff-hunk"
      : line.startsWith("+") ? "diff-add"
      : line.startsWith("-") ? "diff-del" : "";
    pre.append(el("span", cls, line + "\n"));
  }
  return pre;
}

function renderNetwork(network) {
  const node = $("run-network");
  const blocked = network?.blocked || [];
  const hosts = network?.other_hosts || [];
  const parts = [
    el("p", "helper", "Navigations to another host than the inspected page are blocked. " +
      "Scripts, styles and images the page itself loads from other hosts are allowed and listed here."),
    el("p", "", blocked.length ? `Blocked navigations (${blocked.length}):` : "Blocked navigations: none."),
  ];
  if (blocked.length) {
    const ul = el("ul", "mono", "");
    ul.replaceChildren(...blocked.map((u) => el("li", "", u)));
    parts.push(ul);
  }
  parts.push(el("p", "", hosts.length ? `Other hosts the page loaded resources from: ${hosts.join(", ")}`
    : "Other hosts the page loaded resources from: none."));
  node.replaceChildren(...parts);
}

// ---------- events ----------

$("run-btn").addEventListener("click", () => approveAndRun(chosenCases()));
