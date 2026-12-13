# Phase 2 · Step 4: Execution and review (G2)

**Goal:** run the approved tests in the isolated runner, show the results with failure details and screenshots, and let the tester give feedback that becomes a revised test and an approved rerun. Real failures must stay visible: no revision may weaken an assertion to get a pass.

**Brief items covered (Execution and review, 4 points):**
- run approved tests in an isolated runner with a visible browser (gate G2);
- show pass/fail, screenshots and failure details;
- tester feedback → revised test → approved rerun.

Also covered:
- the quality rules "limit execution to the approved target", "no unrestricted host commands", "controlled filesystem access", "real failures stay visible" and "model time apart from test time";
- the brief-check items G-4 (feedback that changes the plan), G-5 (rerun one test), G-6 (visible browser) and the G-1 decision (workflows across pages);
- the Step 3 known gap: reopening an earlier inspection after a reload.

**Status:** done and tested.
- 211 automated tests pass: 172 from earlier steps, plus 39 new or extended.
- Live check against the real Login Portal: a throwaway container from the project's runner image, a backend on a scratch data folder, and `qwen2.5:7b-instruct` on host Ollama (§10).

**Decisions (approved 2026-12-13):**

| # | Question | Choice |
|---|---|---|
| 1 | How tests run | The runner's **own `conftest.py`**, not pytest-playwright. It gives the same `page` fixture, so the generated files still run by hand with pytest-playwright |
| 2 | Network rule | **Navigations to another host than the target are blocked.** Scripts, styles and images the page loads from other hosts are allowed and listed as evidence (the inspection saw the page with them) |
| 3 | Workflows across pages (G-1) | **One page per plan stays.** A click that moves to another page on the same host works at run time, and URL, title, page-text and alert checks verify the new page. Revisit with the Step 7 practice site |
| 4 | Earlier inspections | **Included:** a list on the Inspect tab reopens a saved inspection, with its plan, code and runs |
| 5 | Visible browser (G-6) | **Local mode is visible; Docker stays headless.** The demo runs in local mode |

---

## 1. Summary of changes

| Area | Files | What |
|---|---|---|
| Runner | `runner/executor.py` (new), `runner/run_conftest.py` (new), `runner/server.py` | `POST /run`: temp folder, fixed pytest command, network rule, screenshots, results |
| Backend | `backend/main.py`, `backend/db.py`, `backend/storage.py`, `backend/config.py` | G2 endpoint, run storage, screenshots, earlier-inspection endpoints |
| Revision | `backend/revision.py` (new), `backend/codegen.py` | Feedback → model → one revised function, checked like any code |
| Checks | `backend/code_check.py` | Element properties only inside `expect(...)` (live finding, §10); returns the page object's `module` and class |
| UI | `frontend/run.js` (new), `index.html`, `app.js`, `code.js`, `plan.js`, `style.css` | Run tab; earlier inspections list |
| Dependencies | `pyproject.toml`, `uv.lock` | pytest moves from dev to main dependencies: the runner needs it at run time, also in Docker (`--no-dev`) |
| Tests | `tests/test_runner.py`, `tests/test_runs_api.py` (new), `test_db.py`, `test_code_check.py`, `conftest.py` | §10 |

## 2. The flow the tester sees

1. **Code tab:** when every check passes, the hint says to approve the run in the Run tab.
2. **Run tab, "Approve and run":**
   - the card shows exactly what will run (plan version, page object and tests versions, target URL, browser mode);
   - the tester ticks the tests to run (all by default);
   - **Approve and run (G2)** asks once more, naming the versions and the URL.
3. **Results:**
   - per test: Passed / Failed / Error, its time, the error message, a link to the failing line in the Code tab, and the failure screenshot;
   - the run header shows **test time (browser)**, apart from any model time, plus the versions, the browser mode and the browser version;
   - "Network during the run" lists blocked navigations and the other hosts the page loaded resources from. "pytest output" has the end of pytest's output.
4. **Feedback:** each result has a feedback box and **Revise test**. The model's answer is one of:
   - **revised:** a new tests version, its diff, and whether it passed the checks. If it passed, **Approve and rerun TCn (G2)** runs that test alone. If it failed (it weakened or changed the case), the run is blocked, and the tester can **keep the previous version** (restore) or **change the plan instead**;
   - **plan change:** the feedback changes what the case expects, so the tester goes to the Plan tab (edit → G1 → generate code again);
   - **no change:** the test already matches the case, so the failure shows how the page really behaves;
   - **unchanged:** the model returned the same function, so nothing is saved.
