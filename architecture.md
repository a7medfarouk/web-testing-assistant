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
| Practice site | `practice/` | A login page in two versions (port 8002), to demo rescans and repairs. |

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

18. On the **Run** screen the tester ticks tests and clicks **Approve and run (G2)** (`POST /api/plans/{id}/runs`). The backend checks the code again (newest versions, ready, not stale) and records the run with the exact code versions before anything runs.
19. The backend sends the code to the runner (`POST /run`). The runner writes it into a fresh temporary folder with its own `conftest.py`, then runs `python -I -m pytest` headless in a separate process group:
    - minimal environment;
    - page loads limited to the target host;
    - a 120 s timeout;
    - a screenshot and video of every test.
    It returns the JUnit results.
20. The backend saves results, screenshots and videos (`data/runs/`) and shows them. Test time is shown apart from model time.
21. **Feedback** on a failed test:
    - **real bug:** marked, the test is unchanged;
    - **test is wrong:** the model revises that case from the feedback and the failure output (`backend/run_review.py`), as a new plan draft. The expected results' basis is checked against the run output and the feedback.
22. Approving a plan version that changes what the tests do or check (compared with the last approved version) needs the tester to confirm the listed changes. Then the code is regenerated (13–17), and the tester approves the rerun (G2) of all or only the affected tests. Details: `docs/phase2-step4-execution.md`.

### Maintenance (Phase 2, Step 5)

23. On the **Maintain** screen the tester clicks **Rescan page** (`POST /api/plans/{id}/rescan`). The runner inspects the plan's URL again, and the backend saves it as a new inspection.
24. `backend/maintenance.py` compares it with the inspection the code uses now, in plain code with no model. Each old element is scored against the new elements of the same kind, and comes out as:
    - **unchanged**;
    - **changed:** a best candidate scoring at least 0.6 and more than 0.1 ahead of the next one;
    - **ambiguous:** anything else with a candidate;
    - **missing**.
    Every candidate carries its evidence. The comparison is stored in `rescans`.
25. The tester reviews it (screenshots side by side, evidence) and answers every ambiguous element the tests use.
26. **G3** (`POST /api/rescans/{id}/apply`) changes only the repaired locator lines, in a new `page_object` version (source `repair`). The plan and the tests file stay as they are. The rescan stores `id_map` (rescan element → plan element number). From then on, the code checks, code generation and plan validation use the rescan renumbered to the plan's numbers. A used element that is missing stays, marked, so only its own tests fail.
27. The Run screen opens with the affected tests ticked, and their rerun is approved with G2 (18–20). Details: `docs/phase2-step5-maintenance.md`.

**Versions and usage (Phase 2, Step 6):**

28. The History panel (Plan and Code screens) lists every version, shows the diff of any two, and restores an old one as a new version. A restored plan needs G1 again; restored code is checked before it can run (G2).
29. Every model call goes through a cache (`model_cache`). An identical request (same model build, prompt, schema and options) is answered from it without calling the model, and is labelled "reused". "Ask again" skips the cache and replaces the stored answer. Every answer is still validated.
30. `GET /api/usage` reads `data/model_calls.jsonl` and gives the average model response time for the page and for the session, counting fresh calls only. Browser time (scans, runs, tests) is reported apart. Details: `docs/phase2-step6-versioning.md`.

## What the inspection contains

For every interactive element (links, buttons, inputs, selects, textareas, elements with ARIA roles, open shadow DOM, and script-driven elements found by `onclick`, `tabindex` or a pointer cursor, recorded in `found_by`):

- tag, visible text, label, and key attributes
- visible / enabled state and the form it belongs to, and `clipped` when it lies outside an area that hides overflow (e.g. a hover overlay)
- candidate Playwright locators, best first. Each one shows how many elements it matched on the page (`match_count`), whether it is `unique` (matches exactly one) and whether it is `stable` (not based on position)

The report also has the page title, final URL, HTTP status, browser version, scan time and warnings (iframes not inspected, list truncated, HTTP error). All of it is observed on the page, nothing is guessed.

## Validation

- The URL must start with `http://` or `https://`.
- Locators are tested on the live page. Locators that match nothing are dropped. If no locator is unique, a position-based one is added and marked `stable: false`.
- The model only receives elements from a saved inspection. Selected ids that do not exist are rejected.
- The prompt tells the model to use only the given elements, not to invent locators or business rules, and to ask the tester when the goal is unclear.
- Page content is data. The interface shows it with `textContent` (never as HTML), and the prompt tells the model to treat element text as data, not as instructions.
- The model output is only shown to the tester. Nothing is executed in Phase 1.
- **Generated code (Phase 2):** checked in plain code before it can run, after every generation, save and restore:
  - syntax (`ast.parse`);
  - only allowed imports;
  - no `exec`, `eval`, `open`, `page.evaluate`, `.route`, dunder access and similar;
  - every locator in the page object equals a locator the inspection observed and found unique (narrowing such as `.nth()` is refused);
  - the page object's URL is the inspected page;
  - tests use only the page object's members, with no `page.*`, locators, try/except or skips;
  - **intent:** one test per approved case, the approved steps in order with their values, and every approved expected result asserted with its approved value. A weakened, reversed or removed assertion is an error, which is how the "don't weaken assertions" rule is enforced.
