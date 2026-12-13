# Codebase map (Claude's reference)

Written 2026-12-13 at commit `a0e3b85`; updated the same day after Step 4 (execution, G2). Step 5 next.
Read this instead of re-parsing the code. If a fact here looks wrong, check the
named file and fix this map. Human-facing docs: `README.md`, `architecture.md`,
`docs/checklist.md` (progress + next steps), `docs/phase2-stepN-*.md` (one per step).

---

## 1. What the project is

Course project ("Generative AI for Software Testing", `GenAI_Fall26_project.pdf`).
A human-in-the-loop assistant: inspect a web page → design test cases with a local
LLM → generate Playwright POM tests → run them (G2) → (next) maintain them.

Approval gates: **G1** approve plan (done, Step 2) · **G2** approve a run (done, Step 4) ·
**G3** approve a repair (Step 5).

Core principle everywhere: **nothing the model returns is trusted**. Every plan and
every code version is validated in plain Python against the *saved inspection*.
Page content is data, never instructions (UI uses `textContent`; every prompt says so).

## 2. Processes and ports

| Process | Entry | Port | Notes |
|---|---|---|---|
| Backend | `backend/main.py` (`app`) | 8000 | FastAPI. Serves `frontend/` as static files (mounted last at `/`) and `/api/*`. Never opens a browser. |
| Runner | `runner/server.py` (`app`) | 8001 | FastAPI. Only process that drives Chromium. `POST /inspect`, `POST /run` (one run at a time, 409 if busy). Sync `def` on purpose (Playwright sync API). |
| Ollama | external | 11434 host / 11435 docker | `qwen2.5-coder:7b`, temperature 0.2, streamed, timeout 300 s. |

Run locally (visible browser):
```
uv sync
uv run playwright install chromium
uv run uvicorn runner.server:app --port 8001   # NO --reload on Windows
uv run uvicorn backend.main:app --port 8000
uv run pytest                                  # expected: 211 passed (2026-12-13, after Step 4)
```
Docker: `docker compose up --build` (services: ollama, ollama-pull, ollama-warmup,
runner [headless, shm 1gb], backend [mounts ./data]). Python **3.14**, managed by **uv**.
Deps: fastapi, httpx, playwright, **pytest** (a main dependency since Step 4: the runner runs
the generated tests with it, also in Docker `--no-dev`), uvicorn. No pytest-playwright: the
runner's own conftest provides the `page` fixture. `uv.lock` was edited by hand for that move
(offline `uv lock` failed); `uv lock --check --offline` passes.

## 3. Config (`backend/config.py`, env vars)

