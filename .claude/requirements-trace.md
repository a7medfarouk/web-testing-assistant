# Requirements trace (course brief → code)

Source: `GenAI_Fall26_project.pdf` (4 pages). Checked against the code on 2026-12-13 at
commit `a0e3b85` (Phase 2 Step 3 done); updated the same day after Step 4 (execution, G2). The requirements are paraphrased here; the PDF is
authoritative. **Before planning or closing a step, re-read the rows for that step and
the "Gaps not on the checklist" section.**

Status: ✅ done · 🟡 partial · ❌ not started · ⚠ risk/design gap

## Grading

Phase 1 (Week 9, 10 pts, already submitted). Phase 2 (Week 13, 20 pts). Bonus: up to 1.
Grading looks at functional correctness, grounded outputs, useful human interaction,
maintainable code, and whether the team understands the code. **Speed, model size and
autonomy earn nothing extra.** Expect a code discussion at both submissions.

## General rules (whole project)

| Requirement | Status | Where / note |
|---|---|---|
| Tester can guide inspection, clarify expected behaviour, edit cases, review code, approve repairs | 🟡 | Inspect (goal + element selection), Plan (questions, editor), Code (editor). Approving repairs is Step 5 |
| Ask for clarification when the evidence is insufficient | 🟡 | Plan questions + `confirm`-level problems (`plan_design.validate_plan`). Ambiguous repairs come in Step 5 |
| Explicit approval before running tests (G2) | ✅ | Step 4: Run tab "Approve and run"; `POST /api/plans/{id}/runs` accepts only the newest, re-checked, current code versions |
| Explicit approval before applying maintenance changes (G3) | ❌ | Step 5 |
| Local/free model only, no paid APIs | ✅ | Ollama `qwen2.5-coder:7b` |
| Document model, configuration, hardware, practical resource limits | 🟡 | README + `architecture.md` "Resources and limits". Rate limits and Phase 2 workloads are still missing (Step 8) |
| Keep inspection results so later steps use what was observed | ✅ | `data/inspections/*.json`; plans reference `inspection_id` |
| Evaluation uses an instructor site **plus a modified version**, with a few pages and workflows | ⚠ | G-1 decided in Step 4 (one page per plan, same-host navigation allowed at run time). G-3 (rescan linkage) is still open for Step 5 |

## Phase 1 (submitted)

| Requirement | Status | Where |
|---|---|---|
| Component diagram + data flow (UI, model, storage, isolated runner); approval points, validation, later use of the inspection | ✅ | `architecture.md`, `web_assistant_architecture.png`. Title still says "Phase 1": it must describe the updated design by the final submission |
| URL in, **visible** browser, interactive elements, labels/attributes, candidate locators, structured findings linked to the page | ✅ | `runner/inspector.py`; `app.js` table + annotated screenshot + page link |
| Tester sets a goal and selects elements or refines scope | ✅ | Goal + element selection (the scope feature was removed; selection alone satisfies the "or") |
| One meaningful model call on inspection data; model/version, hardware, tokens, time | ✅ | `/api/summarize`; `model_calls.jsonl` (model, digest, tokens, time). Hardware is documented in `architecture.md` but not stored per call |
| Submit: design doc, code, setup, model config, no secrets, demo, sample inspection, usage evidence | ✅ | `.env` gitignored |

## Phase 2 (Week 13)

### Collaborative test design (4) — Step 2 ✅
| Requirement | Status | Where |
|---|---|---|
| Cases based on inspected elements **and** the tester's requirements | ✅ | `plan_design.build_messages`, `validate_plan` (element must exist and have a unique locator) |
| Actions and meaningful expected results | ✅ | `ACTIONS`, `CHECKS` → Playwright `expect` |
| Editing, clarification, explicit approval of the plan | ✅ | `plan.js` editor; questions; `POST /approve` (G1) |