- **Test plans (Phase 2):** every plan version, from the model or the tester, is checked in plain code against the saved inspection: element ids must exist and have a unique locator, actions (13) and checks (25) come from fixed lists, each action must fit its element (an upload only on a file input), each case needs steps and checkable expected results, and a wait ("up to N s", 1–60) is the only way to give a result more time. See `docs/phase2-gaps-inspector-and-plan-options.md`. Every expected result has a `basis` (`observed`, `requirement` or `assumption`). The model's guesses, its open questions and its assumed business rules must be confirmed, answered or dismissed by the tester before approval. Where the model claims a basis it can't have (a "requirement" when none was given, an "observed" alert), the backend turns it into an assumption.

## Approval points

In Phase 1 the tester controls every step: nothing runs unless they click **Inspect** or **Ask the model**, and they choose which elements the model sees. The model cannot change the page or run anything.

The diagram shows three approval gates for Phase 2:

- **G1 (built in Step 2):** the tester approves a specific version of the test plan before code is generated. Approval is refused while the plan has errors, unanswered questions or unconfirmed assumptions, and any later edit sends the plan back to draft.
- **G2 (built in Step 4):** the tester approves before generated tests are run. Only the newest code, with no check errors and belonging to the currently approved plan, can be approved, and the run records exactly which versions were approved. Each rerun needs its own approval.
- **Intent changes (Step 4):** approving a plan version that removes, loosens or changes what the approved tests check needs an explicit confirmation of the listed changes, so a test is never weakened to make it pass without the tester seeing it.
- **G3 (built in Step 5):** the tester approves before any repair is applied. Every ambiguous element the tests use must be answered first. The approval changes only locator lines in a new page object version; the plan and the tests file stay as they are, so the test intent is preserved.

## How later phases use the inspection data

Every inspection is saved, so later steps can refer to what was actually observed:

- **Test design and code generation:** test cases refer to element ids from the saved inspection. The generated page object uses their unique, stable locators exactly as observed, and every locator is checked against the inspection before anything runs.
- **Execution:** the runner runs approved tests in its own process (headless, temporary folder, minimal environment, timeout), and page loads may only go to the inspected page's host. In Docker the runner is a separate non-root container without the data volume; run locally, it is a normal process of the user, with the same per-run limits.
- **Maintenance:** a rescan is compared with the inspection the code uses, to find changed, ambiguous, missing and new elements and propose locator repairs with evidence, which the tester approves (G3). Element numbers change on every scan, so an applied rescan stores the mapping to the plan's numbers.
- **Storage:** inspections stay as JSON files. Phase 2 adds SQLite (`backend/db.py`) with six tables: `plans`, `artifact_versions` (every version of the test plan, page object and tests, never overwritten), `runs`, `run_results`, `rescans` (Step 5) and `model_cache` (Step 6). Restoring a version saves it again as the newest version, so history is never lost. See `docs/phase2-step1-storage.md`.

## Resources and limits

- **Model:** `qwen2.5-coder:7b`, run locally by Ollama. No API key and no paid service.
- **Hardware used for the demo:** _Ryzen 7735 hs CPU, NVIDIA 4060 RTX laptop GPU, 16 GB RAM._
- **Model settings:** temperature 0.2, request timeout 300 s. Replies are streamed so the interface can show live progress (stage, elapsed time, an approximate token count labelled as such); the token counts that are logged come from Ollama's final chunk, not from the live count.
- **Measured per call:** prompt tokens and output tokens (counted by Ollama) and response time, saved in `data/model_calls.jsonl`. Response time covers the model request only, not browser time.
- **Test design calls (Phase 2):** JSON-schema output, `num_ctx` 8192, one retry on unreadable JSON, at most 6 cases. Measured with `qwen2.5-coder:7b` on the Login Portal (4 elements): about 12–19 s per design or refine call, 650–1,050 prompt tokens, 300–350 output tokens (a 6-case reply took 45 s).
- **Code generation calls (Phase 2):** same settings, plus at most one fix attempt. Measured with `qwen2.5-coder:7b` on an Apple M1 Pro: 5–16 s per call, 740–970 prompt tokens and 120–330 output tokens for 1–3 cases; a fix attempt adds about 1,350 prompt tokens and 14 s. In 5 of 6 live generations the code passed the checks first time.
- **Runner:** the scan stops at 300 elements, text and labels are cut at 80 characters, and the runner waits up to 5 s for the page to go idle. The backend waits up to 120 s for the runner.
- **Revision calls (Phase 2, Step 4):** about 1,180 prompt / 240 output tokens and 15 s for one case.
- **Rescans (Phase 2, Step 5):** no model; about 1 s for the 5–6 element practice page (the inspection time). The comparison itself takes milliseconds.
- **Reused answers (Phase 2, Step 6):** an identical request is answered from the cache in about 1 ms, with no model time. Reused calls are logged and labelled, and left out of the averages. Measured live: an "Ask the model" call took 8.75 s fresh, then 0.001 s reused.
- **Test runs:** headless Chromium; about 2–7 s per Login Portal test (13 s for two failing tests, which wait for their 5 s check timeouts). Screenshots are about 10–13 KB and videos 20–100 KB per test.
- **Not covered yet:** iframes are not inspected, and the model may ignore part of a very large prompt because of its context size.

## Run modes

- **Docker:** backend, runner and Ollama in containers. The browser is headless.
- **Local:** the runner and backend run on the host with a visible browser window, which the Phase 1 brief asks for. Ollama runs on the host.

See `README.md` for the commands.