`RUNNER_URL` (http://localhost:8001) · `OLLAMA_URL` (http://localhost:11434) ·
`OLLAMA_MODEL` (qwen2.5-coder:7b) · `DATA_DIR` (ROOT/data) · `DB_PATH`
(DATA_DIR/assistant.db) · `FRONTEND_DIR` (ROOT/frontend) · `RUN_TIMEOUT_S` (300, backend's
wait for a run). Runner: `RUNNER_HEADLESS` (`1/true/yes` → headless; unset locally → visible
window) · `RUNNER_SLOW_MO_MS` (0; demo slow-motion) · `RUNNER_RUN_TIMEOUT_S` (180).

## 4. Data on disk (`data/`)

- `data/inspections/<host>_<YYYYmmdd_HHMMSS_ffffff>.json` (+ `.png`): runner result as
  returned; `screenshot_png` popped out to the PNG, `has_screenshot` flag added.
  The file stem **is** the `inspection_id`.
- `data/runs/<run id>/<test name>.png`: failure screenshots (Step 4).
- `data/model_calls.jsonl`: one line per model call, appended by every live call.
- `data/assistant.db`: SQLite, created by `db.init_db()` at backend import.
- **The whole `data/` folder is gitignored** (since commit `e325e41`, 2026-12-13; the old
  tracked samples were deleted in `164c8ee`). Evidence for a submission (sample
  inspection, usage log, run results) has to be exported on purpose (Step 8).
- `inspection_results/` (gitignored): output of the inspector CLI only.

## 5. Backend modules

### `backend/storage.py` — inspection files + usage log
`save_inspection(result) -> id` · `load_inspection(id) -> dict|None` ·
`screenshot_path(id)` · `list_inspections()` (newest first: id, url, title, scanned_at,
element_count) · `save_run_screenshot(run_id, test_name, b64) -> name` ·
`run_screenshot_path(run_id, name)` (only `test_*.png` names; `RUNS_DIR`) ·
`log_model_call(record)` (prepends `time`).
`_file()` rejects ids that aren't a bare filename (path traversal guard).

### `backend/model_client.py` — Ollama wrapper
- `chat(messages, format=None, options=None, timeout=300) -> (text, usage)`;
  `format` = JSON schema for structured output. Usage: `model, model_digest,
  prompt_tokens, output_tokens, response_time_s` (tokens from Ollama's final chunk, not
  estimated; `prompt_tokens` can be None when Ollama reused a cached prompt).
- **Streams** (`stream: True`, `_stream()` via `httpx.stream`), reporting chunks to
  `backend.progress`; has its own overall deadline because httpx timeouts are per read.
  Test fakes replace `chat` with `(messages, format=None, options=None)`; keep that signature.
- `ModelError(message, status_code=502)`; timeout → 504. Callers may attach `err.usage`
  so failed calls still get logged.
- `KEY_ATTRIBUTES` (attributes shown to the model), `compact()`, `ask_model()` (Phase 1
  "summarize selected elements" prompt).

### `backend/progress.py` — live progress of model calls
Browser sends a random `X-Call-Id` header and polls `GET /api/progress/{id}`. Endpoints
wrap work in `progress.track(call_id)` (a ContextVar + locked dict, entries kept 300 s
after done). `stage(text)` names the step (plan_design: "Designing tests"/"Refining the
plan"; codegen: "Writing the tests"/"Fixing the tests (N errors)"; summarize: "Answering
your question"); `model_client` calls `call_started()` / `chunk_received(n)`. `get(id)` →
`{state: waiting|reading_prompt|generating|done, stage, calls, chunks, elapsed_s,
call_elapsed_s}`. All functions are no-ops without a tracked id.

### `backend/db.py` — SQLite (plans, versions, runs)
Tables:
- `plans(id, inspection_id, goal, status['draft'|'approved'], approved_version, created_at, updated_at)`
- `artifact_versions(id, plan_id, kind['plan'|'page_object'|'tests'], version, content TEXT,
  note, source['model'|'tester'|'restore'|'repair'|'generator'], plan_version, created_at)`,
  UNIQUE(plan_id, kind, version). Versions numbered per (plan, kind), **never overwritten**.
  `plan_version` on code rows = approved plan version the code was generated from.
- `runs(id, plan_id, page_object_version, tests_version, status['approved'|'running'|'finished'|'error'], approved_at, started_at, finished_at, duration_s,`
  Step 4 columns via MIGRATIONS: `plan_version, selection (JSON case ids|NULL=all), headless, browser, message (why error), network (JSON {blocked, other_hosts}), output (pytest tail))`
- `run_results(id, run_id, test_name, outcome['passed'|'failed'|'error'|'skipped'], duration_s, message, screenshot` + Step 4: `case_id, line)`

Key behaviour:
- `save_version(kind='plan')` **resets plan status to draft** (approved_version kept for
  reference). Code versions don't touch status.
- `approve_plan(plan_id, version)` only for the newest plan version.
- `restore_version` = save old content again as a new version (source `restore`, keeps `plan_version`).
- `diff_versions` = `difflib.unified_diff` text.
- Runs: `create_run(plan_id, po_v, tests_v, plan_version, selection)` → `start_run` → `add_run_result(..., case_id, line)` →
  `finish_run(run_id, 'finished'|'error', duration_s, headless, browser, message, network, output)`;
  `get_run` (JSON columns decoded) · `list_runs(plan_id)` (newest first, passed/failed/errors/total, no output).
- Migrations: `MIGRATIONS` tuple adds columns; `_upgrade_artifact_versions` rebuilds the
  table when the CHECK lacks `'generator'` or `plan_version` is missing. Add new columns
  via `MIGRATIONS`; changing a CHECK needs a rebuild like that one.
- Every function opens its own connection (`_connect()` context manager, FKs on).

### `backend/plan_design.py` — Step 2: test plan format, prompt, validation
Plan JSON (stored as text in `artifact_versions.content`, kind `plan`):
```json
{"goal": "", "requirements": "",
 "clarifications": [{"question": "", "answer": "", "dismissed": false}],
 "cases": [{"id": "TC1", "title": "",
   "steps":    [{"action": "fill", "element_id": 2, "value": "x"}],
   "expected": [{"check": "alert_text", "element_id": null, "value": "", "basis": "requirement", "confirmed": false}],
   "assumptions": [{"text": "", "confirmed": false}]}]}
```
- `ACTIONS` {fill*, click, check, uncheck, select*, press*} (* needs value).
- `CHECKS` {name: (needs_element, needs_value)}: visible, hidden, element_text,
  element_value, url_contains, title_contains, page_text, alert_text.
- `BASES` observed / requirement / assumption. `MAX_CASES = 6`. `MODEL_OPTIONS` num_ctx 8192.
- Problem levels: `error` (blocks), `confirm` (tester must answer/confirm/dismiss; blocks),
  `warning` (doesn't block). Problem = `{level, case, where, message}`.
- `generate(inspection, elements, goal, requirements, base=None)` → one retry on bad
  JSON → `merge_model_reply` → `downgrade_unfounded_bases` (model's "requirement" with
  no tester text backing it, or "observed" alert → becomes unconfirmed assumption).
- `cases_for_refine` strips the model's own unconfirmed guesses before refining (live
  finding: the 7B model copies its old guess over the tester's answer otherwise).
- `merge_model_reply` sets every `confirmed` in the model's reply to False (only the
  tester confirms), then `keep_confirmations(plan, base)` restores what the tester had
  confirmed in `base`: rules matched plan-wide by `_words` set, expected results that are
  still assumptions by `(check, element_id, _plain(value))`.
- `is_repeated_question` (Jaccard ≥ 0.6 on content words) dedupes questions.
- `normalize_plan` / `normalize_case`: coerce to stored shape, keep unknown values so
  validation can flag them, ensure unique case ids.
- `validate_plan(plan, inspection) -> problems`; `summarize(problems)` →
  `{errors, to_confirm, warnings, can_approve}`; `parse_plan_content(text)`.
- `unique_locator(el)`, `describe_element(el)` ("#2 input · Username") are reused elsewhere.

### `backend/codegen.py` — Step 3: page object (plain code) + tests (model)
- **Page object is built without the model** (`build_page_object(plan, inspection,
  inspection_id, plan_id, plan_version) -> (source, meta)`): one property per element the
  plan uses, locator = `choose_locator` (first unique, preferring stable), one method
  `<action>_<prop>` per action used, plus fixed members `URL, page, alerts, body, open,
  wait_for_alert, _on_dialog`. `meta = {class, module, names{element_id: prop}, api[...]}`.
- Naming: `class_name` (last part of title → `LoginPortalPage`), `module_name`
  (`login_portal_page`), `property_name` (`username_input`, `login_button`…),
  `variable_name` (`login_portal`, fallback `po`), `test_prefix("TC1") = "test_tc1"`.
- `ASSERTIONS`: check → Playwright `expect` template (alert_text → `assert v in po.wait_for_alert()`).
- Tests: model returns `{"tests":[{"case_id","code"}]}`; `tests_header()` fixes the
  imports (`re`, `expect`, the page object) so the model can't add imports;
  `clean_function` (strips fences, decodes double-escaped `\n`); `assemble_tests` orders by plan.
- `_ask(messages, stage, schema=None, options=None)`: JSON call with one retry; reused by `revision.py`.
- `generate_tests(plan, meta, header, check) -> (source, calls)`: one generate call
  (+1 JSON retry), and if `check()` finds errors, **one** fix call. `calls` carry
  `purpose` (`code_generate`/`code_fix`) and `errors_after`.

### `backend/code_check.py` — Step 3: checks on generated/edited code
`check_code(page_object, tests, plan, inspection) -> {problems, summary{errors,warnings},
locators[...], tests_by_case{case_id: func}, page_object_class, module, ready}`. Problem = `{level, file
('page_object'|'tests'), line, message, case}`. Checks:
1. `ast.parse` syntax (both files).
2. Safety: import allowlists (`PAGE_OBJECT_IMPORTS`, `TEST_IMPORTS` + the PO module),
   `BANNED_NAMES` (exec, eval, open, getattr…), `BANNED_ATTRIBUTES` (evaluate, route,
   context, request, set_content…), dunders, global/nonlocal/async/lambda.
3. Page object: exactly one class; `URL` == inspection url; every locator call built
   from `page`/`self.page` must equal an observed locator (`_call_key` compares AST,
   ignoring quotes/spacing); non-unique = error, unstable = warning; narrowing
   (`.nth/.filter/.first/...` on a locator) = error; `page.locator("body")` allowed;
   needs `open` and `wait_for_alert`.
4. Tests: no `page.*` (except `po.page` inside `expect(...)`), no locator building,
   no `goto`, no try/with, no pytest.skip/xfail/fail, only existing PO members, no `_x`/`alerts`,
   **element properties and `body` only inside `expect(...)`** (Step 4 live finding: a revision
   did `po.field.clear()` before asserting; raw locator calls weren't counted as steps).
5. **Intent** (`check_intent`): exactly one test per case named `test_<case>[_...]`, arg
   `page`, creates PO, `open()` before first step, steps == approved (action, element,
   value) in order, each expected result asserted with approved value (weakened /
   reversed / removed = error), extra assertions = warning, assertion before last step = warning.
   `MATCHERS` maps expect matchers back to plan checks (`not_to_be_hidden` ≡ visible, etc.).

### `backend/revision.py` — Step 4: revise one test from run feedback
`revise(case, names, cls, page_object, tests, func_name, result, feedback) -> (outcome, usage)`;
outcome `{decision: revise|plan_change|no_change|unchanged, reason, tests (whole new file|None)}`.
Prompt: PO source, mapping, approved case, current function, run result (failure text as
data), feedback, "decide first" rule. `REVISION_OPTIONS` adds `num_predict` 800 (live: the 7B
ran to the 300 s timeout without it). Unusable reply (no code, not one `test_<case>…`
function, syntax error) → **one retry** with the reason; usage summed, `fix_attempt: True`;
then ValueError with `.usage`. `replace_function` swaps only that function (AST line range).
Live: the 7B often answers `revise` for plan-changing feedback; the intent check is the guard.

### `backend/main.py` — API
| Method/path | What |
|---|---|
| `GET /api/progress/{call_id}` | live model progress (404 until the request starts) |
| `POST /api/inspect` `{url}` | → runner `/inspect` (timeout 120 s), save, return `{inspection_id, ...result}` |
| `GET /api/inspections/{id}/screenshot` | PNG |
| `POST /api/summarize` `{inspection_id, goal, element_ids}` | Phase 1 model call, logged |
| `POST /api/plans` `{inspection_id, goal}` | create draft plan |
| `GET /api/plans?inspection_id=` | list, newest first |
| `GET /api/plans/{id}` | plan + `latest{plan,page_object,tests}` (plan version carries problems/summary) + `code` (= `_code_state`) |
| `POST /api/plans/{id}/versions` `{kind, content, note}` | tester save. plan → normalized + validated (→ draft). code → keeps current `plan_version`, returns `code` state |
| `POST /api/plans/{id}/generate` `{goal, requirements, element_ids, base}` | model design (`base` null) or refine; always saved as new version (source `model`) even with errors |
| `POST /api/plans/{id}/approve` `{version}` | G1; 409 unless newest + `can_approve` |
| `POST /api/plans/{id}/code` | Step 3: needs approved plan; builds PO, model writes tests, saves both (PO source `generator`, tests `model`) |
| `GET /api/plans/{id}/versions?kind=` | history (no content) |
| `GET /api/plans/{id}/versions/{kind}/{v}` | one version (+ problems if plan) |
| `GET /api/plans/{id}/diff?kind=&a=&b=` | unified diff |
| `POST /api/plans/{id}/versions/{kind}/{v}/restore` | restore as new version |
| `GET /api/inspections` / `GET /api/inspections/{id}` | earlier inspections (+ plan count) / one, as `/api/inspect` returned it |
| `POST /api/plans/{id}/runs` `{page_object_version, tests_version, cases?}` | **G2**: 409 unless newest versions + `ready` (re-checked) + not stale; 400 unknown/empty cases; stores run, calls runner `/run`, stores results + screenshots; runner failures → run `status: error` (still 200) |
| `GET /api/plans/{id}/runs` · `GET /api/runs/{id}` · `GET /api/runs/{id}/screenshots/{name}` | runs list / one run (`counts`, `screenshot_url`) / PNG |
| `POST /api/plans/{id}/revise` `{case_id, feedback, run_id?}` | revision (X-Call-Id progress); saves new tests version (source `model`) only for `revise`; returns `diff`, `previous_version`, `code`; 409 if code missing/stale or no test for the case |

`_code_state(plan)`: latest PO + tests; `stale` = plan not approved or
`approved_version != code's plan_version`; `ready = checks.ready and not stale`.
`POST /runs` uses it as the G2 check.

Model-call log records: `purpose` ∈ (none for Phase 1, `plan_design`, `plan_refine`,
`code_generate`, `code_fix`, `test_revise` [+ case_id, run_id, decision, version,
errors_after]), plus ids, versions, counts, usage, `error` if failed.

## 6. Runner

### Test runs (`runner/executor.py`, `runner/run_conftest.py`, Step 4)
`run_tests(module, page_object, tests, target_url, test_names=None, *, headless, slow_mo_ms,
timeout_s, ...)`: validates names (`MODULE_PATTERN`, `TEST_NAME_PATTERN`), http(s) target,
200 KB max → temp folder with `<module>.py`, `test_<module minus _page>.py`
(`tests_file_name`), `conftest.py` (copy of `run_conftest.py`), empty `pytest.ini`,
`run_settings.json` → `subprocess.run([python, -I, -B, -X utf8, -m pytest, -c, ini, --rootdir,
dir, -p no:cacheprovider, -q, --color=no, targets])`, no shell, `ENV_ALLOWLIST` +
`PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`, timeout → folder deleted. Returns `{status finished|error,
exit_code, duration_s, results[{test_name, nodeid, outcome, duration_s, message, line,
screenshot_png}], network{blocked, other_hosts}, browser, output, message}`.
Conftest: session `browser`, function `page` (context with `route("**/*", _route)`: navigation
to another host → abort + `network.blocked`; other-host resources → continue + `other_hosts`);
`pytest_runtest_makereport` (failed/error, exconly ≤4000, deepest line in the test file,
full-page screenshot on call failure); `pytest_sessionfinish` writes `results.json`.

### Inspection (`runner/inspector.py`)

`inspect_page(url, headless=False)`: validates http(s) → Chromium → `goto(load)` +
best-effort `networkidle` (5 s) → `COLLECT_JS` (reads page, walks open shadow roots,
skips `type=hidden`, max 300 elements, text cut at 80 chars) → per element
`build_locators` → full-page screenshot (cut at 6000 px, base64).

Element: `id` (1..n **per scan only**; rescans renumber), `tag, text, label,
attributes{wanted subset}, visible, enabled, form, box{x,y,w,h}|null, checked?,
options?, in_shadow_dom?, locators[]`.
Locator: `{strategy, code, match_count, unique, stable}`; `code` is the Python call after
`page.` (e.g. `get_by_role("button", name="Login", exact=True)`). Strategy order:
test_id, role, label, placeholder, text (no-role only), css_id, css_data_test/cy/qa,
css_name, css_href; `css_path` (stable=false) only if nothing is unique. Zero-match
candidates are dropped.
Result keys: `about_locators, url (final), requested_url, title, scanned_at,
http_status, browser, scan_seconds, element_count, truncated, warnings[], elements[],
screenshot_png`. Iframes are not inspected (warning only).
Stale note: the module docstring still shows a `"#login-form"` scope argument; scope was removed.

## 7. Frontend (`frontend/`, no build step)

Plain scripts loaded in order `app.js` → `plan.js` → `code.js` → `run.js`, sharing globals.
- `app.js`: Inspect stage. `$`, `el`, `describe`, `state{data, selected}`, `scrollWithin`;
  shared model-progress helpers `withModelProgress(request(callId), show(text))`,
  `progressText`, `setWorking(node, on)` (animated `.working` bar; status setters must use
  `classList.toggle("error")`, not `className =`, or the bar disappears);
  findings table, filter, selection, annotated screenshot (boxes, hover/click sync),
  testing goal `#goal` (in the "Ask the model" card since 2026-12-13, not the Inspect form:
  the scan never used it; it feeds /api/summarize and pre-fills an empty `#plan-goal` in
  `openPlan`, even when Plan was opened first),
  `showStage(name)` for the stage bar (`inspect|plan|code|run`), "Ask the model",
  earlier inspections (`loadPrevious`, `openPrevious` → `renderReport` + `openPlan`).
- `plan.js`: Plan stage. `api(url, options)` fetch helper, `planUI{inspectionId, plan,
  version, draft, dirty}`, `openPlan/loadPlan/ensurePlan/design(refine)/savePlan/approvePlan`,
  `discardChanges` (back to newest saved version), Confirm/Undo on assumptions,
  structured case editor, questions, problems, preview boxes. `api()` merges
  `options.headers` over the JSON content type. Duplicates
  ACTIONS/CHECKS/BASES from `plan_design.py` — **keep both in sync**.
- `run.js`: Run stage. `runUI{planId, plan, runs, run, busy, revisions}`; `updateRunStage`
  (called from `updateCodeStage`), `openRun`, `approveAndRun(cases)` (confirm names versions
  + URL), `reviseTest`, `restoreTests`, `goToTestLine`, result cards (outcome, message, line
  link, screenshot, feedback), revision panel (diff, rerun / restore / change the plan),
  network and pytest output.
- `code.js`: Code stage. `codeUI{planId, plan, code, files, text, active, module, calls}`;
  CodeMirror 5.65.18 from cdnjs with `plainEditor` fallback; `generateCode/saveCode`,
  checks list with jump-to-line, locators table, usage.
- After a reload: the Inspect tab's "Earlier inspections" list reopens one (Step 4).

Colours: unticked element boxes blue (`--accent`), ticked violet (`--selected`, with ✓),
hover orange (#d9480f), "ok/confirmed" green.

## 8. Tests (`tests/`)

- `conftest.py`: sets `DATA_DIR`/`DB_PATH` env to a temp dir **before** importing
  backend, and an autouse fixture monkeypatches `db.DB_PATH`, `storage.DATA_DIR`,
  `storage.INSPECTIONS_DIR`, `storage.MODEL_LOG` per test. Real `data/` is never touched.
- `code_fixtures.py`: Login Portal `INSPECTION`, approved `plan(**changes)`, `GOOD_TESTS`,
  `reply(...)` helpers for Step 3 tests.
- `test_api.py` (FastAPI TestClient; runner faked with `FakeResponse`, model via
  `fake_model` fixture monkeypatching chat), `test_db.py`, `test_plan_design.py`,
  `test_codegen.py` (`fake_chat`), `test_code_check.py`, `test_progress.py` (registry,
  streamed `chat` with a fake `httpx.stream`, progress API), `test_runner.py` (real pytest
  subprocesses without a browser; network rule via the conftest loaded from a temp copy),
  `test_runs_api.py` (G2, runs, revisions; imports fixtures from `test_api`; `FakeRunner`
  routes `/inspect` vs `/run`). conftest also patches `storage.RUNS_DIR`.
- `uv run` fails on this Windows machine because `.venv` is a Linux venv (from WSL/Docker)
  it can't delete. Don't delete it; run tests with
  `UV_PROJECT_ENVIRONMENT=<scratchpad>/venv uv run --frozen pytest`.
- The user's own instance often runs on :8000 (WSL/Docker) with `OLLAMA_MODEL=qwen2.5:7b-instruct`
  (`.env`); host Ollama has `qwen2.5:7b-instruct` and `qwen2.5:3b`, not `qwen2.5-coder:7b`.
  For live checks use other ports and a scratch `DATA_DIR`. The local Playwright Chromium
  (build 1248) doesn't match the locked Playwright. Instead of a download, run a throwaway
  container from the existing `web-testing-assistant-runner:latest` image (matching Chromium)
  with `runner/` mounted read-only and pytest's pure-Python packages mounted via a `.pth`
  file (the image is `--no-dev`); headless only. Step 4 used ports 8020 (backend) / 8021 (runner).
- No live browser or Ollama in tests.

## 9. Conventions observed

- Short docstrings in plain English on every function; comments explain *why*.
- Problems are lists of dicts with a `level`; UI renders them. Errors block, warnings don't.
- Everything saved is versioned, never overwritten; restore = new version.
- Model output: JSON schema via Ollama `format`, one retry on unreadable JSON, usage
  summed across attempts, failures logged with usage.
- Each step: plan → approval → build → `docs/phase2-stepN-*.md` → tests + live check →
  update `docs/checklist.md`. Commit messages: "Add Phase 2 step N: ...".

## 10. What's next (from `docs/checklist.md`)

Step 5 — Maintenance (G3): rescan → compare with the stored inspection (unchanged, locator
changed, missing, new) → repair proposals with evidence, ambiguous → ask → approved repair
changes only page-object locators (source `repair`) → rerun the affected test via
`POST /runs` with `cases`. Decide G-3 first: `code_check` checks locators against the plan's
`inspection_id`, and element ids renumber per scan. Then Step 6 versioning UI + timing
averages, Step 7 practice site, Step 8 docs/submission.
