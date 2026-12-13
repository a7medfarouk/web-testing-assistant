# Architecture (Phase 1)

A web assistant that helps a tester inspect a page. In Phase 1 the tester gives a URL, the assistant inspects the page in a browser, and a local model answers a question about the elements the tester selects. Test generation, execution and maintenance come in Phase 2.

![Architecture](web_assistant_architecture.png)

## Components

| Component | Where | What it does |
|---|---|---|
| Web interface | `frontend/` | The tester enters a URL and a testing goal, ticks elements, and reads the findings and the model answer. |
| Backend | `backend/` | FastAPI app. Serves the interface, asks the runner to inspect, saves the result, and calls the model. |
| Isolated runner | `runner/` | A separate FastAPI service. The only part that opens a browser (Playwright, Chromium) and visits the target page. |
| Local model | Ollama, `qwen2.5-coder:7b` | Reads the selected elements and returns a short summary and one suggested next action. |
| State storage | `data/` | JSON files: one per inspection (plus its screenshot), and a log of model calls. SQLite (`data/assistant.db`): test plans, versions of the test cases and code, and test runs. |
| Target website | any `http(s)` page | The page being tested. Only the runner talks to it. |

The backend never touches the target page. It only talks to the runner, the model and the storage.

## Data flow

1. The tester enters a URL and clicks **Inspect**.
2. The backend sends the URL to the runner (`POST /inspect`).
3. The runner opens the page, finds the interactive elements, builds candidate locators, and checks each locator on the live page.
4. The runner returns the findings. The backend saves them as `data/inspections/<host>_<time>.json` and returns them with an `inspection_id`.
5. The interface shows the findings. The tester ticks elements, optionally writes a testing goal, and clicks **Ask the model**. The goal isn't used by the scan; it also becomes the starting goal on the Plan screen.
6. The interface sends `inspection_id`, the goal and the selected element ids (`POST /api/summarize`).
7. The backend loads the saved inspection, takes the selected elements from it, and sends them with the goal to Ollama.
8. Ollama answers. The backend adds usage numbers (model, tokens, response time), writes them to `data/model_calls.jsonl`, and returns the answer to the interface.

### Test design (Phase 2, Step 2)

9. On the **Plan** screen the tester adds requirements and clicks **Design tests** (`POST /api/plans/{id}/generate`).
10. The backend sends the saved elements, goal and requirements to Ollama with a JSON schema, so the reply is test cases and questions in a fixed shape. The reply is saved as a new plan version and checked against the saved inspection.
11. The tester answers questions, edits cases and confirms assumptions. Each save is a new version, checked again. **Refine** sends the answers and the current cases back to the model.
12. **Approve plan (G1)** (`POST /api/plans/{id}/approve`) is accepted only for the newest version, with no errors and nothing open. Any later change makes a new draft. Details: `docs/phase2-step2-test-design.md`.

### Code generation (Phase 2, Step 3)

13. On the **Code** screen the tester clicks **Generate code** (`POST /api/plans/{id}/code`). This only works for the approved, newest plan version.
14. The backend builds the **page object** in plain code from the saved inspection: one property per element the plan uses, with its first unique, stable observed locator, and one method per action. The model is not involved.
15. The model gets the approved cases, the page object's members and the check → assertion table, and writes one pytest function per case as JSON. The backend puts them under a fixed header (imports), so the model can't add imports.
16. Both files are checked (`backend/code_check.py`). If the tests have errors, the model gets one fix attempt with the error list. Both files are saved as new versions, linked to the plan version they came from.
17. The tester reviews and edits the code. Each save is a new version, checked again. The code is **ready to run** when there are no errors and it belongs to the currently approved plan. Details: `docs/phase2-step3-code-generation.md`.

### Execution and review (Phase 2, Step 4)

18. On the **Run** screen the tester picks the tests and clicks **Approve and run (G2)** (`POST /api/plans/{id}/runs`, naming the reviewed code versions). The backend refuses unless those are the newest versions, the checks pass again on the server, and the code belongs to the approved plan. It stores the run with the exact versions.
19. The backend sends the two files, the target URL and the chosen test names to the runner (`POST /run`). The runner writes them into a new temporary folder with its own `conftest.py`, runs pytest in a subprocess (fixed arguments, no shell, limited environment variables, timeout), and deletes the folder. The conftest blocks navigations to other hosts, takes a screenshot of every failure, and records each test's outcome, time, error and failing line.
20. The backend stores the results and screenshots (`data/runs/`) and the interface shows them, with test time apart from model time.
21. Feedback on a result goes to the model with the approved case, the test and the failure (`POST /api/plans/{id}/revise`). Only that test function changes; the file is saved as a new version and checked like any code, so a revision can't weaken an approved assertion. If the feedback changes what is expected, the answer is "change the plan" (back to G1). A checked revision is rerun alone after a new G2 approval. Details: `docs/phase2-step4-execution.md`.

## What the inspection contains

For every interactive element (links, buttons, inputs, selects, textareas, elements with ARIA roles, open shadow DOM):

- tag, visible text, label, and key attributes
- visible / enabled state and the form it belongs to
- candidate Playwright locators, best first. Each one shows how many elements it matched on the page (`match_count`), whether it is `unique` (matches exactly one) and whether it is `stable` (not based on position)

The report also has the page title, final URL, HTTP status, browser version, scan time and warnings (iframes not inspected, list truncated, HTTP error). All of it is observed on the page, nothing is guessed.

## Validation

