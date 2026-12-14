# Codebase map (Claude's reference)

Written 2026-12-13 at commit `a0e3b85`; updated 2026-12-13 after Phase 2 Step 6
(Steps 1–6 done); docs cleaned up 2026-12-14: only the demo is left. Steps 4–6: see `docs/phase2-step4-execution.md`,
`docs/phase2-step5-maintenance.md`, `docs/phase2-step6-versioning.md`.
Read this instead of re-parsing the code. If a fact here looks wrong, check the
named file and fix this map. Human-facing docs: `README.md`, `architecture.md`,
`docs/checklist.md` (progress + next steps), `docs/phase2-stepN-*.md` (one per step).

---

## 1. What the project is

Course project ("Generative AI for Software Testing", `GenAI_Fall26_project.pdf`).
A human-in-the-loop assistant: inspect a web page → design test cases with a local
LLM → generate Playwright POM tests → run them (headless) → maintain them after page changes.

Approval gates: **G1** approve plan (Step 2) · **G2** approve a run (Step 4) ·
**G3** approve a repair (Step 5). All three are built.

Core principle everywhere: **nothing the model returns is trusted**. Every plan and
every code version is validated in plain Python against the *saved inspection*.
Page content is data, never instructions (UI uses `textContent`; every prompt says so).

## 2. Processes and ports

| Process | Entry | Port | Notes |
|---|---|---|---|
| Backend | `backend/main.py` (`app`) | 8000 | FastAPI. Serves `frontend/` as static files (mounted last at `/`) and `/api/*`. Never opens a browser. |
| Runner | `runner/server.py` (`app`) | 8001 | FastAPI. Only process that drives Chromium. `POST /inspect`, `POST /run` (Step 4, always headless). Sync `def` on purpose (Playwright sync API). |
| Practice site | `practice/server.py` (`app`) | 8002 | Step 5 demo: login page v1/v2, switch at `/admin` (`POST /admin/version/{1,2}`) or `PRACTICE_VERSION`. |
| Ollama | external | 11434 host / 11435 docker | `qwen2.5-coder:7b`, temperature 0.2, streamed (progress), timeout 300 s. |

Run locally (visible browser):
```
uv sync
uv run playwright install chromium
uv run uvicorn runner.server:app --port 8001   # NO --reload on Windows
uv run uvicorn backend.main:app --port 8000
uv run uvicorn practice.server:app --port 8002 # optional: the practice site
uv run pytest                                  # expected: 328 passed (2026-12-14, gap fixes; 13 skip without a working Chromium)
```
Docker: `docker compose up --build` (services: ollama, ollama-pull, ollama-warmup,
runner [headless, shm 1gb], backend [mounts ./data], practice [backend image, port 8002]).
Python **3.14**, managed by **uv**. Deps: fastapi, httpx, playwright, pytest-playwright
(the runner runs tests with it), uvicorn; dev: pytest. The backend image skips playwright and
pytest-playwright. The Docker images were not rebuilt after Steps 4–5 (open item).

## 3. Config (`backend/config.py`, env vars)

