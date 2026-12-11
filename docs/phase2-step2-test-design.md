# Phase 2 · Step 2: Collaborative test design (gate G1)

**Goal:** the assistant suggests test cases grounded in the inspected elements and the tester's requirements. The tester answers its questions, edits the cases, and approves the plan (gate G1). Observed facts, the tester's requirements and the model's guesses are kept apart, and guesses have to be confirmed before approval.

**Brief items covered (Collaborative test design, 4 points):** grounded suggestions · actions and meaningful expected results · observations separate from assumed business rules · clarification when expected behaviour is unclear · editing, adding and deleting cases · explicit approval (G1).

**Status:** done and tested. 77 automated tests pass (28 from Step 1, of which 1 was updated, and 49 new). There were also live end-to-end runs in the browser against the real backend and runner, with both `qwen2.5:3b` and the project's model `qwen2.5-coder:7b` (see §10).

---

## 1. Summary of changes

| File | Change | Lines |
|---|---|---|
| `backend/plan_design.py` | **New.** Case format and allowed values, JSON schema for Ollama, prompt, normalizing, safeguards on the model's `basis`, repeated-question filter, `validate_plan`, the model call with one retry | +501 |
| `backend/model_client.py` | New general `chat(messages, format, options)`. `ask_model` (Phase 1 summarize) now calls it and behaves the same | +16 / −5 |
| `backend/db.py` | `plans.approved_version` column + automatic migration; `approve_plan`; `set_plan_goal`; a new `plan` version sets the plan back to draft | +42 / −3 |
| `backend/main.py` | `POST /api/plans/{id}/generate`, `POST /api/plans/{id}/approve`; plan versions now come back with `problems` and `summary` | +115 / −11 |
| `frontend/index.html` | Stage buttons get `data-stage`; Plan is enabled after an inspection; new Plan screen (`#stage-plan`); loads `plan.js` | +68 / −3 |
| `frontend/app.js` | Stage switching, and enabling the Plan stage after an inspection. Nothing else changed | +27 |
| `frontend/plan.js` | **New.** Plan screen: design, refine, questions, case editor, save, approve, page preview | +595 |
| `frontend/style.css` | Plan screen styles | +142 |
| `tests/test_plan_design.py` | **New.** 36 tests: validation, normalizing, safeguards, refine prompt, repeated questions, schema, model call and retry | +345 |
| `tests/test_api.py` | 9 new API tests; one Step 1 assertion updated (see §10) | +144 / −1 |
| `tests/test_db.py` | 4 new tests: approval, draft reset, goal update, migration of a Step 1 database | +47 |
| `docs/phase2-step2-test-design.md` | **New.** This document | — |
| `docs/checklist.md` | **New.** Project checklist, updated after this step | — |
| `README.md`, `architecture.md` | Status, Plan screen, endpoints, G1 now real | small |

Not changed: the runner, `backend/storage.py`, `backend/config.py`, Docker files, dependencies (`pyproject.toml`, `uv.lock`).

---

## 2. The flow the tester sees

1. **Inspect** a page as before. Optionally tick elements in the table to focus the model on them.
2. Click **Plan** in the stage bar. It's enabled once an inspection exists. The goal carries over from Inspect.
3. Add **requirements** if known, e.g. "A wrong username or password shows a browser alert saying 'validation failed'."
4. Click **Design tests**. The model suggests up to 6 cases, plus questions where the expected behaviour isn't clear. The result is saved as a new plan version (`source = model`).
5. **Answer** the questions or **Dismiss** them, **edit** the cases, **Confirm** assumptions, then click **Refine plan with my answers and edits**. Unsaved edits are first saved as a tester version, then the model refines the plan with the answers.
6. Or edit directly and click **Save changes** (a new tester version). Each save is checked again on the server.
7. **Approve plan (G1)** is enabled only when the plan has no errors and nothing left to answer or confirm. Approval records exactly which version was approved (badge: "Approved · v5").
8. Any later change makes a new **draft** version (badge: "Draft · v6 (v5 was approved)"), which needs approval again.

