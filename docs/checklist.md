# Project checklist

Progress against the course brief (Phase 1 and Phase 2), so anyone on the team can see what is done and where to pick up. Update it at the end of every step.

**Last updated:** 2026-12-14, after the gap fixes (script-driven buttons, more actions and checks, waits).

## Where to pick up

**Next:** [Step 7 — Rehearsal](#step-7--rehearsal-next).

Before starting Step 7:

1. Run `uv sync` and `uv run pytest`. It should end with **328 passed**. 13 tests start headless Chromium (on local pages and the practice site). They skip, rather than fail, when Chromium can't start, e.g. when Playwright wants a newer build than the one installed (`uv run playwright install chromium`).
2. **Restart the backend** after pulling Step 6: it creates the new `model_cache` table on start, and the session averages count from the start.
3. Step 6 was checked live on a copy of the team data ([phase2-step6-versioning.md §9](phase2-step6-versioning.md#9-tests)):
   - plan and page object History, diff and restore, including the Step 5 repair diff;
   - the usage bar and dialog;
   - a reused answer, and "Ask again (fresh call)".
4. **Changed in Step 6, worth knowing:**
   - **identical model requests are answered from a cache** (`model_cache` table), labelled REUSED, with an "Ask again (fresh call)" button. Endpoints that call the model take `?fresh=true`;
   - code is **stale only if the approved test cases changed**, not when only the approved version number changed (`_same_cases()` in `backend/main.py`);
   - every `model_calls.jsonl` line has `session` and `reused`; code calls have `tests_version`;
   - **frontend scripts share one global scope:** a top-level name must be unique across `frontend/*.js`. `tests/test_frontend.py` checks this; a clash broke the Run tab after Step 6 was built. The frontend is now served with `Cache-Control: no-cache`, but do one hard reload (Cmd+Shift+R) after pulling Step 6.
5. **Gaps on a real site:** a full run on automationexercise.com (2026-12-14) found what the assistant still needs for multi-page flows, hidden or href-less buttons, hover and upload actions, validation-message checks, test accounts and invented URL/title assertions: [automationexercise-gaps.md](automationexercise-gaps.md). Decide which of its P1 items go before the demo.
6. **Gap fixes (2026-12-14)**, see [phase2-gaps-inspector-and-plan-options.md](phase2-gaps-inspector-and-plan-options.md):
   - **What changed:**
     - the inspector finds buttons with no `href` or role (onclick, tabindex, pointer cursor) and marks hover-only copies as "inside a hidden area";
     - 13 actions (hover, upload, double-click, type, clear, focus, blur, …) and 25 checks (enabled, disabled, attribute, has class, browser validation message, exact URL and title, …);
     - "wait up to N s" on each expected result;
     - the code prompt lists only the forms in use.
   - **Worth knowing:**
     - a rescan of an older inspection lists the newly found clickable elements as **new**;
     - `to_have_text` now means "text is exactly";
     - an assertion keyword other than `timeout=` is an error.
7. **Open:** the Docker images weren't rebuilt and tried after Steps 4–6. The runner image needs `pytest-playwright`, and there is a `practice` service (`docker compose config` passes). Do this before the submission (Step 8) at the latest.

How we work on each step: write the plan → get approval → build → document it in `docs/phase2-stepN-*.md` → run the tests and a live check → update this checklist.

---

## Rules for the whole project

- [x] Local/free model only (`qwen2.5-coder:7b` on Ollama) — **done**
- [x] Model, configuration and resource limits documented — **done** (README, `architecture.md`)
- [x] Inspection results saved so later steps use what was actually observed — **done** (`data/inspections/`)
- [x] Browser runs in a separate runner process/container, not the core app — **done** (inspection only so far)
- [x] Generated code can't reach outside the page under test — **done** (Step 3 checks: allowed imports only, no `exec`/`eval`/`open`/`page.evaluate`/`.route`, URL must be the inspected page). The runner-side limits come in Step 4
- [x] Page content treated as data, not instructions — **done** (`textContent` in the UI, rule in every prompt)
- [x] Provider token counts used (from Ollama), not estimates — **done**
- [x] *Brief check:* missing token counts are labelled — **done** (Step 6: "not reported by Ollama" everywhere instead of "null"; nothing is estimated, and the live progress count is labelled as approximate)
- [ ] *Brief check:* **workflows across pages.** A plan is tied to one inspection, which is one page: the page object's `URL` must equal that page, and element checks may only use that page's elements. After an action that opens another page (e.g. login → dashboard), only the page checks (URL, title, page text) and `alert_text` can check the new page. Decide whether that is enough for the evaluation site, or whether a plan needs several inspections or page objects (decide before Step 4)
- [x] Assistant asks for clarification when the evidence is insufficient — **done** (Step 2: questions in the plan, answered or dismissed before approval)
- [x] Explicit approval before running tests (G2) and before applying maintenance changes (G3) — **done** (G1 Step 2, G2 Step 4, G3 Step 5)
- [x] Runner limited to the approved target URL, with controlled filesystem access and no free host commands — **done** (Step 4: page loads only to the target host, fresh temporary folder, minimal environment, `python -I`, timeout, code checks; local runs have no container wall, see Step 4 §11)
- [x] Model response time shown separately from browser/test time — **done** (Step 4: run summary shows test time; each model call shows its own time. Step 6: the usage bar shows model and browser averages apart)
- [x] Test intent can't be weakened silently — **done** (Step 3 intent check on code; Step 4 intent changes on plan approval need confirmation)
- [x] Reused results distinguished from fresh model calls — **done** (Step 6: identical requests are answered from a cache and labelled REUSED with the original call's time; results shown again after a reload are labelled STORED; averages count fresh calls only)
- [ ] Rate limits and resource constraints documented for Phase 2 workloads (Step 8)

## Phase 1 (10 pts) — submitted, positive feedback

- [x] Design document: components, data flow, approval points, validation, how later phases use the inspection data — **done**
- [x] Working page inspection: elements, labels, attributes, locators verified on the live page, visible browser — **done**
- [x] Basic human interaction: URL, goal, element selection — **done** (scope was later removed)
- [x] Feasibility evidence: grounded model call with model, tokens and response time — **done**
- [x] Submission: source code, setup, model config, demo, sample inspection, usage log — **done**

Since Phase 1:

- [x] Scope feature removed — **done**
- [x] Annotated page preview (numbered boxes, click to select, hover to find) — **done** (a candidate for the bonus)

## Phase 2 (20 pts)

**Collaborative test design (4)** — Step 2, **done**

- [x] Suggest test cases grounded in the inspected elements and the tester's requirements — **done**
- [x] Each case has actions and meaningful expected results — **done** (fixed actions and checks, each check maps to a Playwright `expect`; since the gap fixes 13 actions, 25 checks and a wait per expected result)
- [x] Observations kept separate from assumed business rules; the assistant asks when expected behaviour is unclear — **done** (`basis`: observed / requirement / assumption; questions; assumed rules must be confirmed)
- [x] Tester can edit, add and delete cases — **done** (structured editor)
- [x] Explicit approval of the test plan (G1) — **done** (only the newest valid version; any edit goes back to draft)

**Test implementation (4)** — Step 3, **done**

- [x] Generate executable Playwright tests using the Page Object Model — **done** (page object from the inspection in plain code; the model writes the tests; checked live with pytest-playwright)
- [x] Check the syntax before running — **done** (`ast.parse`, with line numbers, after every generation and save)
- [x] Check every locator against the observed elements, including uniqueness — **done** (each locator must equal an observed, unique one; unobserved locators are errors, position-based ones are warnings)
- [x] Tester can review (and edit) the code — **done** (CodeMirror editor with a plain fallback, problems with jump-to-line, locators table, every save checked)
- [x] Test intent kept: every approved step and expected result in the code with its approved value — **done** (Step 4 reuses this to stop weakened assertions)

**Execution and review (4)** — Step 4, **done**

- [x] Run approved tests in the isolated runner (G2) — **done**, **headless by decision**; screenshot and video of every test instead of a visible window. *Explain this at the demo: the brief says "visible browser".*
- [x] Show pass/fail, screenshots and failure details — **done** (plus a video per test, and blocked navigations)
- [x] Tester feedback → revised test → approved rerun — **done** (model revises the case from feedback + failure output → confirm changes → G1 → regenerate → G2 rerun of all or only the affected tests)
- [x] Real failures stay visible (no weakened assertions) — **done** ("Real bug in the page" marks a failure and keeps the test; run history keeps every failure; weakening needs explicit confirmation)
- [x] *Brief check:* feedback that changes an expected result is a plan change — **done**: a revision is a new plan version (intent changes listed and confirmed → G1 → regenerate), never a code-only edit
- [x] *Brief check:* the runner can run chosen tests — **done** (`tests` in `POST /api/plans/{id}/runs`, pytest node ids from `tests_by_case`)

**Assisted maintenance (4)** — Step 5

- [x] Rescan on request and compare with the stored inspection — **done** (Maintain tab → Rescan page; plain-code scoring, no model)
- [x] Flag changed, missing and new elements — **done** (unchanged / locator changed / ambiguous / missing / new, with before-and-after screenshots)
- [x] Propose locator repairs with evidence — **done** (score, what matched and what changed, for every candidate)
- [x] Ask for clarification on ambiguous matches — **done** ("Which element is … now?", candidates or "none of these"; G3 waits for the answer)
- [x] Apply approved repairs (G3) without changing test intent, then rerun the affected test — **done** (only locator lines change, in a `repair` page object version; plan and tests untouched; the Run tab opens with the affected tests ticked, G2)
- [x] *Brief check:* link the rescan to the plan and code — **done**: an applied rescan stores `id_map` (rescan element → plan element number); checks, generation and validation use the renumbered rescan. Original wording: Element ids are renumbered on every scan, and `code_check` checks locators against the plan's own `inspection_id`, so a repaired locator from the new scan would fail as "not observed". Decide how a repaired plan or page object points at the new inspection and how old element ids map to new ones, without changing the approved cases

**Versioning and visibility (2)** — Steps 1 and 6

- [x] Store versions of test cases and code — **done** (Step 1 storage; Step 2 saves every plan version; Step 3 saves every page object and test version, linked to its plan version)
- [x] Show the text difference between versions — **done** (Step 6: History panel in the Plan and Code tabs; coloured diff of any two versions; plan diffs also say what changes for the tests)
- [x] Restore an earlier version — **done** (Step 6: saved again as a new version; a restored plan needs G1, restored code is checked before it can run)
- [x] Per-call tokens and response time — **done** (Phase 1, Step 2 plan calls, Step 3 code calls including the fix attempt, Step 4 revisions)
- [x] Session or page-level average response time — **done** (Step 6: both, in the usage bar on every tab and the usage dialog, with every call listed)

**Integration and code defense (2)** — Step 8

- [ ] Reproducible setup and updated docs (architecture, resources, limitations)
- [ ] *Brief check:* `architecture.md` is still titled "Architecture (Phase 1)". The brief asks the final submission to explain the updated design (Phase 2 gates, runner isolation, storage, what changed after the Week 9 feedback)
- [ ] Full demo, and be able to explain the assistant code and the generated tests

**Phase 2 submission**

- [ ] Source code, setup, model/resource config
- [ ] Architecture and limitations
- [ ] Approved test cases and generated code
- [ ] Run evidence and model usage logs. *Brief check:* the hardware is only in `architecture.md`, not stored with each call in `model_calls.jsonl`. Add it to the log or to the export, so the usage evidence names its hardware
- [ ] Demo video: the required sequence, plus an ambiguous change, a version diff and a restore

**Bonus (up to 1)**

- [ ] Explain and demo the creative extra (the annotated preview is a candidate; Step 2 reuses it to highlight each step's element)

---

## Phase 2 step plan

| Step | What | State | Docs |
|---|---|---|---|
| 1 | Storage (SQLite plans, versions, runs) and the stage bar | **Done** | [phase2-step1-storage.md](phase2-step1-storage.md) |
| 2 | Collaborative test design, gate G1 | **Done** | [phase2-step2-test-design.md](phase2-step2-test-design.md) |
| 3 | POM code generation and review | **Done** | [phase2-step3-code-generation.md](phase2-step3-code-generation.md) |
| 4 | Execution and review (G2), runner isolation | **Done** | [phase2-step4-execution.md](phase2-step4-execution.md) |
| 5 | Maintenance: rescan, compare, repairs (G3), practice site | **Done** | [phase2-step5-maintenance.md](phase2-step5-maintenance.md) |
| 6 | Versioning UI (history, diff, restore), timing averages, model-call cache | **Done** | [phase2-step6-versioning.md](phase2-step6-versioning.md) |
| — | Gap fixes from the automationexercise.com run: script-driven buttons, 13 actions, 25 checks, waits | **Done** | [phase2-gaps-inspector-and-plan-options.md](phase2-gaps-inspector-and-plan-options.md) |
| 7 | Rehearse the demo on the practice site (site built in Step 5) | **Next** | — |
| 8 | Docs, exports and submission | To do | — |

### Step 3 — POM code generation and review (done)

Built as planned: page object from the inspection in plain code; the model writes the tests; strict checks; one fix attempt; CodeMirror with a plain fallback; unobserved locators are errors. See [phase2-step3-code-generation.md](phase2-step3-code-generation.md). G2 moved to Step 4 as **Approve and run**.

### Step 4 — Execution and review (done)

Built as planned, headless (decision), with a video per test (added on request). The feedback revision works on the plan case, then the code is regenerated. The "Recent inspections" list was added. See [phase2-step4-execution.md](phase2-step4-execution.md).

### Step 5 — Maintenance (G3) (done)

Built as planned: plain-code matching with evidence, ambiguity asks the tester, G3 changes only locator lines, and the affected tests rerun through G2. The practice site was built now instead of in Step 7. A used element that is missing stays in the current inspection, so only its own tests fail. The live check also made extra assertions errors and moved test docstrings into plain code. See [phase2-step5-maintenance.md](phase2-step5-maintenance.md).

### Step 6 — Versioning and visibility (done)

Built as planned: a History panel in the Plan and Code tabs (any two versions, a coloured diff, a plain-language summary for plans, Restore as a new version), page and session averages in a usage bar with a details dialog, model time apart from browser time, and "not reported by Ollama" instead of "null". **Changed from the recommendation:** identical model requests are answered from a cache (labelled REUSED, with "Ask again (fresh call)"). The live check also changed when code counts as stale: only when the approved cases differ. See [phase2-step6-versioning.md](phase2-step6-versioning.md).

### Step 7 — Rehearsal (next)

- The practice site exists (Step 5, `practice/`): v1, and v2 with a renamed label/id, a "Sign in" name moved to a header button (the ambiguous case), a removed checkbox and a new link. Script and record the demo once, including a version diff and a restore (Step 6).

### Step 8 — Docs and submission

- Update `architecture.md` (approval gates, runner isolation, storage, limitations) and the README; bonus write-up; export approved plans, generated code, run evidence and `model_calls.jsonl`.
- *Brief check:* retitle `architecture.md` for Phase 2 and say what changed since Week 9; document rate limits; make sure the usage evidence names the hardware.