`RUNNER_URL` (http://localhost:8001) · `OLLAMA_URL` (http://localhost:11434) ·
`OLLAMA_MODEL` (qwen2.5-coder:7b) · `DATA_DIR` (ROOT/data) · `DB_PATH`
(DATA_DIR/assistant.db) · `FRONTEND_DIR` (ROOT/frontend). Runner: `RUNNER_HEADLESS`
(`1/true/yes` → headless; unset locally → visible window).

## 4. Data on disk (`data/`)

- `data/inspections/<host>_<YYYYmmdd_HHMMSS_ffffff>.json` (+ `.png`): runner result as
  returned; `screenshot_png` popped out to the PNG, `has_screenshot` flag added.
  The file stem **is** the `inspection_id`.
- `data/model_calls.jsonl`: one line per model call, appended by every live call (also
  reused ones, with `reused: true`). Since Step 6 every line has `session` (= `storage.SESSION_ID`).
- `data/assistant.db`: SQLite, created by `db.init_db()` at backend import.
- `data/runs/<run id>/<test>.png|.webm`: screenshot and video of every test (Step 4).
- A rescan (Step 5) is saved as a normal inspection file; `rescans` in the DB links it to its plan.
- **The whole `data/` folder is gitignored** (since commit `e325e41`, 2026-12-13; the old
  tracked samples were deleted in `164c8ee`). Evidence for a submission (sample
  inspection, usage log, run results) has to be exported on purpose (Step 8).
- `inspection_results/` (gitignored): output of the inspector CLI only.

## 5. Backend modules

### `backend/storage.py` — inspection files + usage log
`save_inspection(result) -> id` · `load_inspection(id) -> dict|None` ·
`screenshot_path(id)` · `log_model_call(record)` (prepends `time`, `session`) · `SESSION_ID`
(one per backend start, Step 6) · `list_inspections(limit)`
(Recent inspections) · `save_run_file` / `run_file_path` (`data/runs/`, names checked).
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
- `chat_json(messages, schema, options, stage=None) -> (reply dict, text, usage)`: one retry on
  unreadable JSON, usage summed, `attempts`; sets the progress stage. Used by codegen and run_review.
- `KEY_ATTRIBUTES` (attributes shown to the model), `compact()`, `ask_model()` (Phase 1
  "summarize selected elements" prompt).
- **Cache (Step 6):** `cached_chat(messages, format, options, valid=None, use_cache=True)` is
  what every caller uses (`chat_json`, `ask_model`, `plan_design.generate`); `chat` stays the
  raw call (test fakes still replace `chat`). Key = SHA-256 of model, `model_digest()`,
  messages, format, options (`cache_key`). A hit returns usage with `reused: True`,
  `reused_from`, `original_response_time_s`, lookup time as `response_time_s`; misses add
  `reused: False`. `valid(answer)` gates storing and reusing (`is_json_object` for JSON
  calls). `with fresh_calls(enabled):` (ContextVar) skips the cache and replaces the stored
  answer: endpoints wrap it around `?fresh=true`. `model_digest()` is cached 60 s
  (`_digest`, `_ask_digest`; tests patch `_ask_digest`).

### `backend/progress.py` — live progress of model calls
Browser sends a random `X-Call-Id` header and polls `GET /api/progress/{id}`. Endpoints
wrap work in `progress.track(call_id)` (a ContextVar + locked dict, entries kept 300 s
after done). `stage(text)` names the step (plan_design: "Designing tests"/"Refining the
plan"; codegen: "Writing the tests"/"Fixing the tests (N errors)"; summarize: "Answering
your question"; run_review: "Revising the test case"); `model_client` calls `call_started()` / `chunk_received(n)`. `get(id)` →
`{state: waiting|reading_prompt|generating|done, stage, calls, chunks, elapsed_s,
call_elapsed_s}`. All functions are no-ops without a tracked id.

### `backend/db.py` — SQLite (plans, versions, runs)
Tables:
- `plans(id, inspection_id, goal, status['draft'|'approved'], approved_version, created_at, updated_at)`
- `artifact_versions(id, plan_id, kind['plan'|'page_object'|'tests'], version, content TEXT,
  note, source['model'|'tester'|'restore'|'repair'|'generator'], plan_version, created_at)`,
  UNIQUE(plan_id, kind, version). Versions numbered per (plan, kind), **never overwritten**.
  `plan_version` on code rows = approved plan version the code was generated from.
- `runs(id, plan_id, page_object_version, tests_version, status['approved'|'running'|'finished'|'error'], approved_at, started_at, finished_at, duration_s, target, selected JSON, error, blocked JSON)`
- `run_results(id, run_id, test_name, outcome['passed'|'failed'|'error'|'skipped'], duration_s, message, screenshot, case_id, details, video, review['real_failure'|'revised'], feedback, reviewed_at)`
- `rescans(id, plan_id, base_inspection_id, new_inspection_id, comparison JSON, status['open'|'applied'|'superseded'], created_at, choices JSON, id_map JSON {rescan id: plan id}, repairs JSON {changes, unresolved, warnings, kept}, page_object_version, applied_at)` (Step 5)
- `model_cache(key PK, model, answer, usage JSON, created_at, hits, last_hit_at)` (Step 6):
  `get_cached_call(key)` (counts the hit), `put_cached_call(...)` (INSERT OR REPLACE), `cache_stats()`

Key behaviour:
- `save_version(kind='plan')` **resets plan status to draft** (approved_version kept for
  reference). Code versions don't touch status.
- `approve_plan(plan_id, version)` only for the newest plan version.
- `restore_version` = save old content again as a new version (source `restore`, keeps `plan_version`).
- `diff_versions` = `difflib.unified_diff` text.
- Runs (Step 4): `create_run` (G2 record) → `start_run` → `add_run_result` → `finish_run`; `review_result`, `get_result`, `list_runs` (passed/failed counts).
- Rescans (Step 5): `create_rescan` (supersedes older open ones), `get_rescan`, `list_rescans`, `latest_applied_rescan`, `rescan_of_inspection`, `apply_rescan`.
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
   "expected": [{"check": "alert_text", "element_id": null, "value": "", "basis": "requirement", "confirmed": false,
                 "attribute": "only for check attribute", "timeout_s": 10}],
   "assumptions": [{"text": "", "confirmed": false}]}]}
