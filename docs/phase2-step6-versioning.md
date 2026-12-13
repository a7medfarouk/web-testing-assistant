# Phase 2 · Step 6: Versioning and visibility

**Goal:** the tester can see every version of the test plan and the code, compare any two, and restore an earlier one without losing anything. Every model call shows its tokens and time, and whether it was a fresh call, a reused answer or a stored result. The page and the session show their average model response time, apart from browser time. An identical model request is answered from a cache.

**Brief items covered (Versioning and visibility, 2 points):**
- "Store versions of test cases and code, show text differences, and restore an earlier version." Storage was done in Steps 1–3; the diff and restore screens are new;
- "Display per-call token usage and response time, plus a session or page-level average response time."

**Quality rules covered:**
- "Display model response time separately from browser/test execution time";
- "Use provider/runtime token counts when available and clearly label any estimates": a missing count says "not reported by Ollama", and nothing is estimated;
- "distinguish reused results from fresh calls": every usage line is labelled fresh, reused or stored.

**Demo sequence:** "show a difference between artifact versions, and restoration of an earlier version" now works from the Plan and Code tabs.

**Status:** done and tested.
- 274 automated tests pass: 253 before this step, plus 21 new (17 in `test_versioning.py`, 3 in `test_frontend.py`, and the cache case added to a code-generation test in `test_api.py`).
- A live check on a copy of the team data, with the real model (§9).

**Decisions (approved 2026-12-13):**

| # | Question | Choice |
|---|---|---|
| 1 | Where the history lives | **A History panel inside the Plan and Code tabs**, next to what you're editing |
| 2 | How a diff is shown | **One coloured column** (unified diff) with line numbers. For plan versions, a plain-language summary of what changes for the tests sits above it |
| 3 | Which averages | **Page and session**, in a bar on every tab, plus a dialog with every call |
| 4 | Reused results | **A cache that answers an identical request without calling the model**, labelled "reused". *(The recommendation was labels only; the team chose to add the cache.)* An **Ask again (fresh call)** button on a reused answer skips the cache and replaces the stored answer |

---

## 1. Summary of changes

| File | Change | Lines |
|---|---|---|
| `backend/model_client.py` | **Cache:** `cached_chat()`, `cache_key()`, `fresh_calls()`, `is_json_object()`. `chat_json()` and `ask_model()` go through the cache; the model digest is asked at most once a minute | +78 / −3 |
| `backend/plan_design.py` | Plan design goes through the cache | +2 / −1 |
| `backend/db.py` | `model_cache` table, `get_cached_call()`, `put_cached_call()`, `cache_stats()` | +38 |
| `backend/usage.py` | **New.** Reads the usage log; page, session and all-time statistics; browser time from inspections and runs | +121 |
| `backend/storage.py` | `SESSION_ID` (one per backend start) on every usage log line | +5 / −2 |
| `backend/main.py` | `GET /api/usage`; `?fresh=true` on the four model endpoints; the plan diff adds `changes`; code version lists add `runs`; code calls log `tests_version`; **code is stale only if the approved cases differ** (`_same_cases`) | +55 / −15 |
| `frontend/history.js` | **New.** The History panel: version list, diff, full text, restore | +288 |
| `frontend/app.js` | Usage bar and dialog; `usageText()`, `usageNodes()`, `tokenText()`; "Ask the model" became `askModel(fresh)` | +165 / −9 |
| `frontend/plan.js`, `code.js`, `run.js` | History buttons; usage lines with fresh / reused / stored and "Ask again"; stored usage after a reload | +130 / −30 |
| `frontend/index.html`, `style.css` | Usage bar, usage dialog, history panels; styles | +109 |
| `tests/test_versioning.py` | **New.** 17 tests | +293 |
| `tests/conftest.py`, `tests/test_api.py` | Tests never ask Ollama for the digest; the cache case in a code-generation test | +12 / −1 |
| `tests/test_frontend.py` | **New.** No top-level name declared in two frontend scripts; `index.html` loads every script; frontend files are sent with `no-cache` (§9, the bug found after the live check) | +48 |
| `frontend/maintain.js` | Its copy of `when()` removed (it uses the shared one in `app.js`) | −4 |

## 2. Version history (History panel)

