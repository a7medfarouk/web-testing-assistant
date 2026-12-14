# Architecture

A human-in-the-loop assistant for testing a web page. The tester gives a URL, and the assistant inspects the page in a browser. With a local model, the tester then designs test cases (G1), generates Playwright tests with a Page Object Model, runs them (G2) and repairs them after the page changes (G3). Every plan and code version is kept, with diffs and restores. The model's output is never trusted: every plan and every code version is checked in plain code against the saved inspection.

This document describes the final design (Phase 2). [What changed since Phase 1](#what-changed-since-phase-1) lists the differences from the Phase 1 submission, and [Limitations](#limitations) lists what the assistant can't do.

![Architecture](web_assistant_architecture.png)

## Components

| Component | Where | What it does |
|---|---|---|
| Web interface | `frontend/` | The tester enters a URL and a testing goal, ticks elements, and reads the findings and the model answer. |
| Backend | `backend/` | FastAPI app. Serves the interface, asks the runner to inspect, saves the result, and calls the model. |
| Isolated runner | `runner/` | A separate FastAPI service. The only part that opens a browser (Playwright, Chromium) and visits the target page. |
| Local model | Ollama, `qwen2.5-coder:7b` | Answers questions about the selected elements, suggests test cases and questions for the tester, writes the test functions, and revises a case from run feedback. |
| State storage | `data/` | JSON files: one per inspection (plus its screenshot), and a log of model calls. SQLite (`data/assistant.db`): test plans, versions of the test cases and code, and test runs. |
| Target website | any `http(s)` page | The page being tested. Only the runner talks to it. |
| Practice site | `practice/` | A login page in two versions (port 8002), to demo rescans and repairs. |

The backend never touches the target page. It only talks to the runner, the model and the storage.

## Data flow

1. The tester enters a URL and clicks **Inspect**.
2. The backend sends the URL to the runner (`POST /inspect`).
3. The runner opens the page, finds the interactive elements, builds candidate locators, and checks each locator on the live page.
4. The runner returns the findings. The backend saves them as `data/inspections/<host>_<time>.json` and returns them with an `inspection_id`.
5. The interface shows the findings. The tester ticks elements, optionally writes a testing goal, and clicks **Summarize**: the model describes what those elements (or the whole page, if none are ticked) let a tester do and suggests one next step. The goal isn't used by the scan; it also becomes the starting goal on the Plan screen.
6. The interface sends `inspection_id`, the goal and the selected element ids (`POST /api/summarize`).
7. The backend loads the saved inspection, takes the selected elements from it, and sends them with the goal to Ollama.
8. Ollama answers. The backend adds usage numbers (model, tokens, response time), writes them to `data/model_calls.jsonl`, and returns the answer to the interface.

### Test design (G1)

9. On the **Plan** screen the tester adds requirements and clicks **Design tests** (`POST /api/plans/{id}/generate`).
10. The backend sends the saved elements, goal and requirements to Ollama with a JSON schema, so the reply is test cases and questions in a fixed shape. The reply is saved as a new plan version and checked against the saved inspection.
11. The tester answers questions, edits cases and confirms assumptions. Each save is a new version, checked again. **Refine** sends the answers and the current cases back to the model.
12. **Approve plan (G1)** (`POST /api/plans/{id}/approve`) is accepted only for the newest version, with no errors and nothing open. Any later change makes a new draft. Details: `docs/phase2-step2-test-design.md`.

### Code generation

13. On the **Code** screen the tester clicks **Generate code** (`POST /api/plans/{id}/code`). This only works for the approved, newest plan version.
14. The backend builds the **page object** in plain code from the saved inspection: one property per element the plan uses, with its first unique, stable observed locator, and one method per action. The model is not involved.
15. The model gets the approved cases, the page object's members and the check → assertion table, and writes one pytest function per case as JSON. The backend puts them under a fixed header (imports), so the model can't add imports.
16. Both files are checked (`backend/code_check.py`). If the tests have errors, the model gets one fix attempt with the error list. Both files are saved as new versions, linked to the plan version they came from.
17. The tester reviews and edits the code. Each save is a new version, checked again. The code is **ready to run** when there are no errors and it belongs to the currently approved plan. Details: `docs/phase2-step3-code-generation.md`.

### Execution and review (G2)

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

### Maintenance (G3)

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

### Versions and usage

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
- The model's answers are only shown or saved as drafts. Nothing the model writes runs until it has passed the checks below and the tester has approved it.
- **Generated code:** checked in plain code before it can run, after every generation, save and restore:
  - syntax (`ast.parse`);
  - only allowed imports;
  - no `exec`, `eval`, `open`, `page.evaluate`, `.route`, dunder access and similar;
  - every locator in the page object equals a locator the inspection observed and found unique (narrowing such as `.nth()` is refused);
  - the page object's URL is the inspected page;
  - tests use only the page object's members, with no `page.*`, locators, try/except or skips;
  - **intent:** one test per approved case, the approved steps in order with their values, and every approved expected result asserted with its approved value. A weakened, reversed or removed assertion is an error, which is how the "don't weaken assertions" rule is enforced.
- **Test plans:** every plan version, from the model or the tester, is checked in plain code against the saved inspection: element ids must exist and have a unique locator, actions (13) and checks (25) come from fixed lists, each action must fit its element (an upload only on a file input), each case needs steps and checkable expected results, and a wait ("up to N s", 1–60) is the only way to give a result more time. See `docs/phase2-inspector-and-plan-options.md`. Every expected result has a `basis` (`observed`, `requirement` or `assumption`). The model's guesses, its open questions and its assumed business rules must be confirmed, answered or dismissed by the tester before approval. Where the model claims a basis it can't have (a "requirement" when none was given, an "observed" alert), the backend turns it into an assumption.

## Approval points

The tester controls every step: nothing happens unless they click it, and they choose which elements the model sees. The model can't change the page or run anything by itself. Three approval gates (the amber diamonds in the diagram) stand between the model's output and anything that runs or changes:

- **G1:** the tester approves a specific version of the test plan before code is generated. Approval is refused while the plan has errors, unanswered questions or unconfirmed assumptions, and any later edit sends the plan back to draft.
- **G2:** the tester approves before generated tests are run. Only the newest code, with no check errors and belonging to the currently approved plan, can be approved, and the run records exactly which versions were approved. Each rerun needs its own approval.
- **Intent changes:** approving a plan version that removes, loosens or changes what the approved tests check needs an explicit confirmation of the listed changes, so a test is never weakened to make it pass without the tester seeing it.
- **G3:** the tester approves before any repair is applied. Every ambiguous element the tests use must be answered first. The approval changes only locator lines in a new page object version; the plan and the tests file stay as they are, so the test intent is preserved.

## How the saved inspection is used

Every inspection is saved, so later steps can refer to what was actually observed:

- **Test design and code generation:** test cases refer to element ids from the saved inspection. The generated page object uses their unique, stable locators exactly as observed, and every locator is checked against the inspection before anything runs.
- **Execution:** the runner runs approved tests in its own process (headless, temporary folder, minimal environment, timeout), and page loads may only go to the inspected page's host. In Docker the runner is a separate non-root container without the data volume; run locally, it is a normal process of the user, with the same per-run limits.
- **Maintenance:** a rescan is compared with the inspection the code uses, to find changed, ambiguous, missing and new elements and propose locator repairs with evidence, which the tester approves (G3). Element numbers change on every scan, so an applied rescan stores the mapping to the plan's numbers.
- **Storage:** inspections stay as JSON files. SQLite (`backend/db.py`) holds six tables: `plans`, `artifact_versions` (every version of the test plan, page object and tests, never overwritten), `runs`, `run_results`, `rescans` and `model_cache`. Restoring a version saves it again as the newest version, so history is never lost. See `docs/phase2-step1-storage.md`.

## Resources and limits

- **Model:** `qwen2.5-coder:7b`, run locally by Ollama. No API key and no paid service.
- **Hardware:** the demo machine has a Ryzen 7 7735HS CPU, an NVIDIA RTX 4060 laptop GPU and 16 GB RAM. Some timings below were measured on a teammate's Apple M1 Pro; those say so.
- **Model settings:** temperature 0.2, request timeout 300 s. Replies are streamed so the interface can show live progress (stage, elapsed time, an approximate token count labelled as such); the token counts that are logged come from Ollama's final chunk, not from the live count.
- **Measured per call:** prompt tokens and output tokens (counted by Ollama) and response time, saved in `data/model_calls.jsonl`. Response time covers the model request only, not browser time.
- **Test design calls:** JSON-schema output, `num_ctx` 8192, one retry on unreadable JSON, at most 6 cases. Measured with `qwen2.5-coder:7b` on the Login Portal (4 elements): about 12–19 s per design or refine call, 650–1,050 prompt tokens, 300–350 output tokens (a 6-case reply took 45 s).
- **Code generation calls:** same settings, plus at most one fix attempt. Measured with `qwen2.5-coder:7b` on an Apple M1 Pro: 5–16 s per call, 740–970 prompt tokens and 120–330 output tokens for 1–3 cases; a fix attempt adds about 1,350 prompt tokens and 14 s. In 5 of 6 live generations the code passed the checks first time.
- **Runner:** the scan stops at 300 elements, text and labels are cut at 80 characters, and the runner waits up to 5 s for the page to go idle. The backend waits up to 120 s for the runner.
- **Revision calls:** about 1,180 prompt / 240 output tokens and 15 s for one case.
- **Rescans:** no model; about 1 s for the 5–6 element practice page (the inspection time). The comparison itself takes milliseconds.
- **Reused answers:** an identical request is answered from the cache in about 1 ms, with no model time. Reused calls are logged and labelled, and left out of the averages. Measured live: an "Ask the model" call took 8.75 s fresh, then 0.001 s reused.
- **Test runs:** headless Chromium; about 2–7 s per Login Portal test (13 s for two failing tests, which wait for their 5 s check timeouts). Screenshots are about 10–13 KB and videos 20–100 KB per test.
- **On a larger real site** (automationexercise.com, Apple M1 Pro): pages of 16–159 elements scanned in 4.7–8.7 s; plan design took 38–42 s for 6 cases; code calls took 10–24 s each.

### Rate limits

The model runs locally, so there is no provider quota, API key or cost per call. The limits are the machine's and our own:

- **Speed:** a model call takes from about 5 s to 45 s (above). Calls made at the same time share the GPU and wait in Ollama, so the assistant is meant for one tester at a time.
- **Time limits:** 300 s per model call, 120 s per inspection, and 120 s per test run plus any waits beyond 5 s that the approved tests ask for (at most 300 s).
- **Size limits:** 300 elements per scan, text cut at 80 characters, a context window of 8,192 tokens, at most 6 cases per design call, and a screenshot cut at 6,000 px.
- **Retries:** one retry when the model's JSON can't be read, and at most one fix attempt for generated code. Nothing retries in a loop.
- **Repeated requests:** an identical request is answered from the cache, so asking the same thing again costs no model time. "Ask again" forces a fresh call.

## Run modes

- **Docker:** backend, runner, Ollama and the practice site in containers. The browser is headless.
- **Local:** the runner and backend run on the host, and Ollama runs on the host. Inspections open a visible browser window. Test runs are always headless (see [Design decisions](#design-decisions)).

See `README.md` for the commands.

## What changed since Phase 1

Phase 1 inspected a page and made one model call about the selected elements (`POST /api/summarize`). That flow still works. Since then:

- **Added:** test design with G1, Page Object Model code generation with checks, isolated test runs with G2, feedback and revisions, maintenance with G3, version history with diffs and restores, usage averages, a cache of model answers, and a two-version practice site.
- **Annotated page preview:** each inspection saves a screenshot. The interface draws a numbered box over every element, so the tester can pick elements on the page instead of decoding attributes. The Plan and Code screens reuse it to show which element a step uses.
- **Storage:** SQLite (`data/assistant.db`) was added next to the JSON inspection files.
- **Inspector:** it also finds script-driven buttons with no `href` or role (by `onclick`, `tabindex` or a pointer cursor), marks copies hidden in hover overlays, ignores `javascript:` links and strips icon characters from names. Details: `docs/phase2-inspector-and-plan-options.md`.
- **Removed: the scope field.** It limited the scan to part of the page with a CSS selector. The testing goal and the ticked elements already decide what the model sees, so the scan now always covers the whole page.
- **Removed: the 40-element limit** on the elements sent to the model. With nothing ticked, the model gets every element of the inspection.
- **Removed: the hardware field** in the usage log. The hardware is stated once, in [Resources and limits](#resources-and-limits).

## Design decisions

- **Test runs are headless.** The brief asks for tests to run "with a visible browser". The runner always runs tests headless and records a screenshot and a video of every test, shown with its result. The same run then behaves the same locally and in Docker, which has no display, and the tester can watch any test again later. Inspection still opens a visible window when run locally.
- **One page per plan.** A plan belongs to one inspection, which is one page. The page object's URL must be that page, and steps and element checks may only use its elements. When a step leads to another page (for example, login opens a dashboard), the test checks the result with the URL, title, page-text or alert checks. Tests across several pages are out of scope by the team's decision.
- **The page object is built without the model.** Its locators are copied from the inspection, so they are correct by construction. The model only writes the test functions, and they may only use the page object's members.
- **Maintenance uses no model.** Elements are matched in plain code with a score and listed evidence, so a repair can be explained and repeated. When two candidates are close, the tester is asked to choose.
- **Every version is kept.** Saving, restoring or repairing always adds a new version, and runs record the exact versions they used.

## Limitations

- **One page per plan** (see above). Element checks can't look at a page the test only reaches by clicking.
- **Pages behind earlier steps can't be inspected.** An inspection opens a URL in a fresh browser, so pages that need a login, a filled cart or an earlier form can't be inspected or tested directly.
- **No test data handling.** There are no placeholders (such as a new email for each run) and no stored test credentials. Every test starts in a fresh browser, so a case can't rely on what another case did.
- **Repeated items.** Every element needs its own unique locator. "The first search result" or "the product called X" can't be expressed, and there is no check for a number of elements or for one row of a list.
- **What the inspector doesn't see:** iframes (a warning says how many were skipped), closed shadow DOM, anything past 300 elements, and boxes below 6,000 px in the preview. Forms without an id or name are all recorded as "form".
- **Third-party content:** ads and other content from other hosts are recorded in the inspection, but page loads to other hosts are blocked during test runs. Ads that change between scans can show up as new or missing elements in a rescan.
- **The model makes mistakes.** A 7B model sometimes invents values or business rules; validation turns those into assumptions the tester must confirm. Some logic errors aren't caught by validation: a case that depends on an earlier case, a click on an element that only appears after another step, or a popup inside the page treated as a browser alert. The tester catches these at G1.
- **Isolation when run locally.** In Docker the runner is a separate non-root container. Run locally, it is a normal process of the user, with the same per-run limits (temporary folder, minimal environment, `python -I`, host limit, timeout) but no container around it.
- **Out of scope:** API testing, and sites that need a cookie-consent click before every test.