```
- `ACTIONS` {name: needs_value}: fill*, type*, clear, click, double_click, hover, check, uncheck,
  select*, press*, focus, blur, upload* (value ∈ `UPLOAD_FILES` sample.txt/png/pdf, written by the runner).
- `CHECKS` {name: (needs_element, needs_value)}, 25: state (visible, hidden, enabled, disabled,
  checked, unchecked, editable, read_only, focused, empty), content (element_text = contains,
  element_text_is, element_text_absent, element_value, attribute [+ `attribute` name], has_class),
  browser validation (invalid, validation_message), page (url_contains, url_is, title_contains,
  title_is, page_text, page_text_absent), alert_text. `EMPTY_VALUE_OK` = element_value, attribute.
- `timeout_s` per expected result ("wait up to"): int 1..`MAX_TIMEOUT_S` 60, default
  `DEFAULT_TIMEOUT_S` 5 (= the runner's `expect` timeout; stored only when set). Warning when a
  case's waits sum above `MAX_CASE_WAIT_S` 60.
- `expected_key(exp)` → (check, element, value, attribute, timeout|None if default) and
  `describe_expected(key)`: shared by codegen, code_check and run_review.
- Element fit (`_kind`, `FITS`): upload on a non-file input = error; other mismatches (fill on a
  checkbox…) = warnings. A `clipped` element gets "inside a hidden area… reveal it first".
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
- `ASSERTIONS`: check → (target element|body|page, matcher, args); `assertion_code(check, var, prop,
  value, attribute, timeout_s)` writes the line, adding `timeout=<ms>` (alert_text →
  `assert v in po.wait_for_alert(timeout_ms=...)`). `ACTION_CALLS`: action → Playwright call
  (type → `press_sequentially`, double_click → `dblclick`, upload → `set_input_files`).
- The prompt (`build_messages`) lists only the actions and checks the approved cases use, and each
  step/result carries `write`: the exact line to write. A page object whose locators use
  `re.compile(` gets `import re`.
- Tests: model returns `{"tests":[{"case_id","code"}]}`; `tests_header()` fixes the
  imports (`re`, `expect`, the page object) so the model can't add imports;
  `clean_function` (strips fences, decodes double-escaped `\n`, moves a statement off the `def`
  line); `assemble_tests` orders by plan and `with_docstring` writes each docstring
  `"<case id> · <title>"` in plain code (the prompt says not to write one; Step 5 live finding).
- `element_comment(element, loc)`: the `# element #N · ...` line above a locator (shared with repairs).
- `generate_tests(plan, meta, header, check) -> (source, calls)`: one generate call
  (+1 JSON retry), and if `check()` finds errors, **one** fix call. `calls` carry
  `purpose` (`code_generate`/`code_fix`) and `errors_after`.

### `backend/code_check.py` — Step 3: checks on generated/edited code
`check_code(page_object, tests, plan, inspection) -> {problems, summary{errors,warnings},
locators[...], tests_by_case{case_id: func}, ready}`. Problem = `{level, file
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
   no `goto`, no try/with, no pytest.skip/xfail/fail, only existing PO members, no `_x`/`alerts`.
5. **Intent** (`check_intent`): exactly one test per case named `test_<case>[_...]`, arg
   `page`, creates PO, `open()` before first step, steps == approved (action, element,
   value) in order, each expected result asserted with approved value (weakened /
   reversed / removed = error), **extra assertions = error** (since Step 5; also assertions that
   match no check), assertion before last step = warning. Intent errors carry `hint`, the exact
   line to write; `codegen.fix_message` passes it to the fix attempt.
   `MATCHERS[(target, matcher)]` → candidate checks (`not_to_be_hidden` ≡ visible, etc.); args must
   match the check's spec exactly, and the only keyword allowed is `timeout=` (others, e.g.
   `ignore_case`, are errors: they loosen the assertion). `STRONGER`: element_text_is, url_is and
   title_is also satisfy their "contains" check. `set_input_files` only inside page object methods
   (`_check_uploads`).

### `backend/main.py` — API
| Method/path | What |
|---|---|
| `GET /api/progress/{call_id}` | live model progress (404 until the request starts) |
| `GET /api/usage?inspection_id=&points=` | Step 6: `usage.report`: `page`, `session`, `all` stats, `browser` time, the page's `calls`, `cache`; `points=true` adds `points` (every fresh, error-free call's time, purpose, tokens and response time) for the dashboard's token charts |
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
| `GET /api/plans/{id}/versions?kind=` | history (no content); code kinds add `runs` (run ids that used each version) |
| `GET /api/plans/{id}/versions/{kind}/{v}` | one version (+ problems if plan) |
| `GET /api/plans/{id}/diff?kind=&a=&b=` | unified diff; plan diffs add `changes` (`run_review.intent_changes`) |
| `POST /api/plans/{id}/versions/{kind}/{v}/restore` | restore as new version |
| `GET /api/inspections` | Recent inspections, newest plan status; rescans carry `rescan_of` |
| `GET /api/dashboard?page=&page_size=&q=&status=` | Root Dashboard: summary KPIs, filter counts, and paginated non-rescan pages with plan, code, last_run, and maintenance state |
| `GET /api/inspections/{id}?current=true` | the plan's **current** inspection (after a repair: the renumbered rescan, `screenshot_id`) |
| `POST /api/plans/{id}/runs` `{page_object_version, tests_version, tests?}` | **G2**: newest + ready + not stale, then runner `/run` (time limit `_run_timeout`: 120 s + approved waits beyond 5 s, max 300); saves results, screenshots, videos |
| `GET /api/plans/{id}/runs`, `GET /api/runs/{id}`, `GET /api/runs/{id}/files/{name}` | run history, one run, png/webm |
| `POST /api/runs/{id}/results/{test}/review` `{note}` | mark a real failure |
| `POST /api/runs/{id}/results/{test}/revise` `{feedback}` | model revises the case → new plan draft (`run_review`) |
| `POST /api/plans/{id}/rescan` | Step 5: runner inspects again, `maintenance.compare`, stored as open rescan |
| `GET /api/plans/{id}/rescans`, `GET /api/rescans/{id}` | rescan history, one rescan |
| `POST /api/rescans/{id}/apply` `{choices}` | **G3**: only locator lines change (PO source `repair`); plan + tests untouched; returns affected tests |

`_code_state(plan)`: latest PO + tests; `stale` = plan not approved, or the approved
version's **cases differ** from those of the code's `plan_version` (`_same_cases`, Step 6:
an identical restored plan doesn't make code stale); `ready = checks.ready and not stale`;
adds a warning for locators of elements marked `missing` (Step 5).
`?fresh=true` on `/api/summarize`, `/generate`, `/code`, `/revise` → `model_client.fresh_calls`.
`_plan_inspection(plan) -> (inspection, id)`: the plan's own inspection, or after an applied
rescan the rescan renumbered with its `id_map` (+ kept missing elements). **Use it, not
`load_inspection(plan["inspection_id"])`**: checks, codegen, validation, runs and revisions do.
Approving a plan version whose intent changed (vs the last approved one) needs
`acknowledge_changes: true` (409 with the list otherwise; `run_review.intent_changes`).

Model-call log records: `purpose` ∈ (none for Phase 1, `plan_design`, `plan_refine`,
`code_generate`, `code_fix`, `run_revise`), plus ids, versions, counts, usage, `error` if failed,
`session`, `reused` (Step 6); code calls also `tests_version` (logged after saving).

### `backend/run_review.py` — Step 4: intent changes and revisions
`intent_changes(old_plan, new_plan)` (cases/steps/expected removed, added, changed;
`weakens` for removals, looser text values and longer waits). `revise_case(...)` asks the model to revise
one case from feedback + failure output; `ground_case` re-labels bases (observed only if the
run output shows it, requirement only if the feedback says it).

### `backend/usage.py` — Step 6: usage and timing
`read_log()` (skips unreadable lines; purpose None → `summarize`), `stats(records)` (fresh
calls only for averages; `reused`, `saved_time_s`, `tokens_not_reported`, `total_prompt_tokens`/`total_output_tokens` via `_tokens`, `by_purpose` with the same token fields),
`page_scope(inspection_id)` (the page's inspections incl. rescans, and plans; a rescan id
maps to its base), `browser_time(...)` (scan, run and test averages), `report(id)`.

### `backend/maintenance.py` — Step 5: rescan comparison and repairs (no model)
`score(old, new) -> (0..1, evidence)` (None for different kinds; weights in `WEIGHTS`);
`compare(old, new, used, current)` → items with status unchanged/changed/ambiguous/missing
(`MATCH_MIN` 0.35, `CONFIDENT` 0.6, `MARGIN` 0.1), candidates (score, evidence, locator,
`located` = the old locator finds it), new elements; `resolve(comparison, choices)`;
`id_map`, `renumber(new, ids, kept)`; `repair_page_object(source, props, repairs)` changes only
locator + comment lines (plus `import re` when a repaired locator needs it); `text_warnings`; `used_elements(plan)`.

## 6. Runner (`runner/inspector.py`, `runner/executor.py`)

`inspect_page(url, headless=False)`: validates http(s) → Chromium → `goto(load)` +
best-effort `networkidle` (5 s) → `COLLECT_JS` (reads page, walks open shadow roots,
skips `type=hidden`, max 300 elements, text cut at 80 chars; also collects elements with
`onclick`, `tabindex`≥0 or a pointer cursor its parent lacks (`found_by`), unless they hold a
control or sit inside a collected element; icon-font characters U+E000–F8FF stripped) → per element
`build_locators` → full-page screenshot (cut at 6000 px, base64).

Element: `id` (1..n **per scan only**; rescans renumber), `tag, text, label,
attributes{wanted subset + up to 3 data-*id}, visible, enabled, form, box{x,y,w,h}|null, checked?,
options?, in_shadow_dom?, found_by? (onclick|tabindex|pointer_cursor), clipped? (lies outside an
ancestor with overflow not visible, e.g. a hover overlay), locators[]`. `guess_role`: `<a>`
without href has no role.
Locator: `{strategy, code, match_count, unique, stable}`; `code` is the Python call after
`page.` (e.g. `get_by_role("button", name="Login", exact=True)`). Strategy order:
test_id, role (exact; with icons also the raw text, and a `re.compile("^\\W*name$")` fallback when
the exact name matches nothing), label, placeholder, text (no-role only), css_id,
css_data_test/cy/qa, css_data_id (`a[data-product-id="1"]`), css_name, css_href (not `javascript:`),
css_scoped (tag + meaningful classes, under up to two ancestor classes); `css_path`
(stable=false) only if nothing is unique. Zero-match
candidates are dropped.
Result keys: `about_locators, url (final), requested_url, title, scanned_at,
http_status, browser, scan_seconds, element_count, truncated, warnings[], elements[],
screenshot_png`. Iframes are not inspected (warning only).
Stale note: the module docstring still shows a `"#login-form"` scope argument; scope was removed.

`executor.run_tests(page_object, module, tests, target_url, selected, timeout_s)` (Step 4):
temp folder, runner-owned `conftest.py` (blocks page loads to other hosts, timeouts),
`python -I -m pytest --browser chromium --screenshot on --video on`, minimal env, process-group
timeout, JUnit parsing → `{results, duration_s, error, blocked, exit_code, output, target}`.
Writes `SAMPLE_FILES` (sample.txt/png/pdf) into the run folder for upload steps; the conftest's
`expect` timeout (5 s) equals `plan_design.DEFAULT_TIMEOUT_S`.

## 7. Frontend (`frontend/`, no build step)

Plain scripts loaded in order `app.js` → `plan.js` → `code.js` → `run.js` → `maintain.js` → `history.js`, sharing globals.
**Every top-level name must be unique across the scripts**: a second declaration silently
replaces the first (history.js's `renderHistory` once replaced run.js's and broke runs).
`tests/test_frontend.py` enforces it. The app is named El Mokhber; `logo.webp` is the header logo and favicon. The header's brass stamp (`setCaseStamp`, `pageCaseStamp` in app.js) shows the inspected site, or on the dashboard the page count (set by `renderDashboard`). Served by `FrontendFiles` (StaticFiles + `Cache-Control: no-cache`).
- `app.js`: Inspect stage. `$`, `el`, `describe`, `state{data, selected}`, `scrollWithin`;
  shared model-progress helpers `withModelProgress(request(callId), show(text))`,
  `progressText`, `setWorking(node, on)` (animated `.working` bar; status setters must use
  `classList.toggle("error")`, not `className =`, or the bar disappears);
  findings table (state chips incl. "inside a hidden area" for `clipped` and "clickable?" for
  `found_by`, tooltips in `FOUND_BY_TIPS`), filter, selection, annotated screenshot (boxes, hover/click sync),
  testing goal `#goal` (in the "Summarize with the model" card since 2026-12-13, not the Inspect form:
  the scan never used it; it feeds /api/summarize and pre-fills an empty `#plan-goal` in
  `openPlan`, even when Plan was opened first),
  `showStage(name)` for the stage bar (`inspect|plan|code|run|maintain`), "Summarize" (`askModel`),
  Recent inspections (`loadRecent`, `reopenInspection` with `?current=true`), `shotUrl(data)`
  (uses `screenshot_id` after a repair).
  Step 6: `askModel(fresh)`; usage helpers `tokenText` ("not reported by Ollama"),
  `usageText(u, how)` / `usageNodes(u, {how, askAgain})` (FRESH / REUSED / STORED chip, "Ask
  again (fresh call)"), `when(iso)`; `usageState{report, listeners}`, `refreshUsage()` (after
  every `withModelProgress` and `renderReport`), `storedCalls(match)`; usage bar `#usage-bar`
  and dialog `#usage-dialog` (`renderUsageDialog`: this page only; all-time usage is on the dashboard).
