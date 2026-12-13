# Web Testing Assistant

A human-in-the-loop assistant that helps a tester inspect a web page, design test cases, generate Playwright code, run approved tests and maintain them when the page changes. Built for the *Generative AI for Software Testing* course project.

**Current status: Phase 2, step 3 of 8.** Phase 1 (architecture and guided inspection) is submitted. Phase 2 has storage (step 1), collaborative test design with approval gate G1 (step 2), and Page Object Model code generation with checks and review (step 3). Execution (gate G2) and maintenance come next. See [Status](#status) and [`docs/checklist.md`](docs/checklist.md).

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

For each interactive element (links, buttons, inputs, selects, textareas, ARIA widgets, open shadow DOM):

- tag, visible text, label, key attributes, visibility and enabled state, parent form
- candidate Playwright locators, best first. Each one is run against the live page and marked `unique` (matches exactly one element) and `stable` (not position-based)
- page-level warnings: HTTP errors, iframes not inspected, truncated element lists

Everything is observed on the page, nothing is guessed.

## Designing tests (Plan screen)

After an inspection, open **Plan** in the stage bar:

1. Check the goal and add any requirements you know (e.g. "a wrong password shows an alert saying validation failed").
2. **Design tests**: the local model suggests up to 6 cases using only the inspected elements, and asks questions where the expected behaviour isn't clear.
3. Answer or dismiss the questions, edit the cases, and **Confirm** the model's assumptions (yellow); **Undo** takes a confirmation back. Use **Refine plan** to send your answers and edits back to the model (what you confirmed stays confirmed), **Save changes** to keep your edits, or **Discard changes** to go back to the last saved version.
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

1. **Approve and run (G2).** The card shows exactly what will run: plan version, code versions, target URL and browser mode. Tick the tests to run (all by default) and confirm. The backend checks the code again and refuses anything that isn't the newest, checked, current code.
2. **The runner runs it.** Each run gets a temporary folder with the page object, the tests and the runner's own `conftest.py`, then pytest runs with fixed arguments and no shell. Navigations to another host than the inspected page are blocked; other hosts the page loads resources from are listed. Every failure gets a full-page screenshot.
3. **Results.** Pass/fail per test, its time, the error, a link to the failing line, the screenshot, and the network evidence. Test time (browser) is shown apart from model time.
4. **Feedback.** Write what's wrong and click **Revise test**. The model revises only that test; the result is a new, checked version with its diff. If it passes the checks, **Approve and rerun** runs that test alone. A revision that weakens or changes an approved assertion can't run: restore the previous version, or change the plan (G1) if the expected behaviour itself was wrong.
5. **Earlier inspections** (Inspect screen) reopen a saved inspection with its plan, code and runs after a reload.

The runner's browser is visible in local mode and headless in Docker. `RUNNER_SLOW_MO_MS=300` on the runner slows a visible run down for a demo.

Details: [`docs/phase2-step4-execution.md`](docs/phase2-step4-execution.md).

## Saved data

Everything the assistant saves goes to `data/` (a mounted folder in Docker):

- `data/inspections/<host>_<timestamp>.json`: every inspection, exactly as the runner returned it. The model only ever sees elements from these files.
- `data/model_calls.jsonl`: one line per model call with the model, prompt and output tokens, and response time. Token counts come from Ollama. Test-design calls also record `purpose` (`plan_design` / `plan_refine`), the plan and version, and the number of attempts. Code calls record `purpose` `code_generate` / `code_fix`, the plan version and how many errors were left after the call. Revisions from run feedback record `purpose` `test_revise`, the decision and the new tests version.
- `data/inspections/<host>_<timestamp>.png`: the page screenshot taken during that inspection.
- `data/runs/<run id>/<test>.png`: the screenshot taken when a test failed in that run.
- `data/assistant.db`: SQLite database, created on startup. Holds test plans, every version of the test cases and code (never overwritten, so versions can be compared and restored) and test runs. Not tracked in git. Details: [`docs/phase2-step1-storage.md`](docs/phase2-step1-storage.md).

## Tests

```bash
uv sync            # once, installs pytest (the runner uses it too)
uv run pytest      # runs tests/ with a temporary data folder; the real data/ is not touched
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
| Execution: approve and run (G2), results with screenshots, feedback → revision → rerun | Done (Phase 2, step 4) |
| Maintenance, version UI | Phase 2, steps 5–6 |

## Project layout

```
backend/    FastAPI app (main.py), config.py, model_client.py, storage.py (inspection files), db.py (SQLite),
            plan_design.py (test case format, prompt, validation),
            codegen.py (page object, test prompt), code_check.py (checks on the generated code)
            revision.py (test revision from run feedback)
frontend/   index.html, style.css, app.js (Inspect screen), plan.js (Plan screen), code.js (Code screen),
            run.js (Run screen)
runner/     server.py (API), inspector.py (page inspection), executor.py (test runs),
            run_conftest.py (pytest setup written into every run)
ollama/     pull-model.sh, warmup.sh
data/       saved inspections and the model usage log
docs/       design documents, one per Phase 2 step, and checklist.md (project progress)
tests/      pytest tests for the backend
```
