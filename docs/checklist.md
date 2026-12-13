# Project checklist

Progress against the course brief (Phase 1 and Phase 2), so anyone on the team can see what is done and where to pick up. Update it at the end of every step.

**Last updated:** 2026-12-13, after checking the code against the course brief (`GenAI_Fall26_project.pdf`) and adding the gaps it found (marked *brief check*).

## Where to pick up

**Next:** [Step 4 — Execution and review (G2)](#step-4--execution-and-review-next).

Before starting Step 4:

1. Run `uv sync` and `uv run pytest`. It should end with **155 passed**.
2. Step 3 was checked live with `qwen2.5-coder:7b` on an Apple M1 Pro: 5–16 s per generation, and in 5 of 6 runs the code passed the checks first time. The generated files were run by hand with pytest-playwright in a visible browser: 3 of 3 and 1 of 1 tests passed. One run failed on a wrong requirement, which is a real failure and stayed visible. Results: [phase2-step3-code-generation.md §10](phase2-step3-code-generation.md#10-tests).
3. Read [phase2-step3-code-generation.md §12](phase2-step3-code-generation.md#12-how-step-4-uses-this) for what Step 4 must respect:
   - run only code with `code.ready`;
   - check it again on the server before the run;
   - record the exact code versions in `runs`;
   - write the page object as `<module>.py` next to the tests;
   - allow only the target URL's host.
4. Known gap: after a browser reload the UI can't reopen an earlier inspection, so the Plan and Code tabs need a fresh inspection in that page session. Consider a small "previous inspections" list early in Step 4: it makes reruns much easier to demo.
5. *Brief check:* decide how far tests can go across pages before you design Step 4 (see "Workflows across pages" under [Rules for the whole project](#rules-for-the-whole-project)). The brief says the evaluation site has "a limited set of pages and workflows".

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

**Test implementation (4)** — Step 3, **done**

- [x] Generate executable Playwright tests using the Page Object Model — **done** (page object from the inspection in plain code; the model writes the tests; checked live with pytest-playwright)
- [x] Check the syntax before running — **done** (`ast.parse`, with line numbers, after every generation and save)
- [x] Check every locator against the observed elements, including uniqueness — **done** (each locator must equal an observed, unique one; unobserved locators are errors, position-based ones are warnings)
- [x] Tester can review (and edit) the code — **done** (CodeMirror editor with a plain fallback, problems with jump-to-line, locators table, every save checked)
- [x] Test intent kept: every approved step and expected result in the code with its approved value — **done** (Step 4 reuses this to stop weakened assertions)

**Execution and review (4)** — Step 4

- [ ] Run approved tests in the isolated runner with a visible browser (G2). *Brief check:* the Docker runner is headless (`RUNNER_HEADLESS=true`), so demo the runs in local mode, or document the limit
- [ ] Show pass/fail, screenshots and failure details
- [ ] Tester feedback → revised test → approved rerun
- [ ] *Brief check:* feedback that changes an expected result is a plan change. It goes back through G1 (new plan version → approve → regenerate), not a code-only edit, which the intent check would reject anyway. Only feedback that keeps the intent goes straight to a test revision and rerun
- [ ] *Brief check:* the runner can run a chosen test (a pytest node id per case, from `tests_by_case`), so Step 5 can "rerun the affected test" alone
- [ ] Real failures stay visible (no weakened assertions). *The intent check from Step 3 already blocks weakened, reversed or removed assertions.*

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
- [x] Per-call tokens and response time — **done** (Phase 1, Step 2 plan calls, Step 3 code calls, including the fix attempt)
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
| 4 | Execution and review (G2), runner isolation | **Next** | — |
| 5 | Maintenance: rescan, compare, repairs (G3) | To do | — |
| 6 | Versioning UI (history, diff, restore) and timing averages | To do | — |
| 7 | Rehearse with a two-version practice site | To do | — |
| 8 | Docs, exports and submission | To do | — |

### Step 3 — POM code generation and review (done)

Built as planned: page object from the inspection in plain code; the model writes the tests; strict checks; one fix attempt; CodeMirror with a plain fallback; unobserved locators are errors. See [phase2-step3-code-generation.md](phase2-step3-code-generation.md). G2 moved to Step 4 as **Approve and run**.

### Step 4 — Execution and review (next)

- **Approve and run (G2):** only when `code.ready`. Check again on the server, then create a `runs` row with the exact `page_object_version` and `tests_version`.
- Runner endpoint `POST /run`: writes the approved code to a temporary folder (page object as `<module>.py`, tests as `test_<name>.py`), runs `pytest` with pytest-playwright (headed locally), with a timeout.
- Isolation: Playwright blocks requests to any domain other than the approved target; limited environment variables; no shell access.
- Per test: pass/fail, error message, screenshot on failure, run time (stored in `runs` / `run_results`).
- Feedback: the model revises a test into a new code version, the tester sees the diff and approves the rerun. A revision that removes or loosens an assertion is flagged and needs explicit approval.
- *Brief check:* feedback that changes an expected result goes back to the Plan tab (G1), not to a code revision.
- *Brief check:* `POST /run` takes an optional list of tests (pytest node ids), so one test can be rerun after a repair.
- *Brief check:* run headed in local mode for the demo (Docker is headless). Show the test run time apart from the model response time.
- *Brief check:* decide on workflows across pages first (see [Rules for the whole project](#rules-for-the-whole-project)).

### Step 5 — Maintenance (G3)

- **Rescan** makes a new inspection; plain-code matching (id, name, label, text, role, placeholder, tag, position) sorts elements into unchanged, locator changed, missing and new.
- For each broken locator: propose the best candidate with evidence. If the top two score about the same, mark it **ambiguous** and ask the tester.
- **Approve repair** changes only that locator in the page object (new `repair` version), then reruns the affected tests. Old and new annotated screenshots side by side.
- *Brief check:* the code checks verify locators against the plan's inspection. A repair has to make them check against the rescan, and map old element ids to new ones, or every repaired locator fails as "not observed".

### Step 6 — Versioning UI and timing

- Versions panel per plan and code file: diff any two versions, **Restore** (saves the old content as a new version).
- Session and page averages of model response time; model time and test time shown apart; a "reused" label for stored results.

### Step 7 — Rehearsal

- A tiny two-version practice site: v1 (login form + one page), v2 with a renamed id, two similar buttons (the ambiguous case) and a removed element. Script and record the demo once.

### Step 8 — Docs and submission

- Update `architecture.md` (approval gates, runner isolation, storage, limitations) and the README; bonus write-up; export approved plans, generated code, run evidence and `model_calls.jsonl`.
- *Brief check:* retitle `architecture.md` for Phase 2 and say what changed since Week 9; document rate limits; make sure the usage evidence names the hardware.