### Test implementation (4) — Step 3 ✅
| Requirement | Status | Where |
|---|---|---|
| Executable Playwright tests using POM | ✅ | `codegen.build_page_object` + model-written tests |
| Validate syntax before running | ✅ | `code_check._parse` |
| Verify locators against observed elements before running | ✅ | `code_check.read_page_object` (observed + unique) |
| Code review | ✅ | `code.js` (CodeMirror, problems, locators table) |

### Execution and review (4) — Step 4 ✅
| Requirement | Status | Where |
|---|---|---|
| Run approved tests in an **isolated runner** with a **visible browser** | ✅ | `runner/executor.py` + `run_conftest.py` (own `page` fixture, no pytest-playwright). Visible in local mode; Docker is headless (documented). The live check ran headless; record the visible run with the demo |
| Show pass/fail, **screenshots**, failure details | ✅ | `frontend/run.js`: outcome, time, error, failing line, full-page screenshot (`data/runs/`), network evidence |
| Tester feedback → test revision → **approved rerun** | ✅ | `backend/revision.py`, `POST /api/plans/{id}/revise` → new checked tests version + diff → "Approve and rerun TCn" (G-4, G-5 handled) |

### Assisted maintenance (4) — Step 5 ❌
| Requirement | Status | Note |
|---|---|---|
| Rescan when the tester asks; compare the stored inspection with the modified page | ❌ | See gap G-3 |
| Flag changes; propose locator repairs **with evidence** | ❌ | |
| Apply approved repairs (G3) **without changing test intent** | ❌ | Reuse `check_intent`: a repair may only change page-object locators |
| Ask for clarification on ambiguous matches (clarification is a valid outcome) | ❌ | |
| Rerun the affected test | 🟡 | The runner can run one test since Step 4 (`cases`); Step 5 must call it after a repair |

### Versioning and visibility (2) — Steps 1 and 6
| Requirement | Status | Note |
|---|---|---|
| Store versions of test cases and code | ✅ | `artifact_versions` |
| Show text diffs | 🟡 | API `GET /diff` only, no UI |
| Restore an earlier version | 🟡 | API `POST .../restore` only, no UI |
| Token usage and response time for each call | ✅ | Shown on the Inspect, Plan and Code screens |
| **Average response time per session or per page** | ❌ | Step 6 |

### Integration and code defense (2) — Step 8 ❌
Reproducible setup; docs for architecture, resources and limitations; full demo; be able
to explain the assistant code **and** the generated tests.

### Required demo sequence (Phase 2)
1. Inspect → 2. review and approve cases ✅ → 3. review code ✅ → 4. approve execution ✅ → 5. inspect
results ✅ → 6. give feedback ✅ → 7. revise and rerun ✅ → 8. rescan the modified site ❌ → 9. find a
locator change ❌ → 10. approve a repair ❌ → 11. rerun the affected test 🟡 (runner ready, Step 5 wires it).
Also show: **an ambiguous change** where the assistant asks the tester ❌, **a diff between
versions** 🟡 (API only), **a restore** 🟡 (API only).

### Phase 2 submission
Source and setup; model/resource config; architecture and limitations; **approved test
cases and generated code** (export); **run evidence** and model usage logs; a short
end-to-end demo video. `data/` is gitignored, so the plans, code, runs, inspections and
`model_calls.jsonl` reach the submission only through a deliberate export (Step 8).

## Quality rules (page 4), also graded

