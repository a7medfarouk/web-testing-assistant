# Requirements trace (course brief → code)

Source: `GenAI_Fall26_project.pdf` (4 pages). Checked against the code on 2026-12-13 at
commit `a0e3b85` (Phase 2 Step 3 done); Step 4 and Step 5 rows updated 2026-12-13 after Step 5. The requirements are paraphrased here; the PDF is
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
| Explicit approval before running tests (G2) | ❌ | Step 4 |
| Explicit approval before applying maintenance changes (G3) | ❌ | Step 5 |
| Local/free model only, no paid APIs | ✅ | Ollama `qwen2.5-coder:7b` |
| Document model, configuration, hardware, practical resource limits | ✅ | README + `architecture.md` "Resources and limits" (Phase 2 workloads, a larger real site) and "Rate limits" |
| Keep inspection results so later steps use what was observed | ✅ | `data/inspections/*.json`; plans reference `inspection_id` |
| Evaluation uses an instructor site **plus a modified version**, with a few pages and workflows | ✅ | One page per plan by decision (G-1); cross-page results are checked with URL, title, page-text or alert checks. Rescan linkage done (G-3) |

## Phase 1 (submitted)

| Requirement | Status | Where |
|---|---|---|
| Component diagram + data flow (UI, model, storage, isolated runner); approval points, validation, later use of the inspection | ✅ | `architecture.md`, `web_assistant_architecture.png`. Retitled 2026-12-14 for the final design, with "What changed since Phase 1" |
| URL in, **visible** browser, interactive elements, labels/attributes, candidate locators, structured findings linked to the page | ✅ | `runner/inspector.py`; `app.js` table + annotated screenshot + page link. Since 2026-12-14 it also finds script-driven buttons with no href or role (`found_by`), and marks hover-only copies as `clipped` |
| Tester sets a goal and selects elements or refines scope | ✅ | Goal + element selection (the scope feature was removed; selection alone satisfies the "or") |
| One meaningful model call on inspection data; model/version, hardware, tokens, time | ✅ | `/api/summarize`; `model_calls.jsonl` (model, digest, tokens, time). Hardware is documented in `architecture.md` but not stored per call |
| Submit: design doc, code, setup, model config, no secrets, demo, sample inspection, usage evidence | ✅ | `.env` gitignored |

## Phase 2 (Week 13)

### Collaborative test design (4) — Step 2 ✅
| Requirement | Status | Where |
|---|---|---|
| Cases based on inspected elements **and** the tester's requirements | ✅ | `plan_design.build_messages`, `validate_plan` (element must exist and have a unique locator) |
| Actions and meaningful expected results | ✅ | `ACTIONS` (13), `CHECKS` (25) → Playwright `expect`, plus a wait per expected result (`timeout_s`). See `docs/phase2-inspector-and-plan-options.md` |
| Editing, clarification, explicit approval of the plan | ✅ | `plan.js` editor; questions; `POST /approve` (G1) |

### Test implementation (4) — Step 3 ✅
| Requirement | Status | Where |
|---|---|---|
| Executable Playwright tests using POM | ✅ | `codegen.build_page_object` + model-written tests |
| Validate syntax before running | ✅ | `code_check._parse` |
| Verify locators against observed elements before running | ✅ | `code_check.read_page_object` (observed + unique) |
| Code review | ✅ | `code.js` (CodeMirror, problems, locators table) |

### Execution and review (4) — Step 4 ✅ (headless by decision)
| Requirement | Status | Note |
|---|---|---|
| Run approved tests in an **isolated runner** with a **visible browser** | 🟡 | Isolated runner and G2 done (`runner/executor.py`, `POST /api/plans/{id}/runs`). **Headless by the team's decision**, with a screenshot and video of every test instead of a live window: explain at the demo (G-6) |
| Show pass/fail, **screenshots**, failure details | ✅ | Run tab: outcome, time, screenshot, video, message, details, blocked navigations |
| Tester feedback → test revision → **approved rerun** | ✅ | Feedback → model revises the plan case → confirm intent changes → G1 → regenerate → G2 rerun of chosen tests (G-4, G-5 done) |

### Assisted maintenance (4) — Step 5 ✅
| Requirement | Status | Note |
|---|---|---|
| Rescan when the tester asks; compare the stored inspection with the modified page | ✅ | Maintain tab, `POST /api/plans/{id}/rescan`, `maintenance.compare` (plain code) |
| Flag changes; propose locator repairs **with evidence** | ✅ | unchanged / changed / ambiguous / missing / new; score + evidence per candidate; screenshots side by side |
| Apply approved repairs (G3) **without changing test intent** | ✅ | `POST /api/rescans/{id}/apply`: only locator lines change (`repair` version); plan and tests untouched |
| Ask for clarification on ambiguous matches (clarification is a valid outcome) | ✅ | "Which element is … now?", candidates or "none of these"; G3 waits for the answer |
| Rerun the affected test | ✅ | Run tab opens with the affected tests ticked (G2) |

