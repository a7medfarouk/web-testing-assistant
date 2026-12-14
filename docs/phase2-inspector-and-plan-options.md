# Inspector and plan options: script-driven buttons, more actions and checks, waits

**Date:** 2026-12-14, after Phase 2 Step 6. **Context:** gaps found in a full run on automationexercise.com
(the ones still open are listed under [Limitations](../architecture.md#limitations)), and two plan-editor requests from the team:
- more options for steps and expected results (e.g. "button is enabled");
- a way to wait for a result.

Approved as three parts: the inspector fix, the extra actions and checks, and the wait. Built as proposed.

## 1. Inspector: buttons with no href and no role

### Root cause

On https://automationexercise.com/ every product has two "Add to cart" buttons, one in the card and one in an overlay shown on hover. Both are written as:

```html
<a data-product-id="1" class="btn btn-default add-to-cart"><i class="fa fa-shopping-cart"></i>Add to cart</a>
```

They have no `href` and no role, and jQuery adds the click handler in script. The inspector's `COLLECT_JS` selector took:
- `a[href]`;
- buttons, inputs, selects and textareas;
- elements with an ARIA role.

So none of the 74 "Add to cart" buttons on the page was collected, hidden or not. Three related problems showed up on the same page:
- `guess_role` called every `<a>` a link, but Playwright gives an `<a>` with no href no role, so the role locator would have matched nothing;
- icon fonts put private-use characters in the text (`" Products"`), which broke text and role locators;
- `a[href="javascript:void();"]` was offered as a locator for 12 different buttons.

### Fix (`runner/inspector.py`)

- **Collected now:** besides the selector, an element is collected when:
  - it has `onclick`, or `tabindex` ≥ 0;
  - or it has `cursor: pointer` while its parent does not.

  Such an element is skipped when it holds a real control, or when an ancestor was already collected. That keeps it to the element you actually click.

  Each element records how it was found in `found_by`:
  - **`onclick`**;
  - **`tabindex`**;
  - **`pointer_cursor`**: the UI shows a **clickable?** chip, because a pointer cursor is a guess.

  Tags that are never clickable on their own are skipped: html, body, label, option, script and similar.
- **`clipped: true`:** an element that lies wholly outside an ancestor with `overflow` other than visible. This is how the hover overlay hides its buttons, while Playwright still counts them as visible. The table shows an **inside a hidden area** chip. Plan validation warns that a step may need to reveal it first (e.g. hover).
- **Roles:** an `<a>` without href gets no role, as in Playwright.
- **Icon characters** (U+E000–U+F8FF) are stripped from text, labels and names. When the text had any, two extra role candidates are tried:
  - an exact match on the raw text;
  - `get_by_role(role, name=re.compile("^\\W*Home$"))`, for icons drawn with CSS `::before` that end up in the accessible name.
- **New locator candidates:**
  - `css_data_id`: `a[data-product-id="1"]`, for any `data-*id` attribute;
  - `css_scoped`: tag plus meaningful classes, alone or under one or two ancestor classes (`.overlay-content a[data-product-id="1"]`, `button.cart`). Classes that only describe look or state (`btn`, `col-sm-4`, `active`, …) are skipped.

  Each candidate is tested for uniqueness on the live page like the others.
- `css_href` ignores `javascript:` hrefs.

### Result on the live site

| Page | Before | After |
|---|---|---|
| `/` | no "Add to cart" | 159 elements: all 74 "Add to cart" (34 marked as inside a hidden area) plus 3 carousel dots, each "Add to cart" with a unique scoped locator. Home and Cart now have a role locator. 7 elements have no stable unique locator (logo, dots, 2 icon links, "View Cart" in the hidden popup) |
| `/product_details/1` | "Add to cart" only by position | `get_by_role("button", name=re.compile(...))` and `button.cart`, both unique |
| `/login` | — | 18 elements; only the logo lacks a stable locator |

**Rescans:** an inspection saved before this change has none of these elements. A rescan lists them as **new**, which is correct, but expect a long "new" list on the first rescan.

## 2. Plan: actions and checks

The lists live in `backend/plan_design.py` (`ACTIONS`, `CHECKS`) and are copied in `frontend/plan.js`. `tests/test_frontend.py::test_plan_editor_lists_match_the_backend` now fails if the copies differ.

### Actions (13, was 6)

| Group in the editor | Actions | Playwright |
|---|---|---|
| Typing | fill\*, type\* (key by key), clear, press\*, select\*, upload\* | `fill`, `press_sequentially`, `clear`, `press`, `select_option`, `set_input_files` |
| Mouse | click, double_click, hover | `click`, `dblclick`, `hover` |
| Checkboxes | check, uncheck | `check`, `uncheck` |
| Focus | focus, blur | `focus`, `blur` |

\* needs a value.

- **Upload:** the value must be one of the runner's sample files: `sample.txt`, `sample.png` or `sample.pdf`. The editor offers a drop-down. The runner writes the files into each run folder (`runner/executor.py`, `SAMPLE_FILES`), so a test never reads a path the tester typed.
- **Element fit:** validation checks that an action fits its element:
  - upload on anything but a file input is an **error**;
  - fill on a checkbox, check on a text field, select on a non-select and similar are **warnings**.

### Expected results (25 checks, was 8)

| Group | Checks |
|---|---|
| State | visible, hidden, enabled, disabled, checked, unchecked, editable, read_only, focused, empty |
| Content | element_text (contains), element_text_is, element_text_absent, element_value, attribute (name + value), has_class |
| Browser validation | invalid (the browser rejects the field), validation_message (its exact message) |
| Page | url_contains, url_is, title_contains, title_is, page_text, page_text_absent |
| Dialog | alert_text |

- **Browser validation** covers `required` and `type=email` fields. There the browser blocks the submit and nothing appears in the page text, so the model used to invent page messages. Playwright: `not_to_have_js_property("validationMessage", "")` and `to_have_js_property("validationMessage", v)`.
- **Attribute** needs an attribute name (letters, digits, `-`, `_`, `:`). Its value may be empty, as may element_value's.
- The editor groups both lists, with a short description on each option.

## 3. Waiting: "wait up to N s" per expected result

**Options considered:**
- a static `wait` step;
- a timeout on each expected result.

**Chosen:** the timeout, `timeout_s`, from 1 to 60 s.
- Playwright's `expect` already retries until its timeout, so the test passes as soon as the result appears, and fails with a clear message if it doesn't.
- A static wait always costs its full time, and is still flaky when the page is slower than the wait.
- It also keeps the wait next to the thing being waited for, which is what the tester means ("the popup can take up to 10 s").

**How it works:**
- **Default:** 5 s, the runner's `expect` timeout. Leaving the box empty, or entering 5, means the default.
- **Code:** the assertion gets `timeout=<ms>`, e.g. `to_be_visible(timeout=10000)`. For `alert_text` it becomes `po.wait_for_alert(timeout_ms=...)`.
- **Run time limit:** the run limit grows by each selected test's waits beyond 5 s: 120 s plus the extra, at most 300 s (`main._run_timeout`).
- **Warning:** when a case's waits add up to more than 60 s.
- **Intent:** a longer wait counts as a looser check in plan revisions and diffs ("waiting up to 20 s (looser)").

## 4. Code generation and checks

- **The code prompt lists only the actions and checks the approved cases use.** It also gives each step and expected result as a `write` line, the exact Python to write. On automationexercise.com the model had added `example.com` URL and title assertions in 4 of 4 calls; in the live check below it wrote the tests right first time, in 3.3 s.
- **Assertions are read back strictly** (`code_check`):
  - the matcher and arguments must match the check exactly;
  - `timeout=` is the only keyword allowed. Any other keyword (`ignore_case=True`, `use_inner_text=True`, …) is an **error**, because it changes what the assertion accepts.
- **Stronger forms still count:** `to_have_text` (exact) for "text contains", and `to_have_url` / `to_have_title` for the "contains" checks. This keeps the Step 3 rule.

  **Changed meaning:** `to_have_text` is now read as `element_text_is`. A plan that says "text contains" still accepts it as stronger, but a test written with `to_have_text` for an exact-text check now needs the plan's check to be `element_text_is`.
- `set_input_files` is allowed only inside page object methods. Its argument must be the method's parameter or a sample file name, and the tests can't call it directly.
- When a locator uses `re.compile(`, the page object, and a repaired one (`maintenance.repair_page_object`), gets `import re`.

## 5. Tests

**New tests:**
- `tests/test_plan_options.py` (44):
  - every action and check round-trips through validation;
  - the exact code written for each;
  - loosened or changed assertions are errors;
  - default and custom waits, and the run time limit;
  - upload safety;
  - the prompt lists only the forms in use;
  - `import re` for pattern locators;
  - intent changes for waits;
  - a **real run** on a local page with hover, upload, double-click, focus, blur, invalid, attribute and a 12 s wait. The same case without the wait fails.
- `tests/test_inspector.py` (8): a local shop page with href-less buttons in cards and a hover overlay. It checks `found_by`, `clipped`, icon stripping, the regex role locator, the data-id and scoped candidates, and `javascript:` hrefs.

**Changed tests:**
- `tests/test_frontend.py`: the plan editor's lists match the backend.
- `tests/test_maintenance.py`: a repaired pattern locator brings its import.
- **Browser tests:** they skip unless Chromium really starts (`tests/chromium_check.py`). Before, they failed when Playwright expected a different Chromium build than the one installed.

**Results:**
- `uv run pytest`: **328 tests**.
- In the runner image: 328 passed.
- On a machine without a working Chromium: 315 passed, 13 skipped.

## 6. Live check

On a scratch data folder, with a throwaway runner container and the local Ollama (`qwen2.5:7b-instruct`; `qwen2.5-coder:7b` wasn't pulled on this machine):

1. **Inspect** https://automationexercise.com/: 159 elements, 7.4 s.
   - The "Add to cart" rows show their scoped locators.
   - The overlay copies show **inside a hidden area**.
   - The new rows show **clickable?**.
2. **Design** (5 ticked elements, a goal, requirements that say the popup can take up to 10 s): 2 cases, 22.6 s.
   - The model used **hover** before the click, `timeout_s: 10` on the popup text, and `element_text_is` / `element_text_absent`.
   - It left the element empty on the text checks, which was flagged as an error.
3. **Edit** in the editor:
   - click the overlay copy (#48);
   - change the popup text to `page_text`;
   - set "wait 10 s" on the Continue Shopping button;
   - delete the second case.

   Saved as v2: 0 errors and 4 accurate warnings (hidden area, hidden popup, a position-only locator).
4. **Approve** the plan (G1). **Generate code:** ready on the first call, 3.3 s, with no invented URL or title assertions.
   - The page object uses `.features_items .productinfo a[data-product-id="1"]` and `.overlay-content a[data-product-id="1"]`.
   - The tests use `to_be_visible(timeout=10000)`.
5. **Run (G2):** **1/1 passed**, 10.8 s. The screenshot shows the "Added!" popup.

**Found and fixed during the check:**
- the wait box squeezed the element drop-down at narrow widths;
- the hidden-area tooltip said "0 px area", which doesn't describe the overflow case.

## 7. Not done

The gaps still open are listed under [Limitations](../architecture.md#limitations) in `architecture.md`: element counts and list rows, pages behind earlier steps, test data and accounts, logic errors the validation doesn't catch, ads in inspections, and iframes. Tests across several pages are out of scope by the team's decision (one page per plan).