- `plan.js`: Plan stage. `api(url, options)` fetch helper, `planUI{inspectionId, plan,
  version, draft, dirty}`, `openPlan/loadPlan/ensurePlan/design(refine)/savePlan/approvePlan`,
  `discardChanges` (back to newest saved version), Confirm/Undo on assumptions,
  structured case editor (`groupedSelect` drop-downs from `ACTION_GROUPS`/`CHECK_GROUPS`, a
  `waitBox` per expected result, an attribute name + value pair, a sample-file drop-down for upload),
  questions, problems, preview boxes. Step 6: `design(refine,
  again)` (again = `planUI.lastRequest`, resent with `fresh=true`), `renderPlanUsage()`
  (fresh/reused, or stored from the log by plan + version), `togglePlanHistory()`. `api()` merges
  `options.headers` over the JSON content type. Duplicates
  ACTIONS/CHECKS/BASES from `plan_design.py` — **keep both in sync**.
- `code.js`: Code stage. `codeUI{planId, plan, code, files, text, active, module, calls}`;
  CodeMirror 5.65.18 from cdnjs with `plainEditor` fallback; `generateCode/saveCode`,
  checks list with jump-to-line, locators table, usage. Step 6: `generateCode(fresh)`,
  `renderCodeUsage()` (stored by `tests_version`, older logs: the newest generation),
  `toggleCodeHistory()`.
