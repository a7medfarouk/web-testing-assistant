# Project checklist

Progress against the course brief (Phase 1 and Phase 2), so anyone on the team can see what is done and where to pick up. Update it at the end of every step.

**Last updated:** 2026-12-13, after merging the brief check into Phase 2 Step 4 (execution and review, G2).

## Where to pick up

**Next:** [Step 5 — Maintenance (G3)](#step-5--maintenance-g3-next).

Before starting Step 5:

1. Run `uv sync` and `uv run pytest`. It should end with **208 passed**. 6 tests start headless Chromium on a local page; they skip if Playwright's Chromium isn't installed (`uv run playwright install chromium`).
2. Step 4 was checked live with `qwen2.5-coder:7b` on an Apple M1 Pro, following the brief's demo sequence:
   1. run, with a test failing on a wrong requirement;
   2. feedback, then a model revision (15 s);
   3. confirm the changes, approve (G1) and regenerate;
   4. rerun only that test, and it passed.
   Results and what the live check changed: [phase2-step4-execution.md §10](phase2-step4-execution.md#10-tests).
3. Read [phase2-step4-execution.md §12](phase2-step4-execution.md#12-how-step-5-uses-this) for what Step 5 can reuse:
   - a repair is a new `page_object` version with source `repair`;
   - selected reruns already work;
   - `intent_changes` must stay empty for a locator-only repair.
4. **Open:** the Docker images weren't rebuilt and tried after Step 4, and the runner image now needs `pytest-playwright`. Do this before the submission (Step 8) at the latest.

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
- [ ] *Brief check:* missing token counts are labelled. Ollama leaves out `prompt_eval_count` when it reuses a cached prompt, so `prompt_tokens` can be `None`, and the UI then prints "Prompt tokens: null" (`app.js`, `plan.js`, `code.js`). Show "not reported by Ollama" instead, and never show an unlabelled estimate. The brief asks to "clearly label any estimates" (small fix, any step; Step 6 at the latest)
- [ ] *Brief check:* **workflows across pages.** A plan is tied to one inspection, which is one page: the page object's `URL` must equal that page, and element checks may only use that page's elements. After an action that opens another page (e.g. login → dashboard), only `url_contains`, `title_contains`, `page_text` and `alert_text` can check the new page. Decide whether that is enough for the evaluation site, or whether a plan needs several inspections or page objects (decide before Step 4)
- [x] Assistant asks for clarification when the evidence is insufficient — **done** (Step 2: questions in the plan, answered or dismissed before approval)
- [ ] Explicit approval before running tests (G2) and before applying maintenance changes (G3). *G1 and G2 are done; G3 is Step 5.*
- [x] Runner limited to the approved target URL, with controlled filesystem access and no free host commands — **done** (Step 4: page loads only to the target host, fresh temporary folder, minimal environment, `python -I`, timeout, code checks; local runs have no container wall, see Step 4 §11)
- [x] Model response time shown separately from browser/test time — **done** (Step 4: run summary shows test time; each model call shows its own time). *Averages are Step 6.*
- [x] Test intent can't be weakened silently — **done** (Step 3 intent check on code; Step 4 intent changes on plan approval need confirmation)
- [ ] Reused results distinguished from fresh model calls (Step 6)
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
- [x] Each case has actions and meaningful expected results — **done** (fixed actions and checks, each check maps to a Playwright `expect`)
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

- [ ] Rescan on request and compare with the stored inspection
- [ ] Flag changed, missing and new elements
- [ ] Propose locator repairs with evidence
- [ ] Ask for clarification on ambiguous matches
- [ ] Apply approved repairs (G3) without changing test intent, then rerun the affected test
- [ ] *Brief check:* link the rescan to the plan and code. Element ids are renumbered on every scan, and `code_check` checks locators against the plan's own `inspection_id`, so a repaired locator from the new scan would fail as "not observed". Decide how a repaired plan or page object points at the new inspection and how old element ids map to new ones, without changing the approved cases

**Versioning and visibility (2)** — Steps 1 and 6

- [x] Store versions of test cases and code — **done** (Step 1 storage; Step 2 saves every plan version; Step 3 saves every page object and test version, linked to its plan version)
- [ ] Show the text difference between versions (*API done in Step 1, UI in Step 6*)
- [ ] Restore an earlier version (*API done in Step 1, UI in Step 6*)
- [x] Per-call tokens and response time — **done** (Phase 1, Step 2 plan calls, Step 3 code calls including the fix attempt, Step 4 revisions)
- [ ] Session or page-level average response time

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
| 5 | Maintenance: rescan, compare, repairs (G3) | **Next** | — |
| 6 | Versioning UI (history, diff, restore) and timing averages | To do | — |
| 7 | Rehearse with a two-version practice site | To do | — |
| 8 | Docs, exports and submission | To do | — |

### Step 3 — POM code generation and review (done)

Built as planned: page object from the inspection in plain code; the model writes the tests; strict checks; one fix attempt; CodeMirror with a plain fallback; unobserved locators are errors. See [phase2-step3-code-generation.md](phase2-step3-code-generation.md). G2 moved to Step 4 as **Approve and run**.

### Step 4 — Execution and review (done)

Built as planned, headless (decision), with a video per test (added on request). The feedback revision works on the plan case, then the code is regenerated. The "Recent inspections" list was added. See [phase2-step4-execution.md](phase2-step4-execution.md).

### Step 5 — Maintenance (G3) (next)

- **Rescan** makes a new inspection; plain-code matching (id, name, label, text, role, placeholder, tag, position) sorts elements into unchanged, locator changed, missing and new.
- For each broken locator: propose the best candidate with evidence. If the top two score about the same, mark it **ambiguous** and ask the tester.
- **Approve repair** changes only that locator in the page object (new `repair` version), then reruns the affected tests. Old and new annotated screenshots side by side.
- The code checks must verify locators against the **new** inspection after a rescan (today they use the plan's inspection). The intent changes for a repair must be empty.
- Rerun only the affected tests with `POST /api/plans/{id}/runs` and `tests` (built in Step 4).
- *Brief check:* the code checks verify locators against the plan's inspection. A repair has to make them check against the rescan, and map old element ids to new ones, or every repaired locator fails as "not observed".

### Step 6 — Versioning UI and timing

- Versions panel per plan and code file: diff any two versions, **Restore** (saves the old content as a new version).
- Session and page averages of model response time; model time and test time shown apart; a "reused" label for stored results.

### Step 7 — Rehearsal

- A tiny two-version practice site: v1 (login form + one page), v2 with a renamed id, two similar buttons (the ambiguous case) and a removed element. Script and record the demo once.

### Step 8 — Docs and submission

- Update `architecture.md` (approval gates, runner isolation, storage, limitations) and the README; bonus write-up; export approved plans, generated code, run evidence and `model_calls.jsonl`.
- *Brief check:* retitle `architecture.md` for Phase 2 and say what changed since Week 9; document rate limits; make sure the usage evidence names the hardware.
