# Project checklist

Progress against the course brief (Phase 1 and Phase 2), so anyone on the team can see what is done and where to pick up. Update it at the end of every step.

**Last updated:** 2026-12-11, after Phase 2 Step 2 (collaborative test design, G1).

## Where to pick up

**Next:** [Step 3 — POM code generation and review](#step-3--pom-code-generation-and-review-next).

Before starting Step 3:

1. Run `uv sync` and `uv run pytest`. It should end with **77 passed**.
2. Step 2 was checked live with `qwen2.5:3b` and with the project's model `qwen2.5-coder:7b`, which took about 12–19 s per call on an Apple M1 Pro. Results: [phase2-step2-test-design.md §10](phase2-step2-test-design.md#10-tests).
3. Read [phase2-step2-test-design.md §12](phase2-step2-test-design.md#12-how-step-3-uses-this) for what Step 3 must respect: code only from an approved plan, locators from the saved inspection, and the check → `expect` mapping.

How we work on each step: write the plan → get approval → build → document it in `docs/phase2-stepN-*.md` → run the tests and a live check → update this checklist.

---

## Rules for the whole project

- [x] Local/free model only (`qwen2.5-coder:7b` on Ollama) — **done**
- [x] Model, configuration and resource limits documented — **done** (README, `architecture.md`)
- [x] Inspection results saved so later steps use what was actually observed — **done** (`data/inspections/`)
- [x] Browser runs in a separate runner process/container, not the core app — **done** (inspection only so far)
- [x] Page content treated as data, not instructions — **done** (`textContent` in the UI, rule in every prompt)
- [x] Provider token counts used (from Ollama), not estimates — **done**
- [x] Assistant asks for clarification when the evidence is insufficient — **done** (Step 2: questions in the plan, answered or dismissed before approval)
- [ ] Explicit approval before running tests (G2) and before applying maintenance changes (G3). *G1, approval of the test plan, is done.*
- [ ] Runner limited to the approved target URL, with controlled filesystem access and no free host commands (matters once tests run, Step 4)
- [ ] Model response time shown separately from browser/test time (Step 4/6)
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

**Test implementation (4)** — Step 3

- [ ] Generate executable Playwright tests using the Page Object Model
- [ ] Check the syntax before running
- [ ] Check every locator against the observed elements, including uniqueness
- [ ] Tester can review (and edit) the code

**Execution and review (4)** — Step 4

- [ ] Run approved tests in the isolated runner with a visible browser (G2)
- [ ] Show pass/fail, screenshots and failure details
- [ ] Tester feedback → revised test → approved rerun
- [ ] Real failures stay visible (no weakened assertions)

**Assisted maintenance (4)** — Step 5

- [ ] Rescan on request and compare with the stored inspection
- [ ] Flag changed, missing and new elements
- [ ] Propose locator repairs with evidence
- [ ] Ask for clarification on ambiguous matches
- [ ] Apply approved repairs (G3) without changing test intent, then rerun the affected test

**Versioning and visibility (2)** — Steps 1 and 6

- [x] Store versions of test cases and code — **done** (Step 1 storage; Step 2 saves every plan version)
- [ ] Show the text difference between versions (*API done in Step 1, UI in Step 6*)
- [ ] Restore an earlier version (*API done in Step 1, UI in Step 6*)
- [x] Per-call tokens and response time — **done** (Phase 1 and Step 2 plan calls)
- [ ] Session or page-level average response time

**Integration and code defense (2)** — Step 8

- [ ] Reproducible setup and updated docs (architecture, resources, limitations)
- [ ] Full demo, and be able to explain the assistant code and the generated tests

**Phase 2 submission**

- [ ] Source code, setup, model/resource config
- [ ] Architecture and limitations
- [ ] Approved test cases and generated code
- [ ] Run evidence and model usage logs
- [ ] Demo video: the required sequence, plus an ambiguous change, a version diff and a restore

**Bonus (up to 1)**

- [ ] Explain and demo the creative extra (the annotated preview is a candidate; Step 2 reuses it to highlight each step's element)

---

## Phase 2 step plan

| Step | What | State | Docs |
|---|---|---|---|
| 1 | Storage (SQLite plans, versions, runs) and the stage bar | **Done** | [phase2-step1-storage.md](phase2-step1-storage.md) |
| 2 | Collaborative test design, gate G1 | **Done** | [phase2-step2-test-design.md](phase2-step2-test-design.md) |
| 3 | POM code generation and review | **Next** | — |
| 4 | Execution and review (G2), runner isolation | To do | — |
| 5 | Maintenance: rescan, compare, repairs (G3) | To do | — |
| 6 | Versioning UI (history, diff, restore) and timing averages | To do | — |
| 7 | Rehearse with a two-version practice site | To do | — |
| 8 | Docs, exports and submission | To do | — |

### Step 3 — POM code generation and review (next)

- Generate the **page object class in plain code from the saved inspection**, not with the model, so its locators are correct by construction.
- The model only writes the pytest test functions, using the page object's methods and the approved cases.
- Validation: `ast.parse`; only allowed imports; tests only use page-object members; each locator is still unique.
- UI: a code viewer/editor for the page object and the tests. Saving makes a new version. **Approve for run** is gate G2.
- Only from a plan with `status == "approved"` and `approved_version` equal to the newest plan version.

### Step 4 — Execution and review

- Runner endpoint `POST /run`: writes the approved code to a temporary folder, runs `pytest` with pytest-playwright (headed locally), with a timeout.
- Isolation: Playwright blocks requests to any domain other than the approved target; limited environment variables; no shell access.
- Per test: pass/fail, error message, screenshot on failure, run time (stored in `runs` / `run_results`).
- Feedback: the model revises a test into a new code version, the tester sees the diff and approves the rerun. A revision that removes or loosens an assertion is flagged and needs explicit approval.

### Step 5 — Maintenance (G3)

- **Rescan** makes a new inspection; plain-code matching (id, name, label, text, role, placeholder, tag, position) sorts elements into unchanged, locator changed, missing and new.
- For each broken locator: propose the best candidate with evidence. If the top two score about the same, mark it **ambiguous** and ask the tester.
- **Approve repair** changes only that locator in the page object (new `repair` version), then reruns the affected tests. Old and new annotated screenshots side by side.

### Step 6 — Versioning UI and timing

- Versions panel per plan and code file: diff any two versions, **Restore** (saves the old content as a new version).
- Session and page averages of model response time; model time and test time shown apart; a "reused" label for stored results.

### Step 7 — Rehearsal

- A tiny two-version practice site: v1 (login form + one page), v2 with a renamed id, two similar buttons (the ambiguous case) and a removed element. Script and record the demo once.

### Step 8 — Docs and submission

- Update `architecture.md` (approval gates, runner isolation, storage, limitations) and the README; bonus write-up; export approved plans, generated code, run evidence and `model_calls.jsonl`.