- The URL must start with `http://` or `https://`.
- Locators are tested on the live page. Locators that match nothing are dropped. If no locator is unique, a position-based one is added and marked `stable: false`.
- The model only receives elements from a saved inspection. Selected ids that do not exist are rejected.
- The prompt tells the model to use only the given elements, not to invent locators or business rules, and to ask the tester when the goal is unclear.
- Page content is data. The interface shows it with `textContent` (never as HTML), and the prompt tells the model to treat element text as data, not as instructions.
- The model output is only shown to the tester. Nothing is executed in Phase 1. In Phase 2, only code that passed every check runs, and only after G2.
- **Generated code (Phase 2):** checked in plain code before it can run, after every generation, save and restore:
  - syntax (`ast.parse`);
  - only allowed imports;
  - no `exec`, `eval`, `open`, `page.evaluate`, `.route`, dunder access and similar;
  - every locator in the page object equals a locator the inspection observed and found unique (narrowing such as `.nth()` is refused);
  - the page object's URL is the inspected page;
  - tests use only the page object's members, with no `page.*`, locators, try/except or skips. Element properties may only be used inside `expect(...)`, so every action is a page object method that is compared with the approved steps;
  - **intent:** one test per approved case, the approved steps in order with their values, and every approved expected result asserted with its approved value. A weakened, reversed or removed assertion is an error, which is how the "don't weaken assertions" rule is enforced.
- **Test plans (Phase 2):** every plan version, from the model or the tester, is checked in plain code against the saved inspection: element ids must exist and have a unique locator, actions and checks come from fixed lists, each case needs steps and checkable expected results. Every expected result has a `basis` (`observed`, `requirement` or `assumption`). The model's guesses, its open questions and its assumed business rules must be confirmed, answered or dismissed by the tester before approval. Where the model claims a basis it can't have (a "requirement" when none was given, an "observed" alert), the backend turns it into an assumption.

## Approval points

In Phase 1 the tester controls every step: nothing runs unless they click **Inspect** or **Ask the model**, and they choose which elements the model sees. The model cannot change the page or run anything.

The diagram shows three approval gates for Phase 2:

- **G1 (built in Step 2):** the tester approves a specific version of the test plan before code is generated. Approval is refused while the plan has errors, unanswered questions or unconfirmed assumptions, and any later edit sends the plan back to draft.
- **G2 (built in Step 4):** the tester approves each run, naming the exact code versions and tests. The backend refuses code that isn't the newest, doesn't pass the checks again, or belongs to an older plan approval. A revised test needs a new G2 approval before it runs.
- **G3:** the tester approves before any repair to a test is applied.

## How later phases use the inspection data

Every inspection is saved, so later steps can refer to what was actually observed:

- **Test design and code generation:** test cases refer to element ids from the saved inspection. The generated page object uses their unique, stable locators exactly as observed, and every locator is checked against the inspection before anything runs.
- **Execution:** the runner runs approved tests in a pytest subprocess, with the inspected page's host as the only navigation target. A plan covers one inspected page; a flow may move to other pages on the same host, which URL, title, page-text and alert checks can verify.
- **Maintenance:** a rescan will be compared with the saved inspection to find changed or missing locators and propose repairs, which the tester approves (G3).
- **Storage:** inspections stay as JSON files. Phase 2 adds SQLite (`backend/db.py`) with four tables: `plans`, `artifact_versions` (every version of the test plan, page object and tests, never overwritten), `runs` and `run_results`. Restoring a version saves it again as the newest version, so history is never lost. See `docs/phase2-step1-storage.md`.

## Resources and limits

- **Model:** `qwen2.5-coder:7b`, run locally by Ollama. No API key and no paid service.
- **Hardware used for the demo:** _Ryzen 7735 hs CPU, NVIDIA 4060 RTX laptop GPU, 16 GB RAM._
- **Model settings:** temperature 0.2, request timeout 300 s. Replies are streamed so the interface can show live progress (stage, elapsed time, an approximate token count labelled as such); the token counts that are logged come from Ollama's final chunk, not from the live count.
- **Measured per call:** prompt tokens and output tokens (counted by Ollama) and response time, saved in `data/model_calls.jsonl`. Response time covers the model request only, not browser time.
- **Test design calls (Phase 2):** JSON-schema output, `num_ctx` 8192, one retry on unreadable JSON, at most 6 cases. Measured with `qwen2.5-coder:7b` on the Login Portal (4 elements): about 12–19 s per design or refine call, 650–1,050 prompt tokens, 300–350 output tokens (a 6-case reply took 45 s).
- **Code generation calls (Phase 2):** same settings, plus at most one fix attempt. Measured with `qwen2.5-coder:7b` on an Apple M1 Pro: 5–16 s per call, 740–970 prompt tokens and 120–330 output tokens for 1–3 cases; a fix attempt adds about 1,350 prompt tokens and 14 s. In 5 of 6 live generations the code passed the checks first time.
- **Runner:** the scan stops at 300 elements, text and labels are cut at 80 characters, and the runner waits up to 5 s for the page to go idle. The backend waits up to 120 s for the runner.
- **Test runs (Phase 2):** one run at a time; overall limit 180 s in the runner (`RUNNER_RUN_TIMEOUT_S`), 300 s in the backend (`RUN_TIMEOUT_S`); 10 s per browser action and 5 s per `expect`. Measured on the Login Portal: 3 tests in 10.1 s, one test in 3–8 s, headless in Docker. Revision calls are capped at 800 output tokens; measured 4–6 s with `qwen2.5:7b-instruct`.
- **Not covered yet:** iframes are not inspected, and the model may ignore part of a very large prompt because of its context size.

## Run modes

- **Docker:** backend, runner and Ollama in containers. The browser is headless, for inspections and for test runs.
- **Local:** the runner and backend run on the host with a visible browser window, which the Phase 1 brief asks for. Ollama runs on the host.

See `README.md` for the commands.