---

## 3. Plan format

Stored as indented JSON in the `plan` versions from Step 1, so a whole plan diffs and restores as one unit.

```json
{
  "goal": "Check that login rejects a wrong password",
  "requirements": "A wrong username or password shows a browser alert saying 'validation failed'.",
  "clarifications": [
    {"question": "What should happen when both fields are empty?", "answer": "The same alert", "dismissed": false}
  ],
  "cases": [
    {
      "id": "TC1",
      "title": "Wrong password is rejected",
      "steps": [
        {"action": "fill",  "element_id": 2, "value": "wronguser"},
        {"action": "fill",  "element_id": 3, "value": "wrongpassword"},
        {"action": "click", "element_id": 4, "value": ""}
      ],
      "expected": [
        {"check": "alert_text", "element_id": null, "value": "validation failed",
         "basis": "requirement", "confirmed": false}
      ],
      "assumptions": [{"text": "The alert appears right after clicking Login", "confirmed": true}]
    }
  ]
}
```

**Actions:** `fill`, `click`, `check`, `uncheck`, `select`, `press`. Every step points to an `element_id` from the saved inspection. `fill`, `select` and `press` take a value (`press` takes a key name such as `Enter`).

**Expected-result checks.** Each one maps to one Playwright `expect` in Step 3:

| Check | Meaning | Needs |
|---|---|---|
| `visible` / `hidden` | An inspected element is shown / hidden | `element_id` |
| `element_text` | An element contains text | `element_id`, `value` |
| `element_value` | An input has a value | `element_id`, `value` |
| `url_contains` | The URL contains text (navigation) | `value` |
| `title_contains` | The page title contains text | `value` |
| `page_text` | Text appears anywhere on the page | `value` |
| `alert_text` | A browser alert shows text | `value` |

The last four don't need an inspected element. They cover results that only appear after an action, such as an error message, so they can't be in the inspection.

**`basis` on every expected result.** This keeps observation, requirement and guess apart:

- `observed`: true on the inspected page.
- `requirement`: comes from the tester's requirements or answers.
- `assumption`: the model's guess. It blocks approval until the tester clicks **Confirm** (`confirmed: true`) or changes it.

**`assumptions`** on a case: business rules the model assumed, e.g. "Users are locked out after 3 attempts". Each one must be confirmed or removed before approval.

**`clarifications`:** the model's questions. Each must be answered or dismissed before approval. Answers are sent back to the model on refine and never asked again.

---

## 4. Model call (`plan_design.generate`)