| Rule | Status | Where / note |
|---|---|---|
| Reference only observed elements; check locator uniqueness for actions | ✅ | `validate_plan`, `code_check` |
| Separate page observations from assumed business rules; confirm expected behaviour | ✅ | `basis`, `downgrade_unfounded_bases`, assumptions must be confirmed |
| Meaningful assertions; real failures stay visible; never weaken assertions or change intent to get a pass | 🟡 | `check_intent` blocks weakening; Step 4 revisions go through it (live: 3 weakening attempts blocked) and element properties may only be used inside `expect(...)`. Step 5 repairs must go through it too |
| Show evidence for repairs; ask for guidance when several candidates fit | ❌ | Step 5 |
| Browser and tests run apart from the core app, in a restricted runner/container with **controlled filesystem access** | ✅ | Runner process, non-root container, no volume. Tests run in a pytest subprocess in a temporary folder deleted after each run; generated code can't `open` files (Step 3 checks) |
| **Limit execution to the approved target**; **no unrestricted host commands** | ✅ | The runner's conftest blocks navigations to other hosts (resources from CDNs allowed and listed). Fixed pytest arguments, no shell, allowlisted environment, plugin autoload off. `/inspect` accepts any http(s) URL, which is fine for inspection |
| Page content is data, not instructions | ✅ | `textContent`; rule in every prompt |
| Show **model response time apart from browser/test time** | ✅ | Inspection `scan_seconds`; "Test time (browser)" per run; "Response time (model)" per revision |
| Use provider token counts; **label any estimates** | 🟡 | See gap G-2 |
| Document rate limits and resource constraints | ❌ | Step 8 |
| **Distinguish reused results from fresh calls** | ❌ | Step 6. Needs a definition of "reused" first (e.g. a saved plan or code version shown again without a model call, or a cached inspection) |

## Gaps found by the brief check (decide before the step that needs them)

All eight were added to `docs/checklist.md` on 2026-12-13, marked *brief check*, under
the step they belong to. Tick them there; update this list only if the analysis changes.
**After Step 4:** G-1 decided (one page per plan), G-4 and G-5 done, G-6 documented (local
mode is visible). Open: G-2, G-3 (Step 5), G-7, G-8.

- **G-1 Multi-page workflows (⚠ evaluation risk).** A plan is tied to one inspection,
  meaning one page. `code_check` requires the page object `URL` to equal that page, and
  element checks may only use elements from that inspection. A flow like "login, then
  the dashboard shows X" can only check the second page with `url_contains`,
  `title_contains`, `page_text` or `alert_text`. The brief says the site has "a limited
  set of pages and workflows". Decide whether that's enough, or whether a plan needs
  several inspections or page objects.
- **G-2 Missing token counts.** Ollama leaves out `prompt_eval_count` when the prompt
  comes from its cache, so `prompt_tokens` can be `None`. The UI then prints
  "Prompt tokens: null" (`app.js:283`, `plan.js:521`, `code.js:422`). Show "not
  reported by Ollama" instead, and never show a silent estimate.
- **G-3 Rescan linkage (Step 5 design).** Element `id`s are renumbered on every scan.
  `code_check` checks locators against the *plan's* `inspection_id`, so a repaired
  locator taken from the new scan would fail as "not observed". Step 5 has to decide how
  the plan or code points at the new inspection, and how old element ids map to new
  ones, without changing the approved intent.
- **G-4 Feedback that changes expected behaviour.** If the tester's feedback changes an
  expected value, that is a plan change, so it should go back through G1 (new plan
  version, approve, regenerate). It must not be a code-only edit, because `check_intent`
  would reject it. Only feedback that doesn't change intent should go straight to a test
  revision and rerun.
- **G-5 Rerun only the affected test.** Step 4's runner should accept a test selection
  (a pytest node id per case, from `tests_by_case`) so Step 5 can rerun one test.
- **G-6 Visible browser for execution.** Docker sets `RUNNER_HEADLESS=true`. Demo
  execution in local mode, or document that limitation.
- **G-7 Architecture doc is still "Phase 1".** It must explain the updated design (the
  brief allows revisions after feedback, if they are explained).
- **G-8 Hardware per call.** It is only in `architecture.md`. If graders expect it next to
  the usage evidence, add it to the log or the export.

## Bonus candidate

The annotated page preview (numbered boxes, hover and click sync, reused in Plan and Code).
To earn the point it must be explained (what it adds, which problem it solves) and demoed
as part of the assistant.