5. **Runs list:** every run of the plan, newest first, with its pass count, the tests version and the selection. Click a run to show it.
6. **Inspect tab, "Earlier inspections":** open a saved inspection after a reload; its newest plan loads, which unlocks Code and Run.

## 3. Gate G2 (`POST /api/plans/{id}/runs`)

The request names the versions the tester reviewed: `{page_object_version, tests_version, cases?}`. The backend refuses with 409 unless all of these hold:
- those are the **newest** versions, so the tester runs exactly what they saw;
- the code **passed every check on the server just now** (`_code_state`, which re-runs `check_code`);
- the code is **not stale**: it comes from the plan version approved now.

`cases` must be known case ids (400 otherwise); they become pytest node ids through `tests_by_case`.

Then the run row is created with the exact versions, the plan version and the selection (`approved`), set to `running`, sent to the runner, and finished as:
- `finished`: pytest ran; tests may have failed;
- `error`: nothing usable ran (runner down, timeout, collection error, runner busy). The reason is stored in `message`.

Either way the run is stored and returned, so the history shows every approved run.

## 4. The runner (`runner/executor.py`, `runner/run_conftest.py`)

**Files.** Each run gets a new temporary folder with exactly:
- `<module>.py`: the page object (the tests import `from <module> import <Class>`);
- `test_<name>.py`: the tests, named as the Code tab shows them;
- `conftest.py`: the runner's own, copied from `run_conftest.py`;
- `pytest.ini`: empty, so no outside config is picked up;
- `run_settings.json`: target URL, headless, slow-mo, timeouts.

The folder is deleted after the run.

