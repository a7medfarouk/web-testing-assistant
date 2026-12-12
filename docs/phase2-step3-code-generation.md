# Phase 2 · Step 3: Test implementation (POM code generation and review)

**Goal:** turn the approved test plan into executable Playwright tests that use the Page Object Model (POM). Everything is checked before it can run, and the tester can review and edit the code.

**Brief items covered (Test implementation, 4 points):**
- generate executable Playwright tests using POM;
- check the syntax before execution;
- check the locators against the observed page elements;
- let the tester review the code.

The checks also enforce the quality rule "don't weaken assertions or change test intent".

**Status:** done and tested.
- 155 automated tests pass: 77 from Steps 1–2, unchanged, plus 78 new.
- Live end-to-end runs in the browser against the real backend, runner and `qwen2.5-coder:7b`.
- The generated files were run with real pytest-playwright in a visible browser against the live page (§10).

**Decisions (approved 2026-12-12):**

| # | Question | Choice |
|---|---|---|
| 1 | Who writes the code | **The model writes the tests.** The page object is generated in plain code from the inspection. Strict checks on both files |
| 2 | Auto-fix | **One automatic fix attempt**, with the check errors sent back to the model; then the tester decides |
| 3 | Editor | **CodeMirror 5 from a CDN** (syntax highlighting). If it can't load, a plain editor with line numbers is used automatically |
| 4 | A locator that wasn't observed | **Error.** It blocks "Ready to run" |
| 5 | Gate G2 (approve the run) | **In Step 4**, as "Approve and run" |

---

## 1. Summary of changes

| File | Change | Lines |
|---|---|---|
| `backend/codegen.py` | **New.** Names; the page object generator; check → assertion mapping; prompt and JSON schema; assembling the test file; the model call with one fix attempt | +425 |
| `backend/code_check.py` | **New.** All checks (§5): syntax, imports, unsafe code, locators against the inspection, POM rule, page object members, intent | +572 |
| `backend/db.py` | `artifact_versions.plan_version`; new source `generator`; a migration that rebuilds the table for older databases | +54 / −18 |
| `backend/main.py` | `POST /api/plans/{id}/code`; `GET /api/plans/{id}` returns `code` (checks, `stale`, `ready`); code saves and restores return the checks | +107 / −8 |
| `frontend/code.js` | **New.** Code tab: generate, CodeMirror or plain editor, file tabs, problems with jump-to-line, locators table, page preview, save | +488 |
| `frontend/index.html` | Code stage button gets `data-stage="code"`; new Code screen (`#stage-code`); loads `code.js` | +68 / −1 |
| `frontend/app.js`, `plan.js` | Code stage switching; the Code button unlocks when the plan is approved | +4 / −2 |
| `frontend/style.css` | Code screen styles | +101 |
| `tests/code_fixtures.py` | **New.** Shared Login Portal inspection, approved plan and good tests | +84 |
| `tests/test_codegen.py` | **New.** 20 tests: names, page object, escaping, locator choice, prompt, file assembly, fix attempt | +202 |
| `tests/test_code_check.py` | **New.** 47 tests: every check rule, including tampered code | +242 |
| `tests/test_api.py` | 9 new tests: generation, fix attempt, model errors, tester edits, stale code, Code tab served | +121 |
| `tests/test_db.py` | 2 new tests: `plan_version` kept on restore; migration of a Step 2 database | +42 |

No new runtime dependency. pytest-playwright is only used for the manual "does it run" check here; Step 4 adds it to the runner.

## 2. The flow the tester sees

1. Approve the plan in the Plan tab (G1). The **Code** tab unlocks and the hint says "Next: generate the code in the Code tab".
2. Click **Generate code**:
   - the backend builds the page object from the saved inspection, with no model involved;
   - the model writes one test per approved case;
   - both files are checked;
   - if the tests have errors, the model gets **one** fix attempt with the error list.
   Both files are saved as new versions either way, so the history shows exactly what was generated.
3. **Review:**
   - the locators table shows each page-object property with its element, strategy, and whether it's unique and stable. Hovering a row highlights the element in the page preview, and clicking it jumps to the line;
   - the editor has two tabs, **Page object** and **Tests**, each with its file name, version and error count;
   - the problems list says file · line · case: message. Clicking a problem opens that file at that line, and the line is coloured.
4. **Edit and Save and check.** Each save is a new version (source `tester`) and is checked again.
5. **"Ready to run"** appears when there are no errors and the code belongs to the currently approved plan. Running it (G2) is Step 4.
6. **The plan changes later:**
   - the code is marked **Out of date** and Generate is blocked until the plan is approved again;
   - after re-approval the message says "This code is from plan version 2, but version 3 is approved now", and **Generate code again** is enabled.