**Plan tab:** a **History** button in the bottom toolbar. **Code tab:** a **History** button next to "Save and check", with a switch between the page object and the tests (it opens on the file you're looking at).

The panel lists every version, newest first:
- the version number, with **newest**, **approved (G1)** (plans) and **used in run #n** (code) marks;
- the **source**: `model`, `tester`, `generator`, `repair` or `restore`;
- the **note** (for example "Repair from rescan #1: username_input (#1), sign_in_button (#4)");
- the **plan version** the code came from, and when it was saved.

**Comparing:**
- clicking a version compares it with the one before it;
- two drop-downs pick any two versions, and **Swap** reverses them;
- **Show the full text** shows one whole version.

The diff shows old and new line numbers, removed lines in red and added lines in green, and counts the changed lines.

**For plan versions,** a summary sits above the diff, saying what changes for the tests in plain words: "TC1: Expected result removed: element_text on element #2 = ''. — removes or loosens a check". It reuses Step 4's `run_review.intent_changes`, so the plan diff, the approval check and the feedback revision describe changes the same way.

**A Step 5 repair** is a normal page object version, so its diff shows exactly the repaired locator lines and their comments (§9).

## 3. Restore

**Restore** on any older version asks for confirmation and saves that version's content again **as a new, newest version** (source `restore`, note "Restored from version N"). Nothing is deleted or overwritten. Unsaved edits in the tab are discarded only after a second confirmation.

The usual gates apply to the restored version:
- **A restored plan** is a draft. The approved version stays approved until you approve the new one (G1), and the "changes since the approved version" box asks you to confirm what changes.
- **Restored code** is checked again at once. It can run (G2) only if it passes the checks against the current inspection and matches the approved plan. In the live check, restoring the page object from before the repair gave 5 errors, because its locators aren't on the changed page (§9).

**A changed rule: when code is "stale".** Before this step, code was stale whenever the approved plan's version number differed from the one the code came from. Restoring a plan and approving it again therefore made the code stale, even with the same test cases. Now code is stale only if the plan isn't approved, or the approved **test cases** differ from those the code was generated from (`_same_cases` in `backend/main.py`).

## 4. Cache of identical model requests

`model_client.cached_chat(messages, format, options, valid)` is used by every model call: plan design and refine, code generation and its fix attempt, feedback revisions, and "Ask the model".

- **The key** is a SHA-256 of the model name, the **model digest** (the installed build), the messages, the JSON schema and the options. A new model build, a different prompt, other selected elements, another plan version or other options is a different request.
- **A hit** returns the stored answer, with `reused: true`, `reused_from` (when the original call was made), `original_response_time_s`, and the lookup time as `response_time_s` (about 0.001 s). The token counts are Ollama's counts from the original call.
- **Only usable answers are stored or reused:** JSON calls store only a JSON object (`valid=is_json_object`). A reply that wasn't readable is never reused; the retry asks the model again.
- **Fresh calls:** a request made inside `fresh_calls()` skips the cache and replaces the stored answer. The four endpoints that call the model take `?fresh=true` and wrap their work in it: `POST /api/summarize`, `/api/plans/{id}/generate`, `/api/plans/{id}/code`, and `/api/runs/{id}/results/{test}/revise`.
- **Where:** the `model_cache` table in `data/assistant.db`. Each entry counts its `hits`.

**Why the cache is safe here:** the model runs at temperature 0.2, so an identical request would give a similar answer anyway. Every answer, reused or not, still goes through the same validation (plan problems, code checks), and saving still makes a new version. Asking again is one click.

**In the UI:**
- every usage line starts with a **FRESH**, **REUSED** or **STORED** chip;
- a reused line says "Reused: an identical request was answered from the cache in 0.001s, no model time (the original call, …, took 8.75s)";
- it has an **Ask again (fresh call)** button. In the Plan tab this resends the exact request that was reused (goal, requirements, elements and base plan), with `fresh=true`.

## 5. Usage and timing

**`GET /api/usage?inspection_id=…`** (`backend/usage.py`) reads `data/model_calls.jsonl` and returns:

- **`page`:** calls for this page. A call counts for the page if it names the page's inspection, one of its rescans, or one of its plans. A rescan opened on its own counts as the page it rescanned.
- **`session`:** calls since the backend started (each log line now has `session`). Lines from before Step 6 have no session; they still count for the page and for all time.
- **`all`:** every logged call.

Each of these has:
- the number of **fresh** calls, and their **average** and **total** response time;
- average prompt and output tokens;
- how many calls Ollama **didn't report** tokens for;
- errors;
- **reused** calls, counted apart, with the model time they saved;
- a breakdown by purpose.

**Averages count fresh calls only:** a reused answer took no model time, and including its 0.001 s would make the model look faster than it is.

The report also has:
- **`browser`:** the average scan time of the page's inspections, the average run time, and the average test time. This is browser time, apart from model time;
- **`calls`:** the page's calls, newest first;
- **`cache`:** the number of stored answers and how often they were reused.

**In the UI:**
- **The usage bar** under the stage buttons, on every tab: "Model time: This page: 10.99s avg over 10 calls + 1 reused · Session: … | Browser time: scan 1.24s, test 3.61s avg". It updates after every model call and when a page is opened.
- **Clicking it** opens **Model usage and timing**: the page, session and all-time table, browser time, the calls by purpose, and every call for the page (time, purpose, plan and version, tokens, response time, fresh / reused / error).
- **Stored results:** after a reload, the Plan tab shows the call that made the newest plan version, and the Code tab the calls that made the newest tests, labelled **STORED** ("Stored result of the call on …: no new model call"). New code calls log `tests_version` for this. Older lines without it fall back to the newest generation and its fix attempt.
- **Missing token counts** say "not reported by Ollama" everywhere, instead of "null".

## 6. Storage

| What | Where | New in Step 6 |
|---|---|---|
| Versions | `artifact_versions` | Nothing new. Restore was already a `source='restore'` version |
| Cache | `model_cache` (`key` PK, `model`, `answer`, `usage` JSON, `created_at`, `hits`, `last_hit_at`) | **New table**, created on backend start |
| Usage log | `data/model_calls.jsonl` | Every line has `session`, and `reused` (plus `reused_from`, `original_response_time_s` when true); code calls have `tests_version` |

## 7. API

| Method | Path | What |
|---|---|---|
| GET | `/api/usage?inspection_id=` | Page, session and all-time usage; browser time; the page's calls; cache stats. 404 for an unknown inspection |
| GET | `/api/plans/{id}/versions?kind=` | Code kinds now add `runs`: the runs that used each version |
| GET | `/api/plans/{id}/diff?kind=&a=&b=` | Plan diffs now add `changes` (what changes for the tests) |
| POST | `/api/summarize`, `/api/plans/{id}/generate`, `/api/plans/{id}/code`, `/api/runs/{id}/results/{test}/revise` | New `?fresh=true`: skip the cache |

## 8. How to use it

1. Open a page with a plan. The usage bar shows this page's average model time and browser time; click it for every call.
2. **Plan tab → History.** Click a version to see what changed for the tests and the text diff. **Restore** an older one: it comes back as a new draft, to approve (G1).
3. **Code tab → History.** Switch between the page object and the tests. After a rescan repair, the repair version's diff shows only the repaired locators. A restore is checked at once.
4. Ask the same thing twice (for example, "Ask the model" with the same goal and elements): the second answer is **REUSED**. **Ask again (fresh call)** gets a new one.

## 9. Tests

**Automated:** `uv run pytest` → **274 passed** (about 18 s).

| File | New tests | What they cover |
|---|---|---|
| `test_versioning.py` | 17 | **Cache:** an identical request is reused, with the original time and tokens; a different prompt, options, schema or model build isn't; `fresh_calls` skips the cache and replaces the answer; unreadable answers are never stored; `chat_json`'s retry; the digest is asked once a minute; through the API, a repeated design is reused (still a new version), logged with `reused` and `session`, and `fresh=true` calls the model. **Usage:** fresh and reused apart, saved time, unreported tokens, by purpose; page / session / all-time split from a mixed log with broken lines; rescans and runs count for the page; browser time. **History:** a plan diff says what changes for the tests; restoring a plan makes a draft and keeps the approved version; code versions list their runs; restored code is checked; **code stays fresh when a restored plan with the same cases is approved**, and goes stale when the cases differ |
| `test_api.py` | 1 updated | Code generation logs `tests_version`; generating again from the same plan is reused; `?fresh=true` calls the model |
| `test_frontend.py` | 3 | No top-level name is declared in two scripts (it names the clash, e.g. `renderHistory` in `run.js` and `history.js`); `index.html` loads every script; the frontend is served with `Cache-Control: no-cache` and answers a matching ETag with 304 |

### Live check (2026-12-13, macOS, Apple M1 Pro, `qwen2.5-coder:7b`)

The backend and runner ran on ports 8010 and 8011, on a copy of the team's data folder. The practice site was on port 8002, switched to v2. Plan #5 is the Step 5 live check.

| Step | Result |
|---|---|
| Open the practice page | Usage bar: "This page: 12.28s avg over 8 calls · Session: no calls yet · Browser time: scan 1.24s, test 3.61s avg" (matches the log) |
| Plan → History | v2 (newest, approved, tester) and v1 (model). The v1 → v2 summary lists the tester's edits per case, including 3 "removes or loosens a check" in red; the text diff shows 11 lines added and 26 removed |
| Restore plan v1 | Saved as **v3** (`restore`), a draft; v2 stays approved; "changes since the approved version" shown, so approval waits for review. Restoring v2 as v4 and approving it: the code stays **ready**, because the cases are the same (the rule change in §3) |
| Code → History → Page object | v5 `repair` (used in runs #5, #7), v4 (runs #3, #4) … v1. **The repair's diff: 4 lines added, 4 removed:** the 2 locators and their comments |
| Restore page object v4 (before the repair) | Saved as v6, checked at once: **5 errors** (its locators aren't on the changed page), so it can't run. Restoring v5 as v7: all checks pass, "Ready to run" |
| Code tab after reload | "Model call: **STORED** … 881 / 190 tokens · 7.83s · Stored result of the call on 2026-12-13 19:55" (a pre–Step 6 log line, through the fallback) |
| Ask the model, twice | First **FRESH**, 8.75 s. Second, identical: **REUSED** in 0.4 s in the browser (0.001 s in the backend), "the original call … took 8.75s". Bar: "+ 1 reused", average unchanged |
| Ask again (fresh call) | **FRESH**, 2.91 s, a new answer that replaced the stored one (the cache entry's time changed, hits reset) |
| Usage dialog | Page: 10 fresh, 10.99 s avg; session: 2 fresh, 5.83 s avg; 1 reused (saved 8.75 s); browser line; 11 calls listed |

No server errors. The only browser console error was a 422 from a History click that a test script made before the tab had loaded its plan; the buttons now ignore clicks until a plan is loaded.

**What the live check changed:**
1. **Code is stale only if the approved cases changed** (§3). Without this, restoring an identical plan forced new code.
2. **Plan diff summaries name their case** ("TC2: Step removed: …"). The change messages came from Step 4, where a revision covers one case.
3. **Stored usage for code generated before Step 6:** fallback to the newest generation in the log.
4. The History buttons ignore clicks before a plan is loaded.

**Bug found by the team after the live check (fixed):** in the Run tab, "Approve and run" turned grey and nothing happened.
- **Cause:** the frontend scripts share one global scope. `history.js` declared `renderHistory`, which `run.js` already had (the run history). The script loaded last silently replaced the other, so every Run tab redraw called the History panel's function and crashed. `startRun` marks the button busy, then redraws, so the crash came before the request was sent: no run was created.
- **Why the checks missed it:** the automated tests don't run the frontend, and the live check never pressed Run.
- **Fix:**
  - the History panel's functions are renamed (`renderVersionHistory`, `loadVersionHistory`, `showVersionDiff`, `versionDiffTable`, `versionMarks`);
  - `maintain.js`'s identical copy of `when()` is removed;
  - `tests/test_frontend.py` now fails on any name declared in two scripts.
- **Stale scripts:** after the fix, the browser kept running the old cached `history.js`. The backend now serves the frontend with `Cache-Control: no-cache` (`FrontendFiles` in `backend/main.py`), so browsers check for a newer file on every load, and an unchanged file is a cheap 304.
- **Checked live** (on the copy, after the fix): Run #8 ran 2 tests, 1 passed (TC2 fails on v2 because Remember me is gone, as expected). History, diffs and the Maintain tab still work, with no console errors.

## 10. Limits and open points

- **The cache never expires.** A stored answer is reused until "Ask again" replaces it, or the model build changes. It holds only answers that passed the JSON check, and every answer is still validated.
- **The cache key includes the whole prompt.** A prompt change in the code (a new rule) makes every key new, which is what we want.
- **Stored usage after a reload** is found in the usage log by plan and version. If the log was cleared, the line is hidden.
- **Session** means "since this backend started". Restarting the backend starts a new session.
- **The diff is line-based** (`difflib`). The plan's change summary is the readable view for plans.
- **The Docker images were not rebuilt** in this step (as in Steps 4 and 5). Build and try them before the submission (Step 8).
- **Old cached frontend files:** fixed by `Cache-Control: no-cache`, but only for files fetched after this change. A browser that cached the files before it needs one hard reload (Cmd+Shift+R / Ctrl+Shift+R).

## 11. What Steps 7 and 8 can use

- **Demo (Step 7):** a plan diff and a restore (§8, steps 2–3), and the repair diff, are ready to show. The usage dialog shows averages and the fresh / reused labels.
- **Submission (Step 8):**
  - the usage dialog and `/api/usage` give the page and session averages for the write-up;
  - `model_calls.jsonl` lines now carry `session` and `reused`;
  - the hardware still isn't in each log line (an open item in the checklist).
