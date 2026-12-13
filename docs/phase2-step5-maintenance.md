# Phase 2 · Step 5: Assisted maintenance (gate G3)

**Goal:** when the page changes, the tester asks for a rescan. The assistant compares the new scan with the inspection the code was built from, flags what changed, proposes locator repairs with evidence, asks when a match is ambiguous, and applies the approved repairs without changing what the tests do or check. Then the affected test is rerun.

**Brief items covered (Assisted maintenance, 4 points):**
- on a user-requested rescan, compare the stored inspection data with the modified page;
- flag changes (changed, missing, new elements);
- propose evidence-backed locator repairs;
- apply approved repairs while preserving test intent (gate G3);
- clarify ambiguous matches.

The quality rule "show evidence for proposed repairs and request guidance when multiple candidates are plausible. Clarification is a valid outcome for an ambiguous change" is covered too, and so is the demo sequence: "rescan the modified website, identify a locator change, approve a proposed repair, and rerun the affected test. Also show an ambiguous change where the assistant asks for clarification".

**Status:** done and tested.
- 253 automated tests pass: 225 before this step (our Step 4 merged with the team's `main`), plus 28 new. One of the new tests scans the practice site with a real headless browser.
- A live run of the whole demo sequence on the practice site, through the UI, with the real runner, backend and `qwen2.5-coder:7b` (§10).

**Decisions (approved 2026-12-13):**

| # | Question | Choice |
|---|---|---|
| 1 | Who proposes repairs | **Plain-code scoring with listed evidence.** No model: deterministic, fast, testable, and it can't invent evidence |
| 2 | A changed site to demo on | **The practice site is built now** (it was planned for Step 7): v1 and v2 of a login page on port 8002, with a version switch, and a `practice` service in docker-compose |
| 3 | Approval and rerun | **Separate.** "Approve repairs (G3)" saves the repair; the Run tab opens with the affected tests ticked, and running them is still G2 |
| 4 | Ambiguity rule | **Ambiguous when the runner-up scores within 0.1 of the best, or the best scores below 0.6** (scores 0–1). A candidate below 0.35 isn't listed |

**Before this step:** `main` had 4 new commits from the team, including a progress bar for model calls, Undo and Discard in the Plan tab, and a brief check of the checklist. They were merged into our Step 4. `.gitattributes` now stores text files with LF line endings, so Windows and macOS edits stop showing up as whole-file changes. The feedback revision and its code generation now use the team's live progress line.

---

## 1. Summary of changes

| File | Change | Lines |
|---|---|---|
| `backend/maintenance.py` | **New.** Element scoring with evidence, comparison, the answers to ambiguous matches, renumbering, the page object repair, text-change warnings | +370 |
| `backend/main.py` | `POST /api/plans/{id}/rescan`, `GET /api/plans/{id}/rescans`, `GET /api/rescans/{id}`, `POST /api/rescans/{id}/apply` (G3); everything that used the plan's inspection now uses the "current" one; `?current=true` on inspections; rescans labelled in Recent inspections; a warning for code that uses a missing element | +217 / −16 |
| `backend/db.py` | `rescans` table and its functions | +93 |
| `backend/codegen.py` | `element_comment()` shared with repairs; **the docstring is written in plain code**; a statement on the `def` line moves into the body (both live findings, §10) | +50 / −11 |
| `backend/code_check.py` | **Assertions that aren't in the approved case are errors** (they were warnings; live finding, §10) | +6 / −5 |
| `practice/` | **New.** `server.py` (FastAPI, port 8002, `/admin` switch) and `pages/` (login v1 and v2, the shared login script, an account page) | +197 |
| `frontend/maintain.js` | **New.** Maintain tab | +454 |
| `frontend/index.html`, `app.js`, `style.css`, `run.js`, `code.js`, `plan.js` | Maintain tab; `shotUrl()`; reopening the current inspection; rescans in Recent inspections; "not found in the last rescan" chip | +143 / −9 |
| `backend/Dockerfile`, `docker-compose.yml` | The practice site in the backend image, and a `practice` service | +13 |
| `tests/test_maintenance.py`, `tests/fixtures/practice_v1.json`, `practice_v2.json` | **New.** 21 tests; the fixtures are real scans of the practice site | +372 |
| `tests/test_codegen.py`, `tests/test_code_check.py` | 6 + 1 new tests; 4 tests updated for the stricter checks | +39 / −7 |

## 2. The practice site (`practice/`)

```bash
uv run uvicorn practice.server:app --port 8002
```

- **v1** (`/`): a login page with Username, Password, a Remember me checkbox, a "Sign in" button and a "Forgot password?" link. `demo` / `secret123` goes to `/account`; anything else shows "Wrong username or password." and clears the password.
- **v2**, the same URL after a "release":
  - **locator change:** the username label is "User name" (was "Username") and its id is `login-user` (was `username`). Name, placeholder, type and position stay;
  - **ambiguous change:** the form button now says "Continue", and a new header button says "Sign in". The old locator `get_by_role("button", name="Sign in")` still finds exactly one button, **but the wrong one**;
  - **missing:** the Remember me checkbox is gone;
  - **new:** a "Create an account" link.
- **Switch versions** at `/admin` (buttons), with `POST /admin/version/{1|2}`, or start it with `PRACTICE_VERSION=2`. Pages are sent with `Cache-Control: no-store`.

In Docker, the `practice` service runs it. The runner inspects `http://practice:8002/`, and the tester switches versions at `http://localhost:8002/admin`.

## 3. The flow the tester sees

1. **Maintain tab:** it unlocks once code exists.
2. **Rescan page:**
   - the runner inspects the plan's URL again, and the backend saves the scan as a new inspection;
   - the scan is compared with the inspection the code uses now;
   - nothing changes yet.
3. **Summary:** counts of unchanged, locator changed, ambiguous, missing and new elements.
4. **Before and after:** the old and new screenshots side by side. Click an element's card and it is boxed on the old page; its match, or its numbered candidates, are boxed on the new page.
5. **Elements the tests use:** one card each, with its status, the cases that use it, and the locator the code uses now.
   - **Unchanged:** "the old locator still finds this element, and it is the best match", with the evidence.
   - **Locator changed:** the proposed locator, the match score and the evidence. Green lines are what matched ("same name", "same position"), orange lines what changed ("id changed: username → login-user").
   - **Ambiguous:** "Which element is 'Sign in' now?", with each candidate's score, locator and evidence. The one the old locator finds now is marked. "None of these: the element is gone" is an answer too.
   - **Missing:** which cases will likely fail, and that the case should be revised if the change was on purpose.
   - **Text warnings:** when a case checks an element's text and its match shows other text.
6. **Other changes on the page:** elements the tests don't use, with the best match or "New". A new element that is also a candidate says so.
7. **Approve repairs (G3):**
   - the card lists what will happen: N locator repairs, elements still to answer, and cases that will likely fail;
   - the button stays disabled until every ambiguous element is answered.
8. **After approval:** "Page object vN repairs 2 locators; the plan and the tests file are unchanged", and **Rerun the 1 affected test (Run tab)**. The Run tab opens with only that test ticked, and **Approve and rerun (G2)** runs it.
9. **Rescan history:** each rescan is open, applied or superseded. Reopening shows the answers given.
10. **Recent inspections:** a rescan is listed as "rescan for plan #N", and clicking it opens the plan.

## 4. Comparing a rescan (`backend/maintenance.compare`)

**Kinds must match.** An element is only compared with elements of the same kind:
- a link with links;
- a button with buttons, including `input type=submit`;
- a text field with text fields (text, email, password, search, …);
- a checkbox with checkboxes.

An explicit `role` decides the kind.

**Score.** Each feature counts only if the old element has it, and the score is what matched divided by what could have matched (0–1):

| Feature | Weight | Notes |
|---|---|---|
| test id (`data-testid`, `data-test`, `data-cy`, `data-qa`) | 3 | |
| `id`, `name`, label, text | 2 each | |
| position | 2 | full at 0 px, nothing from 400 px |
| placeholder, `href` | 1.5 each | |
| `type`, form | 1 each | |

Nearly-equal values count half: the same letters ignoring case and spacing ("Username" / "User name"), or 80 % similar. Every feature adds a line of evidence: "same name "username"", "label nearly the same", "id changed", "is gone", "moved 31 px".

**Status for each old element:**
1. The **old locator** is the one the page object uses, or for an element the code doesn't use, the one it would choose. Its target is the new element that lists the same locator code as unique.
2. Candidates are the new elements scoring at least **0.35**, plus the old locator's target, which is always listed and marked "the old locator finds this element now".
3. **unchanged:** the old locator's target is the best candidate, and the runner-up is more than 0.1 behind.
4. **changed:** the best candidate scores at least **0.6**, beats the runner-up by more than **0.1**, and has a unique locator. It is proposed.
5. **ambiguous:** anything else with a candidate. The tester answers.
6. **missing:** no candidate.
7. If two old elements would get the same new element, both become ambiguous.

**New elements:** rescan elements that no unchanged or changed element matched.

**On the practice site** (v1 → v2):

| Element | Result |
|---|---|
| Username | Best match 0.74 (same name, placeholder, type, form, position; label nearly the same; id changed), runner-up under 0.35 → **changed** |
| Sign in button | "Continue" 0.48 (same type, form, position; text and id changed). The header "Sign in" button 0.25, but the old locator finds it now → **ambiguous**. A label-only matcher would have kept the wrong button silently |
| Remember me | No checkbox on v2 → **missing** |
| Password, Forgot password? | **unchanged** |
| Create an account (plus the header button and Continue) | **new** |

## 5. Element numbers and the "current" inspection

Every scan numbers its elements from 1, so the rescan's #2 is the old #1. Plans and code keep the numbers of the inspection they were built from. Applying a rescan stores **`id_map`**:
- matched elements get their old number;
- other rescan elements get numbers after the old highest one.

**`_plan_inspection(plan)`** (main.py) is what the plan and code work with now:
- **before any applied rescan:** the plan's own inspection;
- **after one:** the newest applied rescan, renumbered with its `id_map`.

The code checks, plan validation, code generation, feedback revisions, the run target and the next rescan all use it. So after a repair the locator checks run **against the rescan**. A repaired locator is "observed" there, and the brief check's concern ("a repaired locator would fail as not observed") is solved.

**Elements the code uses that the rescan didn't find** (missing, or "none of these") stay in the current inspection, marked `missing` and without a box. Their old locator still passes the checks, so **only the tests that use them fail when they run**, which is the honest result. The other tests stay runnable, and the code checks add a warning: "Element #3 (Remember me) wasn't found in the last rescan, so TC2 will likely fail. If the page changed on purpose, revise the case."

**The UI:**
- `GET /api/inspections/{id}?current=true` returns the current inspection for a plan's inspection, with `screenshot_id` set to the rescan;
- reopening from Recent inspections uses it, so every tab shows the repaired page;
- the Inspect table marks kept elements "not found in the last rescan".

## 6. Gate G3 (`POST /api/rescans/{id}/apply`)

Body: `{"choices": {"<old element id>": <candidate element id> | null}}`.

**It refuses unless:**
- the rescan is **open**. A newer rescan supersedes older open ones, and an applied rescan can't be applied again (409);
- the code is the **same page object version** the rescan was compared with, and it isn't stale (409: "rescan the page again");
- the plan's current inspection is still the rescan's base (409);
- every **ambiguous element a test uses** has an answer (400, naming the elements);
- each answer is **one of that element's candidates** (400).

**Then:**
1. **Mapping:** unchanged and changed elements map to their match, answered ambiguous elements to the chosen candidate, and missing or "none" stay unmapped.
2. **Repairs:** a used element is repaired only if its current locator doesn't find the mapped element. Choosing the element the old locator already finds changes nothing.
3. **Page object:** `repair_page_object` changes **only the locator line** (`self.<prop> = page.<locator>`) and its comment line for each repaired element. The new locator is the first unique, stable one, as in Step 3. It is saved as a new `page_object` version with **source `repair`**, the same plan version, and a note like "Repair from rescan #1: username_input (#1), sign_in_button (#4)".
4. **The plan and the tests file are not touched.** What the tests do and check can't change: no plan version, so no intent changes; no tests version, so the Step 3 intent check passes as before.
5. **Saved:** the rescan's answers, `id_map`, the changes, the unresolved elements, the text warnings, and the kept elements.
6. **Returned:** the code checks (now against the rescan), the changes, the unresolved elements, the warnings, and the **affected tests** (those whose cases use a repaired element).

The model isn't involved, so nothing goes to `model_calls.jsonl`.

## 7. Storage

New table `rescans`:

| Column | What |
|---|---|
| `plan_id` | the plan |
| `base_inspection_id`, `new_inspection_id` | what was compared |
| `comparison` | JSON: one item per old element (status, candidates with scores, evidence and locators, the cases that use it, its page object property), new elements, counts, text warnings, the page object and plan versions |
| `status` | `open`, `applied`, `superseded` |
| `choices`, `id_map`, `repairs` | set by G3 (`repairs`: changes, unresolved, warnings, kept elements) |
| `page_object_version`, `applied_at` | the repair version (NULL if no locator needed a change) |

The rescan itself is saved like any inspection in `data/inspections/`.

## 8. API

| Endpoint | What it does |
|---|---|
| `POST /api/plans/{id}/rescan` | Inspect the plan's URL again and compare. 409 before there is code |
| `GET /api/plans/{id}/rescans` | Rescan history, newest first |
| `GET /api/rescans/{id}` | One rescan with its comparison and both scans' details |
| `POST /api/rescans/{id}/apply` | **G3** (§6) |
| `GET /api/inspections/{id}?current=true` | The plan's current inspection (§5) |
| `GET /api/inspections` | Rescans carry `rescan_of` (plan, original inspection, status) |

## 9. How to use it

```bash
uv run uvicorn practice.server:app --port 8002     # practice site
uv run uvicorn runner.server:app --port 8001
uv run uvicorn backend.main:app --port 8000
```

The demo sequence:
1. Inspect `http://127.0.0.1:8002/`.
2. Design and approve the plan (G1), then generate the code.
3. Approve and run (G2): the tests pass.
4. Switch the practice site to v2 at `http://127.0.0.1:8002/admin`. Optionally run again to show the failures.
5. In **Maintain**, click **Rescan page**.
6. Answer the ambiguous Sign in button and approve the repairs (G3).
7. Click **Rerun the affected test**, then approve and run it (G2): it passes.

## 10. Tests

**Automated:** `uv run pytest` → **253 passed** (about 18 s).

| File | New tests | What they cover |
|---|---|---|
| `test_maintenance.py` | 21 | **Comparison:** the practice change sorted exactly as designed; evidence for the locator change; the old locator finding another element makes it ambiguous; an identical rescan is all unchanged; kinds never mix; two equal candidates are ambiguous; two old elements can't claim one new one. **Applying:** answers only from the candidates; renumbering and kept missing elements; a repair changes only 4 lines (2 locators + 2 comments); text checks are flagged, not changed. **API and G3:** rescan needs code; rescan changes nothing; G3 needs every ambiguous answer, and a valid one; **G3 repairs only locators** (plan, plan status and tests file unchanged; code ready against the rescan with the missing-element warning; current inspection; Recent label; no double apply; G2 rerun of the affected test with the repaired page object); choosing what the old locator finds needs no repair; supersession; code edited after the rescan; a second rescan compares with the repaired state; the Maintain tab is served. **Real browser:** the practice site's v1 and v2 scanned headless give the designed counts |
| `test_codegen.py` | 6 | The docstring is written in plain code (5 shapes of broken or missing docstrings); a statement on the `def` line moves into the body. 3 tests updated |
| `test_code_check.py` | 1 | An extra assertion (the live check's example.com URL check) is an error. 2 tests updated |

### Live check (2026-12-13, macOS, Apple M1 Pro, `qwen2.5-coder:7b`)

The backend and runner ran on a scratch data folder, with the practice site on port 8002.

| Step | Result |
|---|---|
| Inspect v1 | 5 elements |
| Design | 2 cases (794 / 351 tokens, **22.1 s**, with the team's live progress line). The 7B checked the error text on the wrong element and made TC2 log in. **Edited by the tester:** TC1 wrong password → "Wrong username or password." and empty password; TC2 tick Remember me → visible. Approved (G1) |
| Generate code, first try | **Syntax error:** the 7B opened its docstrings with `"""` and closed with `"`, also after the fix attempt (887 / 269 tokens, 18.3 s + fix 12.5 s) |
| Second try (after the docstring fix) | **Syntax error:** the 7B put the first statement on the `def` line and chained two assertions (10.9 s + fix 7.6 s) |
| Third try (after the `def`-line fix) | Ready after the fix attempt (9.1 s + 10.0 s), **but** with URL and title assertions that no case asked for (`to_have_url('https://example.com/login')`): only warnings, so the run would have failed on them |
| Fourth try (extra assertions are errors now) | **Ready first time, exactly the approved checks** (881 / 190 tokens, **7.8 s**) |
| Run #1 (G2), v1 | **2/2 passed**, 1.6 s |
| Switch to v2, Run #2 (G2) | **0/2**: TC1 times out waiting for the "Username" textbox; TC2 for the Remember me checkbox (22.2 s) |
| **Rescan** | **1 s.** 2 unchanged, 1 locator changed, 1 ambiguous, 1 missing, 3 new. Username: proposed `get_by_role("textbox", name="User name")`, 74 %, with evidence. Sign in: "Which element is 'Sign in' now?", Continue 48 % and the header Sign in 25 % (marked: the old locator finds it). Screenshots side by side with the boxes |
| Answer: Continue | "Approve 2 repairs (G3)" enabled |
| **G3** | Page object v5 (`repair`): 2 locators changed. Plan v2 still approved, tests v4 untouched. Code ready, with the warning "Element #3 (Remember me) wasn't found…, so TC2 will likely fail". "Rerun the 1 affected test" |
| **Run #3 (G2)**, only TC1 | **Passed**, 1.2 s, page object v5. History: Run #3 1/1, Run #2 0/2, Run #1 2/2 |
| Reload → Recent inspections | The rescan listed as "rescan for plan #1 · applied". Reopening: the current inspection (User name, the rescan's screenshot), Maintain shows "Ambiguous: you chose Continue", Code "Ready to run" |
| Second rescan (v2 again) | Compared with the repaired state: 6 unchanged, 1 missing, 0 new, nothing to repair |

No server errors, no browser console errors, no temporary run folders left behind.

**What the live check changed:**
1. **Docstrings are written in plain code** (`codegen.with_docstring`). The prompt no longer asks for one, and a broken one from the model is dropped.
2. **A statement on the `def` line moves into the body** (`codegen.clean_function`).
3. **Assertions that aren't in the approved case are errors**, not warnings, and so is an assertion that matches no kind of expected result. Step 3 had made them warnings because they make a test stricter. Live, the 7B kept adding URL and title checks with made-up values (example.com), which made correct code fail. Now the fix attempt is told to remove them, and they can't run. Extra steps were already errors.
4. Small UI fixes: an answered ambiguous element says "you chose …" after G3; the rescan status line is cleared after approval; the "not found in the last rescan" chip on the Inspect tab.

## 11. Limits and open points

- **Matching is plain code with fixed weights.** It handles renamed ids, labels and texts, and moved elements. It can't recognise an element whose kind changed (a link that became a button) or that moved into an iframe. Those show up as missing and new.
- **Thresholds are fixed** (0.35, 0.6, 0.1). They come from the practice site and the brief's need for a visible ambiguous case, not from a larger study.
- **A missing element is never repaired automatically.** Its tests keep the old locator and fail. The tester revises the case (Run tab feedback, or the Plan tab).
- **The Plan tab's element lists** use the current inspection after a reload. In the same browser session, other tabs switch after "Approve repairs".
- **The Docker images were not rebuilt** in this step (as in Step 4). `docker compose config` passes with the new `practice` service. Build and try it before the submission (Step 8).
- **The browser may cache old frontend files** after an update (seen in the live check). A hard reload fixes it.

## 12. What Step 6 can use

- **Versions:** the repair is a normal `page_object` version (source `repair`, with its note), so Step 6's diff shows exactly the changed locator lines, and restore works like any other version.
- **Timing:** rescans have no model time; their browser time is the inspection's `scan_seconds`. Step 6's session and page averages only need `model_calls.jsonl`.