- `run.js`: Run stage (Step 4). `runUI`; G2 approve-and-run with a test checklist, history,
  results with screenshot/video, feedback (real bug / revise), revision card.
- `maintain.js`: Maintain stage (Step 5). `maintainUI`; rescan, summary chips, before/after
  screenshots, cards for used elements (evidence, ambiguity radios), other changes, G3, rerun.
- `history.js`: History panel (Step 6). `openHistory(name, node, {planId, kinds, kind,
  isDirty, onRestored})`, `refreshHistory(name, planId)` (tabs call it after loading),
  `closeHistory`; version list with marks, `showDiff` (`diffTable` parses the unified diff;
  plan `changes` above it), `showFullVersion`, `restoreVersion` (confirm, POST restore,
  reload the tab via `onRestored`).
- `dashboard.js`: Root Dashboard view (`stage-dashboard`). `dashState`, `loadDashboard`, `loadDashboardUsage` (four all-time model-usage KPI cards: tokens spent, calls, avg response, avg tokens in/out; from `GET /api/usage?points=true`), and the Token usage section `#dash-charts` (a `<details>`, folded by default; drawn on `toggle`): plain-SVG `drawStepsChart` (tokens by step, stacked in/out) and `drawSpeedChart` (output tokens vs response time, nearest-dot tooltip), colours `--chart-in`/`--chart-out` in style.css (checked with the dataviz palette validator),
  `renderDashboard`, `dashCard`, `renderDashPagination`; KPI strip, quick-inspect form,
  search/status filters, paginated 2-column tested-page cards; clicking a card calls
  `reopenInspection(id)` and enters the pipeline.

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
  streamed `chat` with a fake `httpx.stream`, progress API), `test_executor.py` (Step 4;
  real headless runs on a local page, skipped without Chromium), `test_run_review.py`,
  `test_maintenance.py` (Step 5; `fixtures/practice_v1.json`/`v2.json` are real scans of the
  practice site; one test scans it with a real browser), `test_versioning.py` (Step 6:
  cache, usage, history; imports helpers from `test_api`).