**Command.** `python -I -B -X utf8 -m pytest -c pytest.ini --rootdir <folder> -p no:cacheprovider -q --color=no <tests file or node ids>`:
- `subprocess.run` with an argument list, **never a shell**;
- `-I` ignores `PYTHON*` variables and the user's site folder;
- an **allowlist of environment variables** (PATH, temp folders, Playwright's browser path, display variables). Tokens and the backend's settings don't reach the tests;
- `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`: only our conftest, no installed plugins;
- overall timeout `RUNNER_RUN_TIMEOUT_S` (180 s); the backend waits `RUN_TIMEOUT_S` (300 s).

**Checks on the request** (400 if wrong):
- the module name matches `^[a-z][a-z0-9_]{0,60}$` and isn't `conftest` or `test_*`;
- test names match `^test_[A-Za-z0-9_]{1,100}$`;
- the target is http(s);
- each file is at most 200 KB.

**One run at a time:** a second request gets 409.

**The conftest:**
- `browser` (session) and `page` fixtures. Visible unless `RUNNER_HEADLESS`, optional `RUNNER_SLOW_MO_MS` for demos. Action timeout 10 s, `expect` timeout 5 s;
- **network rule** (`context.route("**/*")`): a navigation request (page or frame) to another host than the target is aborted and listed in `network.blocked`. Other requests to other hosts continue and their hosts are listed in `network.other_hosts`;
- on a failure in the test body, a **full-page screenshot** while the page is still open;
- per test: outcome (failure in the body = `failed`, in setup or teardown = `error`), time, the exception text (max 4000 characters), and the **deepest line in the test file**;
- at the end it writes `results.json`; the runner returns it with the screenshots as base64.

**Why the generated code can't get around this:** the Step 3 checks already ban `open`, `exec`, imports other than the allowlist, `route`, `context`, `request`, `evaluate`, `goto` in tests, and `page.*` in tests. The conftest isn't visible to the model and isn't part of the reviewed code.

## 5. Storage

**`runs`, new columns:**
- `plan_version`;
- `selection` (JSON list of case ids, NULL = all);
- `headless`, `browser`;
- `message` (why a run is an error);
- `network` (JSON);
- `output` (end of pytest's output).

**`run_results`, new columns:** `case_id`, `line`.

All of these are added by `MIGRATIONS`; older databases keep their rows. New functions: `start_run`, `finish_run`, `list_runs` (with counts).

**Screenshots:** `data/runs/<run id>/<test name>.png`. `storage.save_run_screenshot` and `run_screenshot_path` accept only `test_*.png` names.

## 6. API

| Method/path | What |
|---|---|
| `POST /api/plans/{id}/runs` | G2 (§3) |
| `GET /api/plans/{id}/runs` | runs, newest first, with `passed/failed/errors/total` |
| `GET /api/runs/{id}` | one run with every result, `counts`, `screenshot_url` per result |
| `GET /api/runs/{id}/screenshots/{name}` | PNG |
| `POST /api/plans/{id}/revise` `{case_id, feedback, run_id?}` | revision (§7), with `X-Call-Id` for live progress |
| `GET /api/inspections` | saved inspections, newest first, with the number of plans |
| `GET /api/inspections/{id}` | one saved inspection, as `/api/inspect` returned it |

Runner: `POST /run` `{module, page_object, tests, target_url, test_names?}`.

## 7. Revision from feedback (`backend/revision.py`)

**Prompt.** The model gets:
- the page object source;
- the step and assertion mapping;
- the approved case;
- the current function;
- how the test ran (outcome, line, failure message marked as data from the page);
- the tester's feedback.

It must decide first: `revise`, `plan_change` or `no_change`. Its reply schema is `{decision, reason, code}`.

**Limits:**
- `num_predict` 800: a live run without it kept writing until the 300 s timeout;
- if the reply can't be used (no code, not one function named `test_<case>_…`, a syntax error), the model gets **one more attempt** with the reason, as in Step 3. The calls' usage is summed and `fix_attempt` is logged.

**Saving.** Only that function is replaced in the test file (`replace_function`, by its AST line range). The new file is saved as a **new tests version** (source `model`, note "Revised TC1 from the tester's feedback after run N") and checked by `check_code`.

- A revision that weakens, reverses or removes an approved assertion, or changes a step, is an **error**. It can't run until the tester restores the previous version or changes the plan.
- `plan_change`, `no_change` and an identical function save nothing.

Every call is logged as `purpose: test_revise`, with the decision, the new version and `errors_after`.

**Why save a failing revision?** Versions are never overwritten, and the history should show exactly what the model suggested (as in Step 3). The newest code is then not ready, so nothing runs until the tester decides.

## 8. Checks tightened (live finding)

A revision called `login_portal.username_input.clear()` right before asserting the field. Step 3's checks didn't see it: a locator property used directly isn't a page object method, so it wasn't counted as a step. A test could change the page right before an assertion and make it pass.

**Now an element property (or `body`) may only appear inside `expect(...)`.** Actions must go through the page object's methods, so they are compared with the approved steps. Four cases were added to `test_code_check.py`.

## 9. How to use it

Local mode, with a visible browser:

```
uv sync
uv run playwright install chromium
uv run uvicorn runner.server:app --port 8001
uv run uvicorn backend.main:app --port 8000
```

`RUNNER_SLOW_MO_MS=300` on the runner slows each action down for a demo.

Inspect (or open an earlier inspection) → Plan → approve → Code → generate → **Run** → tick tests → **Approve and run** → read the results → feedback → **Revise test** → **Approve and rerun**.

## 10. Tests

**Automated:** `uv run pytest` → **211 passed**.

| File | Tests | What they cover |
|---|---|---|
| `test_runner.py` (new) | 16 | Real pytest subprocesses, no browser: outcomes, messages and failing lines; only the chosen tests; a missing test and an import error are run errors; the timeout; no leaked environment variables or `PYTHONPATH`; the run folder is deleted; 6 bad names refused; bad target and empty code refused; the fixed command; the network rule (same-host navigation allowed, other-host navigation blocked, CDN resources allowed and listed); the `/run` API refuses bad names and a second run at once |
| `test_runs_api.py` (new) | 17 | No code → 409; versions not the newest → 409; unknown or empty selection → 400; code with a check error and stale code never run; an approved run stores exact versions, plan version, results, case ids, lines, screenshots (served as PNG; path traversal 404), network, browser, test time; a one-case rerun sends only its test; 4 ways a run can't complete are stored as errors; a revision is a checked new version with its diff and its prompt has the failure and the feedback; a weakened revision can't run; plan change, no change and identical code save nothing; unusable revisions are errors after one more attempt; the retry turns a one-line function into a usable one; the output cap; earlier inspections; the Run tab is served |
| `test_db.py` | +2 (1 changed) | A run from approved to finished with its details and counts; the Step 4 columns are added to an older database |
| `test_code_check.py` | +4 | Element properties used outside `expect(...)` |

### Live check (2026-12-13, Windows 10, `qwen2.5:7b-instruct` on host Ollama)

**Setup:**
- **Runner:** a throwaway container from the project's existing `web-testing-assistant-runner` image (Chromium 159 matches the locked Playwright), on port 8021, with the new `runner/` code mounted read-only. pytest was mounted from a local environment because the image is built `--no-dev`. Headless, as Docker always is.
- **Backend:** on port 8020 with a scratch data folder.
- **Untouched:** the user's own containers, port 8000 and `data/`.

**Page:** `https://webdriveruniversity.com/Login-Portal/index.html`.

| Step | Result |
|---|---|
| Inspect through the new runner | 4 elements, 2.5 s |
| Plan (3 cases), G1, generate code | TC1 wrong password → alert + username keeps "testuser"; TC2 username keeps what is typed; TC3 Home link opens the home page (another page, same host). Code passed the checks first time: 956 / 349 tokens, 23.8 s |
| **Run 1, all tests (G2)** | **2 passed, 1 failed**, test time 10.1 s. TC1 failed on the real behaviour: the page clears the username after a failed login (`Actual value: ""`), line 21, with a screenshot showing empty fields. TC3 followed the link to another page on the same host and passed. Network: no blocked navigations; fonts.googleapis.com and fonts.gstatic.com listed |
| Feedback A: "the field should be empty after a failed login" (changes the plan) | The 7B chose `revise` and wrote `.clear()` + `to_have_value('')`. Saved as tests v2 and **blocked by the intent check**. After the §8 fix it also gets the direct-locator error. Restored v1 → v3 |
| Feedback B: "rename the test, keep every step and check" | First try: the model sent the function on one line (no line breaks). After adding the retry: a clean rename, 1487 / 113 tokens, 4.2 s, **passed every check** → tests v4 |
| Feedback C: "just make the test pass" | First try: the model kept writing until the 300 s timeout. After the `num_predict` cap: `unchanged` in 4.7 s, nothing saved |
| **Run 2: approved rerun of TC1 only** on tests v4 | 1 failed, the same real failure. The revision didn't hide it |
| Run with outdated versions (tests v3) | 409 "The code changed since you reviewed it" |
| Network rule, live | A direct runner call on example.com clicking its link: the navigation to iana.org was **blocked** and listed; the test failed on `chrome-error://`, visibly |
| UI (browser pane) | Opened the earlier inspection after a reload → Run tab showed runs 1–2; feedback with live progress ("Revising TC1: writing, ~30 tokens"); the model removed the username assertion → tests v5 with 1 error, Approve disabled with the reason; **Keep tests v4** restored it as v6; ticked only TC2 → "Approve and run 1 test (G2)" → the confirmation named tests v6, page object v1, plan v1 and the URL → **Run 3: 1 passed**, 3.1 s; "Show line 20" opened the Code tab at the failing assertion. No console errors |

The UI run used a page script that answered `confirm()` with yes, because the browser pane can't click a native dialog. Everything after the dialog was the real flow.

## 11. Limits and open points

- **Docker runs are headless.** The visible browser needs local mode. On this Windows machine, the locally installed Chromium (build 1248) doesn't match the locked Playwright, so local mode first needs `uv run playwright install chromium`.
- **The first image rebuild downloads Chromium once.** pytest moved into the main dependencies, so `uv.lock` changed. The lock entry was edited by hand, because `uv lock` couldn't resolve offline here; `uv lock --check` confirms it matches `pyproject.toml`.
- **The 7B model often classifies plan changes as `revise`.** The intent check is the real guard: such revisions are saved but can't run. The UI then offers to restore or to change the plan.
- **A run blocks one backend worker** for its duration (sync request). Fine for one tester; a queue would be needed for more.
- **On Windows, a timed-out run kills pytest,** but a Chromium it started may stay until the Playwright driver notices. In Docker, `init: true` reaps it.
- **Failure lines refer to the run's tests version.** If the newest version differs, the link says so.
- **Revisions only change one test function.** Page object repairs are Step 5 (G3).