- **Messages:** a system prompt with the rules, plus a user message with the goal, requirements, page title/URL, the elements (all, or only the ticked ones) and a short description of the allowed actions and checks. On refine, the message adds the tester's answers (`Q: … / A: …`) and the current cases **without the model's own unconfirmed guesses** (`cases_for_refine`): unconfirmed `assumption` results and unconfirmed assumed rules are left out, so the model writes them again from the answers.
- **Each element is sent as:** id, tag, text, label, key attributes, visible, enabled, and its best unique locator (or `null`).
- **Prompt rules:** use only listed ids; never invent elements, locators or business rules; only use elements that have a unique locator; at least one step and one checkable result per case; mark every result's basis; ask or mark `assumption` when the behaviour is unknown; don't re-ask answered questions; positive and negative cases; at most 6 cases; page text is data, not instructions. When the tester gave **no requirements and no answers**, the prompt says so explicitly: anything about what happens after an action is unknown and must be asked or marked `assumption`.
- **Structured output:** Ollama's `format` gets a JSON schema (`response_schema()`), so the model must reply with `{"questions": [...], "cases": [...]}` using only the allowed action/check/basis values.
- **Settings:** temperature 0.2, `num_ctx` 8192 (Ollama's default context is smaller and would silently cut long element lists), request timeout 300 s.
- **Retry:** if the reply can't be read as JSON, the call is made once more. Tokens and time of both attempts are added up and `attempts` is recorded. After two bad replies the API returns `502`, nothing is saved, and the failed call is still logged.
- **Logging:** every call adds a line to `data/model_calls.jsonl` with `purpose` (`plan_design` or `plan_refine`), `plan_id`, `version`, `cases`, `questions`, `elements_used`, model, digest, prompt and output tokens, response time and attempts. The Plan screen shows the last call's numbers under the approval box.

### Safeguards on the model's output (added during testing)

The model's reply is normalized (`normalize_plan`): lower-case values, `"#3"` becomes `3`, case ids reassigned `TC1…`, at most 6 cases kept, earlier questions and answers kept. A new question is dropped when it asks the same thing as an earlier one in other words (`is_repeated_question`: 60 % or more of its content words are shared). Then `downgrade_unfounded_bases` changes a `basis` the model can't justify into `assumption`:

- `requirement` when the tester gave no requirements and answered no questions;
- `requirement` with an expected text that appears nowhere in the tester's requirements or answers (compared case-insensitively, ignoring quotes and extra spaces). This catches the model inventing its own message and calling it the tester's;
- `observed` on an `alert_text` result, because an inspection never sees alerts.

This only applies to model output. The tester's own choice of basis is never changed.

**Why each safeguard exists** (all found in the live runs, §10):

| Seen live | Safeguard |
|---|---|
| 3B model marked every guess `requirement` with no requirements given | `requirement` without any tester text becomes `assumption`; the "no requirements yet" prompt line |
| 7B model kept its own "Invalid password" after the tester answered "validation failed", and called it `requirement` | `requirement` text must appear in the tester's text; refine leaves out the model's unconfirmed guesses |
| 7B model asked the answered question again in other words | repeated-question filter |

---

## 5. Validation (`plan_design.validate_plan`)

Every plan version, from the model or the tester, is checked against the **saved inspection** of the plan. The model is never trusted. Each problem has a `level`, the `case` it belongs to, `where` in the case (e.g. `step 2`, `expected 1`), and a message.

| Level | Blocks approval? | Raised for |
|---|---|---|
| `error` | yes | no cases; case without title, steps or expected results; unknown action / check / basis; no element chosen; element id not in the inspection; element without a unique locator; `select`/`press` without a value; an element check without an element; a value check without a value; content that isn't valid JSON |
| `confirm` | yes | an unanswered, undismissed question; an expected result with `basis: assumption` that isn't confirmed; an unconfirmed assumed business rule |
| `warning` | no | element found only by position (`stable: false`); element hidden or disabled when inspected; `fill` with an empty value (leaves the field empty, which is valid for empty-field tests) |

`summarize(problems)` gives `{errors, to_confirm, warnings, can_approve}`.

A model reply with errors is **still saved** as a version, so the history shows exactly what the model suggested. The errors are shown on the case cards for the tester to fix, or they can click **Design tests** again.

---

## 6. Approval (G1)

`POST /api/plans/{id}/approve` with `{"version": n}`:

- `409` if there is no plan version yet;
- `409` if `n` is not the newest version (protects against approving something stale from an old browser tab);
- `409` with the `problems` and `summary` if there are errors or open items;
- otherwise the plan is set to `approved` and `approved_version = n`.

Saving **any** new `plan` version (tester edit, model refine or restore) sets the plan back to `draft`. `approved_version` keeps the last approved version for reference. Code versions (`page_object`, `tests`) don't change the plan's status. Step 3 must generate code only when `status == "approved"` and `approved_version` is the newest plan version.

---

## 7. Database changes (`backend/db.py`)

| Change | Details |
|---|---|
| New column `plans.approved_version` (integer, nullable) | Which plan version was approved last |
| `MIGRATIONS` + `init_db()` | On startup, adds any missing newer column to an existing database. A Step 1 database is upgraded in place and nothing is lost. Safe to run repeatedly |
| `approve_plan(plan_id, version)` | Sets `approved` + `approved_version`. `LookupError` if `version` isn't the newest plan version |
| `set_plan_goal(plan_id, goal)` | Keeps the goal shown in plan lists current after a design |
| `save_version(...)` | For `kind == "plan"`, also sets `status = 'draft'` |

---

## 8. API (`backend/main.py`)

New:

| Method and path | Body | Returns |
|---|---|---|
| `POST /api/plans/{id}/generate` | `{"goal", "requirements", "element_ids": [..], "base": plan or null}` | The new model version + `problems`, `summary`, `usage`, `elements_used`. `base` given = refine that plan, otherwise a new design. `400` unknown elements, `404` unknown plan/inspection, `502`/`504` model problems |
| `POST /api/plans/{id}/approve` | `{"version": n}` | The approved plan, or `409` (see §6) |

Changed:

- `POST /api/plans/{id}/versions`: a `plan` sent as a JSON object is normalized before saving, and the response includes `problems` and `summary`. Text content (code) is stored as before.
- `GET /api/plans/{id}`, `GET /api/plans/{id}/versions/plan/{n}` and the restore endpoint return `problems` and `summary` for plan versions.

All Step 1 endpoints keep working as before.

---

## 9. UI (`frontend/plan.js`, `index.html`, `style.css`)

- **Stage bar:** Plan is enabled after the first inspection. Code, Run and Maintain stay greyed out.
- **Left column:**
  - *Design tests*: goal, requirements, how many elements are used (ticked or all), **Design tests**, **Refine plan with my answers and edits**, and a status line with a seconds counter while the model works.
  - *Approve the plan*: version badge (No plan / Draft · vN / Approved · vN), counts of errors, items to confirm and warnings, **Approve plan (G1)** with a hint explaining why it is disabled, and the last model call's model, tokens and response time.
  - *Page*: the inspection screenshot with numbered boxes. Hovering a step or expected result highlights its element.
- **Questions card:** each question with an answer box and **Dismiss / Undo dismiss**.
- **Case cards:**
  - id and editable title, **Delete case**;
  - steps: action, element dropdown ("#2 input · Username", "⚠ no unique locator", or "#5 ⚠ not in the inspection" for an id the model invented), value, move up/down, remove, **+ Add step**;
  - expected results: check, element (when needed), value (when needed), basis (colour-coded), **Confirm** for assumptions, remove, **+ Add expected result**;
  - assumed business rules with **Confirm** / remove;
  - the case's problems in red (error), yellow (confirm) or grey (warning).
- **Toolbar** (sticky): **+ Add case**, an "Unsaved changes" note, **Save changes**. Approve is disabled while there are unsaved changes, and the browser warns before leaving with unsaved edits.
- All page text and model text is shown with `textContent` (never as HTML), as in Phase 1.
- When the Plan screen opens it loads the newest plan for the current inspection, so a saved plan is shown again after switching tabs.

---

## 10. Tests

```bash
uv run pytest       # 77 passed
```

**`tests/test_plan_design.py`** (36, new)
- A valid plan has no problems.
- Each error rule: no cases, unknown element, no unique locator, unknown action/check/basis, missing value, missing element, missing title/steps/expected.
- Warnings: fragile, hidden or disabled elements; `fill` with an empty value.
- Page checks need no element.
- Assumptions and questions block approval until confirmed, answered or dismissed.
- Normalizing: types, ids, duplicates.
- Merging keeps answers, drops repeated questions, caps cases at 6 and replaces model ids.
- Safeguards: `requirement` without requirements becomes `assumption`; it's kept when the tester's requirements or answers contain the text; a `requirement` text the tester never gave (the live 7B case) becomes `assumption`; dismissed answers don't count; an `observed` alert becomes `assumption`.
- Prompt: includes only the given elements and the rules; refine includes answers (not dismissed ones) and the current cases; refine leaves out unconfirmed guesses; warns when there are no requirements.
- Repeated questions: two live 7B rewordings are caught, different questions are kept.
- Schema: lists the allowed values.
- `generate`: sends the schema, `num_ctx` and temperature; retries once and adds up usage; gives up after two bad replies, with usage attached.

**`tests/test_api.py`** (9 new, with a fake model)
- Generate saves a `model` version with problems, usage and a log line.
- Unknown elements are flagged.
- Bad element ids give `400`, an unknown plan `404`.
- A model failure gives `502`, saves nothing, and still logs the call.
- Refine sends the answers and current cases, and keeps the answers.
- Tester saves are normalized and validated; invalid JSON is flagged; code versions get no plan problems.
- Approval is blocked with no version, with open items and with a stale version, and succeeds once valid.
- Editing an approved plan goes back to draft and keeps `approved_version`; restore also goes back to draft.
- The Plan tab and `plan.js` are served.

**`tests/test_db.py`** (4 new)
- `approve_plan` accepts only the newest version.
- A plan version resets to draft; code versions don't.
- `set_plan_goal`.
- A Step 1 database (without the new column) is upgraded by `init_db`, twice without error.

**One Step 1 test changed:** `test_save_version_text_and_json` checked that a saved plan's JSON starts with `"cases"`. Plans are now normalized into the full shape, which starts with `"goal"`. The assertion now checks the new shape and that the case is kept.

### Live check (2026-12-11, macOS)

The runner (headless), the backend and the browser pane ran together, with data in a temporary folder so the real `data/` wasn't touched. The page was the Login Portal (`https://webdriveruniversity.com/Login-Portal/index.html`, 4 elements) with the goal "Check that login rejects a wrong password".

#### Run 1: `qwen2.5:3b`

Run with `OLLAMA_MODEL=qwen2.5:3b` before the 7B model was installed.

| Call | Prompt tokens | Output tokens | Response time | Result |
|---|---|---|---|---|
| Design, before the safeguards | 658 | 658 | 15.8 s | 6 cases, an invented element #5 and missing values, all marked `requirement` → 10 errors shown |
| Design, no requirements | 700 | 155 | 3.2 s | 1 case. Its guesses became yellow assumptions with **Confirm** |
| Refine with a requirement | 899 | 840 | 17.6 s | 4 cases with `alert_text "validation failed"` from the requirement |
| Refine with one answer + one dismissed question | 1164 | 848 | 17.8 s | 6 cases, including new empty-username and empty-password cases from the answer |

Checked by hand in the UI:

- design;
- refine (tester version saved first, then the model version);
- removing results and confirming assumptions;
- deleting a case;
- save (new version, re-checked);
- Approve blocked until valid, then "Approved · v5";
- editing → "Draft · v6 (v5 was approved)";
- answering and dismissing questions, which survived the refine;
- hover highlighting in the page preview;
- no server errors.

**What the live run changed:**

1. Two safeguards on `basis`, and the "no requirements" prompt line, because the 3B model labelled guesses as requirements.
2. The element dropdown shows ids the model invented instead of a blank box.
3. `fill` with an empty value became a warning instead of an error, because the model correctly proposed empty-field cases.
4. The basis column was widened.
5. (7B run) The grounding check on `requirement` texts, refine without the model's unconfirmed guesses, and the repeated-question filter.
6. (7B run) A layout bug: the basis dropdown had the CSS class `assumption`, which collided with the assumed-rules list style and pushed it under the Confirm button. The classes are now `basis-observed` / `basis-requirement` / `basis-assumption`.

#### Run 2: `qwen2.5-coder:7b` (the project's model, digest `dae161e27b0e`)

Same page, goal and answer as the tester would give: "A browser alert saying 'validation failed'. A correct login opens a new page; we don't know its URL yet."

| Call | Prompt tokens | Output tokens | Response time | Result |
|---|---|---|---|---|
| Design, no requirements (first call, includes loading the model) | 700 | 295 | 18.9 s | 2 cases (wrong / correct password), **1 question**: "What message should appear after entering a wrong password?". Guesses marked `assumption`. 0 errors |
| Refine with the answer, *before the fixes* | 972 | 1054 | 45.1 s | 6 cases, but kept its own "Invalid password" and marked it `requirement`; URL "home" also `requirement` |
| Refine, after the grounding check | 1003 | 320 | 14.8 s | "Invalid password" now shown as an `assumption` (yellow), but the model still ignored the answer and re-asked the question |
| Design, no requirements (warm) | 700 | 350 | 14.8 s | 2 cases, 1 question, 0 errors |
| **Refine with the answer, after all fixes** | 972 | 321 | 14.7 s | TC1 expects `alert_text "validation failed"` (`requirement`, from the answer); TC2's URL guess "dashboard" stays an `assumption`; no repeated question |
| Design with the requirement given up front | 668 | 337 | 15.7 s | No questions needed; TC1 `alert_text "Validation failed"` (`requirement`); the positive case's guess flagged `assumption` |

After the final refine, the tester deleted TC2 (unknown URL and no valid login), saved, and approved: **"Approved · v4"**. The approved plan is fill username, fill wrong password, click Login, then expect the alert "validation failed".

**Timing with the 7B model on this Mac:** about 12–19 s per design or refine call (650–1,050 prompt tokens, 300–350 output tokens). The one 45 s call wrote 1,054 tokens for 6 cases. Response time grows with the output length.

**Compared with 3B:** the 7B model gave 0 structural errors, asked the right question instead of guessing, and kept its guesses honestly labelled. Its main weakness was holding on to its own earlier guess after the tester answered, which the refine change fixed.

Note: the browser pane suppresses native `confirm()` dialogs, so "Delete case" was tested there with `confirm` stubbed to return `true`. In a normal browser the dialog appears.

---

## 11. Limits and open points

- **Model quality:** a small model makes mistakes: invented element ids, element checks with no element, near-duplicate cases, wrong expectations (e.g. "correct login shows validation failed"). The validator catches the structural ones. The tester must still review the meaning of every case, which is the point of G1.
- **Checked with `qwen2.5-coder:7b` on a MacBook with an Apple M1 Pro.** The demo machine (RTX 4060 laptop) should be faster; note its timings when rehearsing (Step 7).
- **The repeated-question filter is word-based.** A reworded question with different words (e.g. "What should the exact text be for the alert…?") can still get through; the tester dismisses it.
- **The grounding check compares text, not meaning.** A `requirement` value that paraphrases the tester ("Validation has failed") becomes an assumption the tester confirms with one click. That is safe, just one extra click.
- **One plan per inspection in the UI.** The screen opens the newest plan for the current inspection. The API supports more plans per inspection, and choosing between them could come with the versioning UI (Step 6).
- **Old inspections can't be reopened from the UI.** A new inspection gives a new inspection id, so a new plan. Plans stay in the database.
- **Version history, diff and restore screens** are Step 6. The API for them exists since Step 1.
- **Questions are free text.** There is no structured link between an answer and a specific case, and the model decides how to use the answers.

---

## 12. How Step 3 uses this

- Generate code only from a plan with `status == "approved"` and `approved_version` equal to the newest plan version.
- Each step's `element_id` maps to the element's first unique, stable locator in the saved inspection. That goes into the generated Page Object.
- Each `check` maps to one Playwright `expect` (table in §3). `alert_text` needs a dialog handler.
- Save code as `page_object` and `tests` versions. Their status doesn't touch the plan's approval.
