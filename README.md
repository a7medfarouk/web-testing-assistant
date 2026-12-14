# Web Testing Assistant

A human-in-the-loop assistant that helps a tester inspect a web page, design test cases, generate Playwright code, run approved tests and maintain them when the page changes. Built for the *Generative AI for Software Testing* course project.

**Current status: Phase 2, step 6 of 8.** Phase 1 (architecture and guided inspection) is submitted. Phase 2 has storage (step 1), collaborative test design with approval gate G1 (step 2), Page Object Model code generation with checks and review (step 3), execution with approval gate G2, results, feedback and reruns (step 4), and assisted maintenance with approval gate G3: rescan, compare, locator repairs, plus a practice site to demo it on (step 5), and version history with diffs and restores, page and session averages of model time, and a cache of identical model requests (step 6). The demo rehearsal comes next. See [Status](#status) and [`docs/checklist.md`](docs/checklist.md).

## Architecture

![Architecture](web_assistant_architecture.png)

| Component | Folder | Role |
|---|---|---|
| Web interface | `frontend/` | Plain HTML/CSS/JS. The tester enters a URL and a testing goal, then reviews the findings. |
| Backend | `backend/` | FastAPI on :8000. Serves the UI and forwards requests to the runner. Will orchestrate the model and enforce approvals. |
| Runner | `runner/` | FastAPI on :8001. The only process that controls the browser (Playwright, Chromium). |
| Local model | `ollama/` | Ollama serving `qwen2.5-coder:7b`. |
| State storage | `data/` | JSON files for inspections, SQLite (`data/assistant.db`) for test plans, versions of the test cases and code, and test runs. |

Page content is treated as data, never as instructions. The UI renders it with `textContent` only.

## Run it

### Docker (everything, headless browser)

```bash
docker compose up --build
```

Open http://localhost:8000.

| Service | What it does |
|---|---|
| `backend` | Serves the UI and the `/api/inspect` endpoint on :8000 |
| `runner` | Headless Chromium via Playwright on :8001 (internal) |
| `ollama` | Ollama server. The model store is the host's `~/.ollama` (bind mount) |
| `ollama-pull` | One-shot: pulls the model only if the store doesn't have it |
| `ollama-warmup` | Keeps the model loaded so the first prompt is fast |

To inspect an app running on your machine, use `http://host.docker.internal:PORT`, not `localhost`.

### Local (visible browser)

The course brief asks for a visible browser, which a container can't show. Run the runner and backend on the host instead (needs Python 3.14 and [uv](https://docs.astral.sh/uv/)):

```bash
uv sync
uv run playwright install chromium

uv run uvicorn runner.server:app --port 8001     # terminal 1 (don't use --reload on Windows)
uv run uvicorn backend.main:app --port 8000      # terminal 2
```

Open http://localhost:8000. The browser window opens because `RUNNER_HEADLESS` is not set.

The backend talks to Ollama at `http://localhost:11434` by default (the Ollama app on your machine). If you use the Ollama container from `docker compose` instead, set `OLLAMA_URL=http://localhost:11435`.

To try the inspector alone:

```bash
uv run python runner/inspector.py https://example.com            # optional: --headless
```

Reports are saved to `inspection_results/`.

## Configuration

Copy `.env.example` to `.env` to override the defaults.

| Variable | Default | Meaning |
|---|---|---|
| `OLLAMA_MODEL` | `qwen2.5-coder:7b` | Model to pull, warm up and call |
| `OLLAMA_HOME` | `~/.ollama` | Folder holding the Ollama model store |
| `BACKEND_PORT` | `8000` | Host port for the UI and API |
| `OLLAMA_PORT` | `11435` | Host port for Ollama (11435 avoids clashing with a host install) |
| `RUNNER_URL` | `http://localhost:8001` | Where the backend finds the runner (set by Docker) |
| `OLLAMA_URL` | `http://localhost:11434` | Where the backend finds Ollama (set by Docker) |
| `RUNNER_HEADLESS` | unset | `true` runs Chromium without a window (set by Docker) |
| `DATA_DIR` | `data/` | Folder for inspections, the model log and the database |
| `DB_PATH` | `data/assistant.db` | SQLite database file (point it outside OneDrive if syncing locks it) |

No API keys are used. The model runs locally.

While the model works, each screen shows its progress: the stage (e.g. "Fixing the tests"), the elapsed time and an approximate count of tokens streamed so far. The exact token counts from Ollama are shown when the call ends.

## What the inspection returns

For each interactive element (links, buttons, inputs, selects, textareas, ARIA widgets, open shadow DOM, and script-driven elements with `onclick`, `tabindex` or a pointer cursor, such as an `<a>` with no `href`):

- tag, visible text (icon-font characters removed), label, key attributes, visibility and enabled state, parent form
- how a script-driven element was found (`found_by`, shown as **clickable?**), and whether it sits in a hidden area such as a hover overlay (`clipped`, shown as **inside a hidden area**)
- candidate Playwright locators, best first. Each one is run against the live page and marked `unique` (matches exactly one element) and `stable` (not position-based)
- page-level warnings: HTTP errors, iframes not inspected, truncated element lists

Everything is observed on the page, nothing is guessed.

## Designing tests (Plan screen)

After an inspection, open **Plan** in the stage bar:

1. Check the goal and add any requirements you know (e.g. "a wrong password shows an alert saying validation failed").
2. **Design tests**: the local model suggests up to 6 cases using only the inspected elements, and asks questions where the expected behaviour isn't clear.
3. Answer or dismiss the questions, edit the cases, and **Confirm** the model's assumptions (yellow); **Undo** takes a confirmation back. Use **Refine plan** to send your answers and edits back to the model (what you confirmed stays confirmed), **Save changes** to keep your edits, or **Discard changes** to go back to the last saved version.
   Steps use 13 actions (fill, type, clear, press, select, upload a sample file, click, double-click, hover, check, uncheck, focus, blur). Expected results use 25 checks: state (visible, enabled, checked, focused, …), content (text, value, attribute, CSS class), the browser's own validation message, the page's URL, title and text, and browser alerts. Each expected result can **wait up to N seconds** (default 5, at most 60). Details: [`docs/phase2-gaps-inspector-and-plan-options.md`](docs/phase2-gaps-inspector-and-plan-options.md).
4. **Approve plan (G1)** once nothing is red or yellow. Every save is a new version, and editing an approved plan makes a new draft.

Details: [`docs/phase2-step2-test-design.md`](docs/phase2-step2-test-design.md).

## Generating code (Code screen)

Once the plan is approved, open **Code**:

1. **Generate code.** The page object is built in plain code from the saved inspection, so every locator is one that was observed and found unique. The local model writes one pytest test per approved case, using only the page object. If the checks find errors in the model's tests, it gets one attempt to fix them.
2. **Review.** The locators table shows which element each property stands for (hover a row to see it on the page). The editor (CodeMirror, or a plain editor when offline) has a tab per file, and each problem jumps to its line.
3. **Edit and Save and check.** Every save is a new version and is checked again: syntax, allowed imports, no unsafe calls, locators against the inspection, tests use only the page object, and **intent**: every approved step and expected result is in the tests with its approved value. A weakened or removed assertion is an error.
4. **Ready to run** means no errors and the code belongs to the currently approved plan. If the plan changes, the code is marked out of date until you approve the plan again and regenerate.

Details: [`docs/phase2-step3-code-generation.md`](docs/phase2-step3-code-generation.md).

## Running tests (Run screen)

Once the code is ready, open **Run**:

1. Tick the tests to run and click **Approve and run (G2)**. This records exactly which code versions you approved. The runner then runs them **headless** in a fresh temporary folder, with no inherited environment and a 120 s limit, and it may only load pages from the inspected site.
2. Each test shows pass/fail, its time, a **screenshot**, a **video** and the failure details. The run's test time is shown separately from model time.
3. For a failed test, choose:
   - **Real bug in the page:** the failure is recorded and the test stays as it is;
   - **The test is wrong:** write what should change. The model proposes a revised case. Every change to what the test checks is listed, and you confirm the changes, approve the plan (G1) and the code is generated again.
4. **Approve and rerun (G2):** run everything again or only the affected test. Old runs stay in the history.

**Recent inspections** on the Inspect screen reopens a saved inspection with its plan, code and runs, for example after a reload.

Details: [`docs/phase2-step4-execution.md`](docs/phase2-step4-execution.md).

## Maintaining tests (Maintain screen)

When the page changed, open **Maintain** and click **Rescan page**:

1. The assistant inspects the page again and compares every element with the inspection the code uses. This is plain code, no model: it scores id, name, test id, label, text, placeholder, type, link, form and position.
2. Each element the tests use is **unchanged**, **locator changed** (a repair is proposed, with the evidence: what matched and what changed), **ambiguous** (you pick the right candidate, or "none of these") or **missing**. New elements are listed too. The old and new screenshots are shown side by side, with the element boxed.
3. **Approve repairs (G3)** changes only the repaired locator lines, in a new page object version. The plan and the tests file stay as they are, so what the tests check can't change.
4. **Rerun the affected test** opens the Run screen with those tests ticked. Running them is still your approval (G2).

**Practice site:** a login page in two versions to try this on.

```bash
uv run uvicorn practice.server:app --port 8002     # then inspect http://127.0.0.1:8002/
```

Switch between v1 and the changed v2 at http://127.0.0.1:8002/admin. v2 renames the username field, moves the "Sign in" name to a new header button (the ambiguous case), removes "Remember me" and adds a link. In Docker the `practice` service runs it: inspect `http://practice:8002/`.

Details: [`docs/phase2-step5-maintenance.md`](docs/phase2-step5-maintenance.md).

## Versions and model usage

**History:** the **History** button in the Plan tab (test plan) and in the Code tab (page object and tests) lists every version, with its source (model, tester, generator, repair, restore), note and the runs that used it.
- Click a version to compare it with the one before it, or pick any two.
- The diff is coloured, with line numbers. For plan versions, a summary says what changes for the tests, and marks what removes or loosens a check.
- **Restore** saves an older version again as the newest one; nothing is deleted. A restored plan is a draft that needs your approval (G1). Restored code is checked before it can run.

**Usage bar** (under the stage buttons, on every tab): the average model response time for this page and for this session (since the backend started), apart from browser time (scans and tests). Click it for every model call on the page, with its tokens and time.

**Every usage line says what it was:**
- **FRESH:** the model was called;
- **REUSED:** an identical request was answered from the cache, with no model time; the line shows the original call's time;
- **STORED:** a saved result shown again after a reload, with no new call.

A reused answer has **Ask again (fresh call)**, which skips the cache. Averages count fresh calls only. A token count Ollama didn't report says "not reported by Ollama".

Details: [`docs/phase2-step6-versioning.md`](docs/phase2-step6-versioning.md).

## Saved data

Everything the assistant saves goes to `data/` (a mounted folder in Docker):

- `data/inspections/<host>_<timestamp>.json`: every inspection, exactly as the runner returned it. The model only ever sees elements from these files.
- `data/model_calls.jsonl`: one line per model call with the model, prompt and output tokens, and response time. Token counts come from Ollama. Test-design calls also record `purpose` (`plan_design` / `plan_refine`), the plan and version, and the number of attempts. Code calls record `purpose` `code_generate` / `code_fix`, the plan version and how many errors were left after the call. Revisions from run feedback record `purpose` `run_revise`, the run and the case. Every line records the backend `session` and whether the answer was `reused` from the cache; code calls record the `tests_version` they produced.
- `data/runs/<run id>/<test>.png` and `.webm`: the screenshot and video of every test in a run. Not tracked in git.
- `data/inspections/<host>_<timestamp>.png`: the page screenshot taken during that inspection.
- `data/assistant.db`: SQLite database, created on startup. Holds test plans, every version of the test cases and code (never overwritten, so versions can be compared and restored), test runs, rescans, and the cache of model answers. Not tracked in git. Details: [`docs/phase2-step1-storage.md`](docs/phase2-step1-storage.md).

## Tests

```bash
uv sync            # once, installs pytest (dev dependency) and pytest-playwright
uv run pytest      # runs tests/ with a temporary data folder; the real data/ is not touched.
                   # A few tests start headless Chromium on a local page (skipped if it isn't installed).
```

## Status

| Area | State |
|---|---|
| Page inspection (elements, labels, attributes, locators) | Done |
| Web UI (URL, goal, findings table, filter, element selection) | Done |
| Docker setup (backend, runner, Ollama, model pull/warmup) | Done |
| Saving inspections | Done |
| Model call over the selected elements, with token and timing logs | Done |
| Design document (`architecture.md`) | Done |
| Storage for plans, versions and runs (SQLite + API) | Done (Phase 2, step 1) |
| Collaborative test design: model-suggested cases, questions, editor, validation, approval G1 | Done (Phase 2, step 2) |
| Playwright code with POM: generated page object, model-written tests, checks, code review | Done (Phase 2, step 3) |
| Execution: approval G2, isolated headless runs, screenshots, videos, feedback, revision, reruns | Done (Phase 2, step 4) |
| Maintenance: rescan, compare, evidence-backed locator repairs, ambiguity questions, approval G3, practice site | Done (Phase 2, step 5) |
| Version history (diff, restore), page and session model-time averages, cache of identical model requests | Done (Phase 2, step 6) |
| Demo rehearsal on the practice site | Phase 2, step 7 |

## Project layout

```
backend/    FastAPI app (main.py), config.py, model_client.py, storage.py (inspection files), db.py (SQLite),
            plan_design.py (test case format, prompt, validation),
            codegen.py (page object, test prompt), code_check.py (checks on the generated code),
            run_review.py (intent changes, revision from feedback),
            maintenance.py (rescan comparison, locator repairs), usage.py (model usage and timing)
frontend/   index.html, style.css, app.js (Inspect screen), plan.js (Plan screen), code.js (Code screen),
            run.js (Run screen), maintain.js (Maintain screen), history.js (version history panel)
practice/   server.py and pages/: the two-version practice site (port 8002)
runner/     server.py (API), inspector.py (page inspection), executor.py (isolated test runs)
ollama/     pull-model.sh, warmup.sh
data/       saved inspections and the model usage log
docs/       design documents, one per Phase 2 step, and checklist.md (project progress)
tests/      pytest tests for the backend
```