### Versioning and visibility (2) — Steps 1 and 6 ✅
| Requirement | Status | Note |
|---|---|---|
| Store versions of test cases and code | ✅ | `artifact_versions` |
| Show text diffs | ✅ | Step 6 History panel (`frontend/history.js`) in the Plan and Code tabs: any two versions, coloured diff; plan diffs add what changes for the tests (`GET /diff` → `changes`) |
| Restore an earlier version | ✅ | Step 6: Restore saves a new `restore` version; a restored plan is a draft (G1), restored code is checked before it can run (G2) |
| Token usage and response time for each call | ✅ | Every usage line on the Inspect, Plan, Code and Run screens, labelled FRESH / REUSED / STORED |
| **Average response time per session or per page** | ✅ | Step 6: both, in the usage bar on every tab; per page in the usage dialog; all-time tokens, calls, average response and tokens in the dashboard's KPI cards and token charts (`GET /api/usage`, `backend/usage.py`); fresh calls only |

### Integration and code defense (2) — 🟡
Reproducible setup; docs for architecture, resources and limitations (✅ `architecture.md`
2026-12-14: decisions, rate limits, limitations); full demo; be able to explain the assistant
code **and** the generated tests. Docker images still to rebuild and try.

### Required demo sequence (Phase 2)
1. Inspect → 2. review and approve cases ✅ → 3. review code ✅ → 4. approve execution ✅ → 5. inspect
results ✅ → 6. give feedback ✅ → 7. revise and rerun ✅ → 8. rescan the modified site ✅ (practice
site v1/v2) → 9. find a locator change ✅ → 10. approve a repair ✅ → 11. rerun the affected test ✅.
Also show: **an ambiguous change** where the assistant asks the tester ✅ (the practice site's
Sign in button), **a diff between versions** ✅ and **a restore** ✅ (Step 6 History panel; the
Step 5 repair's diff shows only the repaired locators).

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
| Meaningful assertions; real failures stay visible; never weaken assertions or change intent to get a pass | ✅ | `check_intent` (extra assertions are errors since Step 5); Step 4 revisions need confirmed intent changes; Step 5 repairs touch only locators; "Real bug in the page" keeps failures |
| Show evidence for repairs; ask for guidance when several candidates fit | ✅ | Step 5 evidence lists and ambiguity question |
| Browser and tests run apart from the core app, in a restricted runner/container with **controlled filesystem access** | ✅ | Runner process/container; each run in a fresh temp folder with a minimal environment (Step 4) |
| **Limit execution to the approved target**; **no unrestricted host commands** | ✅ | Page loads to other hosts blocked by the runner's conftest; fixed pytest command, `python -I`, code checks (Step 4). `/inspect` accepts any http(s) URL, which is fine for inspection |
| Page content is data, not instructions | ✅ | `textContent`; rule in every prompt |
| Show **model response time apart from browser/test time** | ✅ | Run summary shows test time apart; each model call shows its own; the Step 6 usage bar shows model and browser averages apart |
| Use provider token counts; **label any estimates** | ✅ | Ollama's counts only; a missing count says "not reported by Ollama" (G-2, Step 6); the live progress count is labelled approximate |
| Document rate limits and resource constraints | ✅ | `architecture.md` "Rate limits" and "Resources and limits" |
| **Distinguish reused results from fresh calls** | ✅ | Step 6: identical requests come from a cache (`model_cache`) and are labelled REUSED with the original call's time, with "Ask again (fresh call)"; results shown again after a reload are STORED; averages count fresh calls only |

## Gaps found by the brief check (decide before the step that needs them)

All eight were added to `docs/checklist.md` on 2026-12-13, marked *brief check*, under
the step they belong to. Tick them there; update this list only if the analysis changes.
**Resolved:** G-2 (Step 6: "not reported by Ollama"), G-3 (Step 5: `id_map` + current
inspection), G-4 and G-5 (Step 4), G-7 (2026-12-14: `architecture.md` rewritten for the final design). G-1 and
G-6 are answered by decisions (one page per plan; headless runs with screenshots and videos),
both explained in `architecture.md` "Design decisions". Open: G-8.

- **G-1 Multi-page workflows.** *(Decided 2026-12-14: out of scope, one page per plan.)* A plan is tied to one inspection,
  meaning one page. `code_check` requires the page object `URL` to equal that page, and
  element checks may only use elements from that inspection. A flow like "login, then
  the dashboard shows X" can only check the second page with the page checks
  (URL, title, page text) or `alert_text`. The brief says the site has "a limited
  set of pages and workflows". Decide whether that's enough, or whether a plan needs
  several inspections or page objects.
- **G-2 Missing token counts.** *(Resolved in Step 6: `tokenText()` in `app.js`.)* Ollama leaves out `prompt_eval_count` when the prompt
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
- **G-7 Architecture doc is still "Phase 1".** *(Resolved 2026-12-14.)* It must explain the updated design (the
  brief allows revisions after feedback, if they are explained).
- **G-8 Hardware per call.** It is only in `architecture.md`. If graders expect it next to
  the usage evidence, add it to the log or the export.

## Bonus candidate

The annotated page preview (numbered boxes, hover and click sync, reused in Plan and Code).
To earn the point it must be explained (what it adds, which problem it solves) and demoed
as part of the assistant.