## 3. The generated code

### Page object (plain code, `codegen.build_page_object`)

```python
"""Page object for "WebDriver | Login Portal".

Generated by the Web Testing Assistant from inspection webdriveruniversity.com_20261212_151314_980564
(plan 1, version 2). Every locator below was observed on the
page and matched exactly one element. Don't add locators by hand: rescan the page.
"""
from playwright.sync_api import Page


class LoginPortalPage:
    URL = "https://webdriveruniversity.com/Login-Portal/index.html"

    def __init__(self, page: Page):
        self.page = page
        self.alerts = []  # browser alerts seen so far (they are accepted)
        page.on("dialog", self._on_dialog)
        # element #2 · <input> Username · placeholder · unique, stable
        self.username_input = page.get_by_placeholder("Username", exact=True)
        # element #3 · <input> Password · placeholder · unique, stable
        self.password_input = page.get_by_placeholder("Password", exact=True)
        # element #4 · <button> Login · role · unique, stable
        self.login_button = page.get_by_role("button", name="Login", exact=True)
        self.body = page.locator("body")

    def open(self):
        self.page.goto(self.URL)

    def fill_username_input(self, value: str):
        self.username_input.fill(value)
    ...
    def wait_for_alert(self, timeout_ms: int = 5000) -> str:
        """Text of the next browser alert, waiting up to timeout_ms."""
        ...
```

**Rules:**
- **Only the elements the plan uses**, in page order.
- **Locator:** the element's first locator with `unique: true`, preferring `stable: true`, taken as-is from the inspection's `code` field. An element with no unique locator raises an error; G1 already blocks such plans.
- **Names:**
  - class: the last part of the page title + `Page` (`WebDriver | Login Portal` → `LoginPortalPage`);
  - property: label/text/placeholder/... + a tag suffix (`username_input`, `login_button`, `home_link`). Names are made unique (`_2`) and never clash with keywords or fixed members;
  - file: `login_portal_page.py`;
  - variable in tests: `login_portal`. It's never `page`, which is the pytest fixture.
- **One action method per element and action** the plan uses (`fill_*`, `click_*`, `check_*`, `uncheck_*`, `select_*`, `press_*`).
- **Alerts:** the dialog handler is registered in `__init__`, before `open()`, so an alert that appears quickly is never missed. Alerts are accepted, and `wait_for_alert()` returns the next one's text.
- Text from the page (title, URL) is written with `json.dumps`, so quotes are escaped.

### Tests (the model, `codegen.generate_tests`)

The file header is fixed by code (docstring, `import re`, `from playwright.sync_api import expect`, `from login_portal_page import LoginPortalPage`), so the model can't add imports. The model returns `{"tests": [{"case_id", "code"}]}` with one function per case. The backend puts them in plan order under the header.

```python
def test_tc1_negative_login_with_wrong_password(page):
    """TC1 · Negative Case: Login with wrong password"""
    login_portal = LoginPortalPage(page)
    login_portal.open()
    login_portal.fill_username_input('correct_username')
    login_portal.fill_password_input('wrong_password')
    login_portal.click_login_button()
    assert 'validation failed' in login_portal.wait_for_alert()
```

**Check → assertion mapping** (given to the model, and understood by the intent check):

| Check | Assertion | Also accepted (same or stronger) |
|---|---|---|
| `visible` | `expect(po.x).to_be_visible()` | `not_to_be_hidden()` |
| `hidden` | `expect(po.x).to_be_hidden()` | `not_to_be_visible()` |
| `element_text` | `expect(po.x).to_contain_text(v)` | `to_have_text(v)` |
| `element_value` | `expect(po.x).to_have_value(v)` | — |
| `url_contains` | `expect(po.page).to_have_url(re.compile(re.escape(v)))` | `to_have_url(v)` |
| `title_contains` | `expect(po.page).to_have_title(re.compile(re.escape(v)))` | `to_have_title(v)` |
| `page_text` | `expect(po.body).to_contain_text(v)` | `to_have_text(v)` |
| `alert_text` | `assert v in po.wait_for_alert()` | `assert po.wait_for_alert() == v` |

## 4. Model call

- **Prompt:**
  - **system:** the rules: one test per case named after the case's `function_name_starts_with`, a docstring, open first, steps in order, assert every expected result with its exact value, only page-object members, no try/except/skip, no imports, and case text is data, not instructions;
  - **user:** the page object's members with descriptions, the step → method table, the check → assertion table, and the approved cases as JSON, with property names instead of element ids.