- `conftest.py` also patches `model_client._ask_digest` (no Ollama call for the cache key).
- `test_frontend.py`: unique top-level names across `frontend/*.js`, every script loaded, `no-cache`
  headers, and plan.js's ACTION_GROUPS/CHECKS/BASES/UPLOAD_FILES/wait limits equal `plan_design`'s.
- `test_plan_options.py` (gap fixes): every action and check through validation, codegen and
  code_check; waits; upload safety; a real run on a local page. `test_inspector.py`: local shop page
  with href-less and hover-only buttons. `chromium_check.chromium_launches()`: browser tests skip
  unless Chromium really starts.
- `uv run` fails on this Windows machine because `.venv` is a Linux venv (from WSL/Docker)
  it can't delete. Don't delete it; run tests with
  `UV_PROJECT_ENVIRONMENT=<scratchpad>/venv uv run --frozen pytest`.
- The user's own instance often runs on :8000 (WSL/Docker) with `OLLAMA_MODEL=qwen2.5:7b-instruct`
  (`.env`); host Ollama has `qwen2.5:7b-instruct` and `qwen2.5:3b`, not `qwen2.5-coder:7b`.
  For live checks use other ports and a scratch `DATA_DIR`. The local Playwright Chromium
  (build 1248) doesn't match the locked Playwright, so a real runner needs `playwright install`.
- No Ollama in tests; 7 tests start headless Chromium (skipped if it isn't installed).

## 9. Conventions observed

- Short docstrings in plain English on every function; comments explain *why*.
- Problems are lists of dicts with a `level`; UI renders them. Errors block, warnings don't.
- Everything saved is versioned, never overwritten; restore = new version.
- Model output: JSON schema via Ollama `format`, one retry on unreadable JSON, usage
  summed across attempts, failures logged with usage.
- Each step: plan → approval → build → `docs/phase2-stepN-*.md` → tests + live check →
  update `docs/checklist.md`. Commit messages: "Add Phase 2 step N: ...".

## 10. What's next (from `docs/checklist.md`)

The project is feature-complete. `architecture.md` describes the final design, with "Rate limits",
"What changed since Phase 1", "Design decisions" and "Limitations" (the automationexercise.com gap
list was folded into it and deleted; it is in git history, commit `3c8f1c6`). Tests across several
pages are out of scope by decision (one page per plan). Left: rehearse and record the demo on the
practice site (including a version diff and a restore), export the submission evidence from `data/`
(with the hardware named next to the usage log), and rebuild and try the Docker images.