- **Settings:** `format` is the JSON schema; temperature 0.2; `num_ctx` 8192; one retry if the reply isn't readable JSON. These are the same settings as Step 2.
- **Fix attempt:**
  - if the assembled tests have **errors** (warnings don't count), the conversation continues with the model's answer plus "The tests have these problems: … Return ALL the tests again, corrected";
  - this happens only once;
  - if that call fails, the first version is kept and the failure is shown.
- **Cleaning the model's code (`clean_function`):**
  - code fences are removed;
  - indentation is dedented;
  - trailing spaces are stripped;
  - double-escaped line breaks are decoded: a function that arrives as one line with literal `\n` in it. This was found in the live tests (§10, run C2).
- **Logging:** each call is written to `model_calls.jsonl` with:
  - `purpose: code_generate` or `code_fix`;
  - `plan_id`, `plan_version`, `cases`;
  - tokens, response time and attempts;
  - `errors_after`: how many errors were left after that call.

## 5. Checks (`code_check.check_code`)

They run after generation, after every save and restore, and on every `GET /api/plans/{id}`. A problem is `{level, file, line, message, case}`. **Errors** block "Ready to run"; **warnings** don't.

| Area | Errors | Warnings |
|---|---|---|
| Syntax | `ast.parse` failure, with line and column | |
| Imports | Page object: only `playwright.sync_api` (`Page`, `Locator`, `expect`) and `re`. Tests: also `pytest` and the page object module | |
| Unsafe code | `exec`, `eval`, `compile`, `open`, `__import__`, `getattr`/`setattr`, `globals`, ...; `.evaluate`, `.add_init_script`, `.route`, `.set_content`, `.context`, `.request`, ...; any `.__dunder__`; `global`, `lambda`, `async def` | |
| Page object | Exactly one class; `URL` must be the inspected page (tests may only visit the approved target); `open()` and `wait_for_alert()` must exist | |
| **Locators** | Every locator call must equal an **observed** locator from the inspection (compared as code, so quotes and spacing don't matter) that was **unique** when scanned. Narrowing (`.nth()`, `.first`, `.filter()`, chained `get_by_*`) is an error, because the inspection didn't verify it. Every element the plan uses needs a property | A position-based (`stable: false`) locator |
| POM rule | Tests may not touch `page.*` (except creating the page object), build locators, navigate, use `try/except` or `with`, or call `pytest.skip`/`xfail`/`fail`. `po.page` only inside `expect(...)` for URL/title checks. Members must exist on the page object; `_private` members and `alerts` are internal | |
| **Intent** | Exactly one test per approved case (`test_<case id>_…`, one argument `page`), which creates the page object and calls `open()` before the first step. **Steps:** the same actions on the same elements with the same values, in order. Missing, extra, reordered and changed steps are all errors. **Expected results:** each one asserted with its approved value; a weakened, reversed or removed assertion is an error | An assertion that isn't in the case; an expected result checked before the last step; a test that doesn't belong to any case; an assertion it can't read |

**How intent is read:**
- Each page-object method is read to see what it really does. For example, `fill_password_input` is "fill element #3 with the argument", because its body is `self.password_input.fill(value)` and `password_input` was matched to element #3 through its locator.
- So renaming a method or property can't fool the check.
- An edit that makes a method do something else changes what the check sees.

## 6. Storage (`backend/db.py`)

- **`artifact_versions.plan_version`:**
  - code versions record the approved plan version they came from;
  - a tester's save keeps the plan version of the current code;
  - a restore keeps the restored version's plan version.
- **New source `generator`:** for the page object, which plain code generates and the model doesn't, so the history stays honest. The tests are `model`, and edits are `tester`.
- **Migration:** SQLite can't change a CHECK constraint, so `init_db` rebuilds a pre-Step 3 `artifact_versions` table: rename, create, copy every row, drop the old table, all in one transaction. A test covers it with a Step 2 database. Running it again does nothing.

## 7. API (`backend/main.py`)

| Endpoint | What it does |
|---|---|
| `POST /api/plans/{id}/code` | 409 unless the plan is approved; 404 without the inspection; 409 if an element has no unique locator; 502/504 on model errors (the failed call is still logged). Returns `page_object`, `tests`, `calls` (usage of each model call) and `code` |
| `GET /api/plans/{id}` | Adds `code`: `plan_version`, `stale`, `ready`, `problems`, `summary`, `locators`, `tests_by_case`, and the newest version numbers. It is `None` before any code exists |
| `POST /api/plans/{id}/versions` (kind `page_object` / `tests`) | Saves the tester's code and returns it with `code` (the new checks) |
| `POST /api/plans/{id}/versions/{kind}/{v}/restore` | For code kinds, also returns `code` |

`stale` means the plan isn't approved now, or the approved version isn't the one the code came from. `ready` = no errors and not stale.

## 8. UI (`frontend/code.js`, `index.html`, `style.css`)

- **Left column:**
  - plan version and code version;
  - a stale warning;
  - **Generate code** / **Generate code again**, with a live seconds counter;
  - the last generation's calls: tokens, time, attempts and errors left. A fix attempt is shown on its own line;
  - **Review** card: badge (No code yet / Unsaved edits / Not ready / Out of date / Ready to run), error and warning counts, "N of M cases have a test", and a hint;
  - page preview with numbered boxes.
- **Main column:** locators table, problems list, editor with file tabs, and **Save and check** in the tab bar.
- **Editor:**
  - CodeMirror 5.65.18 (`codemirror.min.js` + `mode/python`) is loaded from cdnjs when the tab first opens, with a 5 s timeout;
  - if it can't load, a textarea with a line-number gutter is used, with Tab inserting 4 spaces and problem lines marked in the gutter;
  - the line under the editor says which one is in use.
- **Safety:** unsaved edits trigger a `confirm()` before regenerating and a warning when leaving the page. All page and model text is shown with `textContent`, and CodeMirror renders text, not HTML.

## 9. How to use it

```bash
uv run pytest            # 155 passed
```

Start Ollama, the runner and the backend as in the README, then:
1. inspect a page;
2. design and approve the test plan in the **Plan** tab;
3. open **Code** → **Generate code**.

To try the generated files by hand, which Step 4 will automate, save both files into one folder and run:

```bash
uv run --project /path/to/web-testing-assistant --with pytest-playwright pytest --headed
```

## 10. Tests

**Automated:** `uv run pytest` → **155 passed**.

| File | New tests | What they cover |
|---|---|---|
| `test_codegen.py` | 20 | Class, module, variable and test names (including `Page` → `WebPage` and a variable never called `page`); unique and safe property names; the page object uses only plan elements and observed locators and compiles; escaping; locator choice; unknown elements; prompt content; file assembly (order, fences, trailing spaces, double-escaped `\n`); one call when good; one fix attempt with the errors; only one; JSON retry; a failed fix call keeps the first tests; no JSON at all → `ModelError` with usage |
| `test_code_check.py` | 47 | Good code is ready; quotes and spacing in locators don't matter; another observed locator of the same element is fine. Syntax errors with line numbers; 7 unsafe imports and names; `.evaluate` in both files. Unobserved locator, non-unique locator, position-based (warning), 3 kinds of narrowing, wrong URL, missing class or helper. 7 ways tests bypass the page object; try/except; missing import. Missing test, two tests for one case, extra test (warning); changed value, missing step, extra step, missing `open()`, non-literal value, reordered steps; weakened, removed and reversed assertions; assertion before the steps (warning); 3 equivalent or stronger assertions accepted; page text vs element text; a broken page object stops the test checks |
| `test_api.py` | 9 | 409 before approval; generation saves both files (`generator` / `model`, `plan_version`) and logs usage; the fix attempt is logged and noted; still-failing code is saved with its problems; model errors → 502 with nothing saved; tester edits are checked and keep `plan_version`, and restore makes it ready again; stale after a plan edit and after re-approval, regenerating clears it; code saved without generation isn't ready; the Code tab is served |
| `test_db.py` | 2 | `plan_version` on save, list and restore; migration of a Step 2 database (rows kept, `generator` and `plan_version` work afterwards, bad sources still rejected) |

### Live check (2026-12-12, macOS, Apple M1 Pro, `qwen2.5-coder:7b`, digest `dae161e27b0e`)

The backend and runner (headless for inspection) ran on a scratch data folder; the real `data/` folder wasn't touched. Page: `https://webdriveruniversity.com/Login-Portal/index.html`.

#### Run A: the full flow in the UI

| Step | Result |
|---|---|
| Inspect | 4 elements |
| Design (requirements given) | 2 cases, 682 prompt / 399 output tokens, 22.7 s. Acting as the tester I deleted TC2 (it guessed a welcome page after a correct login), confirmed TC1's guesses, saved v2 and approved it |
| Generate code | **Passed the checks first time**: 786 prompt / 150 output tokens, **9.6 s**, 0 errors, no fix attempt. CodeMirror loaded; locators table showed `username_input` #2, `password_input` #3, `login_button` #4, all unique and stable |
| Run the files by hand (`pytest --headed`) | The test **executed** in a visible Chromium: the alert assertion **passed**, then it **failed** at `expect(username_input).to_have_value('correct_username')`, actual `""`. The page clears the fields after a failed login. The requirement I had typed ("fields keep what was typed") was wrong, and the test correctly kept that real failure visible |
| Tamper in the editor | Changed `'validation failed'` to `'failed'` and replaced the password locator with `page.locator("#password")`, then saved → **5 errors, 2 warnings**: the unobserved locator, element #3 without a locator, the alert result not asserted with its approved value, plus follow-on errors about step 2 and expected result 3. Clicking the locator error opened the Page object tab at line 20 with the line marked |
| Revise the plan | Removed the two field checks → draft v3. Code tab: **Out of date**, "The plan changed after version 2 was approved", Generate blocked. Approved v3 → "This code is from plan version 2, but version 3 is approved now" |
| Generate again | 744 / 122 tokens, **5.2 s**, 0 errors → **Ready to run** |
| Run by hand | **1 passed** (2.6 s) |
| Fallback editor | Simulated a CDN failure: "Editor: plain (CodeMirror couldn't load)". Weakening the assertion and saving → 1 error; the gutter marked the lines; clicking the problem selected line 13 |
| Restore | Restoring tests v3 → `ready: true`, note "Restored from version 3" |

No server errors, and the only browser console error was from my own probe URL.

#### Runs C1–C4: a harder 3-case plan (scripted, same model)

The plan covered every check the Login Portal can show:
- TC1: fill, fill, click → `alert_text`;
- TC2: no steps → 4 × `visible` + `url_contains`;
- TC3: `press` Tab → `title_contains`, `page_text`, `element_value ""`.

| Run | Calls | Tokens (prompt / output) | Time | Errors left | Ran by hand |
|---|---|---|---|---|---|
| C1 | generate | 966 / 316 | 15.7 s | 0 | **3 passed** (4.6 s) |
| C2 | generate + fix | 966 / 328, then 1354 / 327 | 13.2 s + 13.7 s | 1 → 1 | — |
| C3 (after the fix below) | generate | 966 / 316 | 12.8 s | 0 | **3 passed** (3.6 s) |
| C4 | generate | 966 / 316 | 12.8 s | 0 | not run |

**C2:** the code itself was correct, but the model double-escaped the line breaks in its JSON, so each function arrived as one line with literal `\n`. That's a syntax error, and the fix attempt repeated it. A test function can't be one line, so `clean_function` now decodes `\n` when a function has no real line breaks (a test covers it). C3 and C4 ran after the change.

## 11. Limits and open points

- **The fix attempt couldn't solve an encoding slip.** The model repeated the same mistake (C2); the cleaning step now handles that case. Other errors after the fix attempt are left for the tester, by design.
- **One unobserved locator causes several follow-on errors.** The property isn't linked to an element any more, so its steps and assertions are reported too. Each message is true, but the list is long; the first error names the cause.
- **Actions run against a real page:** fill, click and press (Login Portal). `select`, `check` and `uncheck` are generated and checked in unit tests only, since this page has no such elements. Step 7's practice site should include them.
- **The model's docstring isn't enforced.** The prompt asks for one. The 7B wrote it in run A and left it out in runs C1–C4. Only intent is enforced.
- **The page object gets a new version on every generation,** even when it's identical.
- **CodeMirror needs internet** the first time. Offline, the plain editor is used.
- **After a browser reload, the UI can't reopen an earlier inspection** (this was true before Step 3). Plans and code stay in the database, but the Plan and Code tabs need `state.data` from an inspection made in that page session. A small "open a previous inspection" list would fix it; see the checklist.
- **Only `qwen2.5-coder:7b` was tried for code generation**, not the 3B.

## 12. How Step 4 uses this

- **Run only when `code.ready` is true,** and check the code again on the server right before the run. Never run stale code.
- **Gate G2 ("Approve and run")** creates a `runs` row with the exact `page_object_version` and `tests_version` (the columns exist since Step 1).
- **The runner writes two files** into a temporary folder: the page object as `<module>.py` (the tests import `from <module> import <Class>`) and the tests as `test_<name>.py`. Then it runs pytest-playwright, headed locally, with a timeout. It must allow navigation only to the page object's `URL` host.
- **Revisions from tester feedback** go through the same checks. The intent check is what stops a revision from weakening or removing an approved assertion. If the expected behaviour itself was wrong, as in run A, the tester changes the **plan** (new version, approval again), and the code is regenerated from it.
