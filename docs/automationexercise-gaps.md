# Gaps found on automationexercise.com

**Date:** 2026-12-14, after Phase 2 Step 6, on macOS (Apple M1 Pro) with `qwen2.5-coder:7b`.

**What we did:** ran the assistant end to end on https://automationexercise.com/signup:
- inspect;
- design with the model, review, approve (G1);
- generate code, review;
- run (G2);
- rescan.

Then we inspected 9 more pages of the site and tried a test that crosses two pages. The goal was to find what the assistant needs before it can test this site properly.

**Update 2026-12-14:** the inspector fixes, the new actions and checks, and the shorter code prompt are done. See [phase2-gaps-inspector-and-plan-options.md](phase2-gaps-inspector-and-plan-options.md). Done items are ticked below.

**Not done on purpose:** no test registered a real account on the site (creating accounts needs the team's explicit OK). The login and signup cases use wrong or already-registered details, so nothing was created.

Everything is saved in the team's local `data/`:
- plans **#7** (signup page) and **#8** (product page → cart);
- runs **#8** and **#9**;
- rescan **#5**;
- 10 inspections, all listed under Recent inspections.

## 1. What happened

| Step | Result |
|---|---|
| Inspect `/signup` | 22 elements, 5.5 s. 7 iframes skipped (ads). 4 of the 22 "elements" are ad links. The login and signup inputs have no labels; they're found by `data-qa` or placeholder |
| Design (goal: login and signup reject wrong or duplicate details; requirements from the site's own Test Cases page) | 6 cases, **41.8 s**, 1,034 / 948 tokens. Approval blocked correctly (1 error, 5 assumptions). The model **invented** a "correct" login with made-up credentials and the text "User is logged in", and wrote placeholder messages ("Error message for empty name") for the empty-field cases |
| Tester edit, G1 | Kept the 3 documented behaviours: wrong login, duplicate email, newsletter subscription. Approved |
| Generate code | **Not ready, twice** (2 × generation + fix attempt, 17–24 s each). Every test had invented `to_have_url('http://example.com/login')` / `to_have_title('Login Page')` lines. Caught as 6 errors each time |
| Tester edit | Deleted the 6 invented lines. Ready |
| **Run #8 (G2)** | **3/3 passed**, 7.5 s. The runner blocked ad, ad-tracking and reCAPTCHA frames from other hosts |
| Rescan of `/signup` | 22 unchanged, 0 changed or new (the ads happened to be the same) |
| Other pages: `/`, `/products`, `/product_details/1`, `/view_cart`, `/contact_us`, `/test_cases`, `/api_list`, `/products?search=top`, `/brand_products/Polo` | All inspected, 4.7–8.7 s, 16–96 elements, none hit the 300 cap. Details in §2 |
| Product → cart (plan #8) | The model put the cart checks on the "View Cart" link, treated the "added to cart" popup as a browser alert, and wrote cases that rely on an earlier case's cart. After a tester rewrite into one case, the code was ready first time (9.6 s). **Run #9 passed** (4.3 s), but the cart could only be checked by URL and "page contains Blue Top / Rs. 500" |

## 2. Checklist

**P1** blocks whole groups of tests on this site. **P2** makes tests wrong or fragile. **P3** is polish.

### P1: needed to test the site's main flows

- [ ] **Tests across several pages** (brief-check gap G-1, now shown in practice).
  - **Problem:**
    - A plan has one inspection, so steps and element checks can only use that page's elements.
    - Product → cart → checkout, login → account, and signup → "Enter Account Information" all cross pages.
    - In plan #8 the model checked the cart's contents on the "View Cart" link, because it couldn't point at cart elements.
  - **Fix:**
    - A plan holds several inspected pages, and each step says which page it acts on;
    - one page object per page;
    - code generation and `code_check` handle several page objects;
    - element checks are allowed on any of the plan's pages.
- [x] **Clickable elements without `href` or a role are missed.** **Done** ([phase2-gaps-inspector-and-plan-options.md](phase2-gaps-inspector-and-plan-options.md) §1): elements with `onclick`, `tabindex` or a pointer cursor are collected, with `found_by`. Overlay copies are marked `clipped`. All 74 "Add to cart" buttons now have a unique scoped locator.
  - **Problem:** the home page's 34 products have "Add to cart" buttons that are `<a data-product-id=… class="add-to-cart">` with no `href`. The inspector found **none** of them.
  - **Fix:** in `runner/inspector.py` (`COLLECT_JS` selector), also collect elements with `onclick`, `tabindex`, `cursor: pointer`, and `a` without `href`.
- [ ] **Pages that need earlier steps can't be inspected.**
  - **Problem:** some pages are only reached after steps, so a URL alone can't open them:
    - "Enter Account Information" appears after the signup POST;
    - the cart is empty in a fresh browser, so cart rows can't be inspected;
    - checkout and payment need a login;
    - "Account Created!" and "Delete Account" come later still.
  - **Fix:** "inspect after steps". The runner performs approved steps (e.g. add to cart, log in), then scans the page it reached. The steps are stored with the inspection so a rescan can repeat them.
- [ ] **Test data and accounts.**
  - **Problem:**
    - registration needs a new email on every run;
    - login needs real test credentials, and the model invented some;
    - the site's own test cases end with "Delete Account".
  - **Fix:**
    - placeholders in step values (e.g. `{unique_email}`), filled in at run time;
    - test credentials kept in config, never sent to the model or written into the code;
    - an optional clean-up step.
  - **Needs the team's decision:** registering accounts on a public site.
- [x] **The model adds URL and title assertions nobody asked for.** **Done** with the first fix ([phase2-gaps-inspector-and-plan-options.md](phase2-gaps-inspector-and-plan-options.md) §4): the prompt lists only the forms in use, with the exact line to write for each step and result. The plain-code assertions option is still open.
  - **Problem:**
    - 4 of 4 code calls on plan #7 (2 generations and 2 fix attempts) asserted `example.com` URLs and invented titles;
    - the checks block the code, so a tester has to delete the lines;
    - the fix attempt never removes them (about 19 s wasted each time).
  - **Cause:** the code prompt (`codegen.build_messages`) lists every assertion form, including `url_contains` and `title_contains`, even when no case uses them. On plan #8, which does use `url_contains`, the model wrote correct code first time.
  - **Fix:**
    - list only the assertion forms the approved cases use;
    - better still, write the assertions in plain code from the plan, since the expected results are fully structured. Then the model only writes the steps, or nothing.
- [ ] **Missing actions and checks.** **Partly done** ([phase2-gaps-inspector-and-plan-options.md](phase2-gaps-inspector-and-plan-options.md) §2): hover, upload, the browser's validation message, and 19 more actions and checks. Element counts and list rows are still open.

  | Missing | Needed for |
  |---|---|
  | ~~`hover` action~~ **done** | Product cards show "Add to cart" on hover |
  | ~~`upload` action (with a fixture file in the runner's temp folder)~~ **done** (sample.txt/png/pdf) | Contact Us has a file input |
  | ~~Check of the browser's own validation message (`required`, `type=email`)~~ **done** (`invalid`, `validation_message`) | Empty or invalid fields on login, signup, subscription and contact: the browser blocks the submit, and nothing appears in the page text. The model made up page messages instead |
  | Element count (e.g. "8 results") | Search results, brand pages |
  | A check on one row of a list or table (e.g. "the cart row for Blue Top shows quantity 2") | Cart and checkout. Today only "page contains Blue Top" is possible |

### P2: correctness and robustness

- [ ] **Plan validation misses logic errors the model made here.**
  - **Problem:**
    - cases that rely on an earlier case's state, when each test starts in a fresh browser;
    - clicking an element that was hidden when inspected, with no earlier step that shows it;
    - `alert_text` for a popup box in the page, which isn't a browser dialog.
  - **Fix:**
    - warn when a case's first action is on a hidden element;
    - in the prompt: "every case starts in a fresh browser at the page URL", and "alert means a browser dialog; a box in the page is checked with page or element text".
- [ ] **Repeated items.**
  - **Problem:**
    - 34 "View Product" links and 2 × 34 "Add to cart" buttons;
    - carousel slides repeated 3 times (hidden copies share one locator);
    - every element is a fixed locator, so "the first search result" or "the product called X" can't be expressed, and a rotating carousel makes tests flaky.
  - **Fix:**
    - locators scoped to an item, e.g. `locator(".product").filter(has_text="Blue Top")`;
    - the plan can name an item by its text.
- [ ] **Locator quality.** **Mostly done** (§1 of the doc above); the form index is still open.

  | Seen | Fix |
  |---|---|
  | The product page's "Add to cart" and the cart popup's "View Cart" only have position paths (`html > body > section > …`). 6–28 such locators per page | **Done:** `css_data_id` and `css_scoped` candidates. "View Cart" in the popup still has only a position path |
  | `a[href="javascript:void();"]` offered for 12 different buttons | **Done:** `javascript:` hrefs are ignored |
  | `get_by_role("link", name=" Products")`: the name includes an icon-font character | **Done:** stripped, plus a pattern role locator for CSS icons |
  | Every element's `form` is just "form": the site's 3 forms have no id or name | Record the form's index or `action` |
- [ ] **Ads in inspections.**
  - **Problem:**
    - the inspection records ad elements (4 on `/signup`, 11 on `/`, the "Discover more" block) and skips 7–15 ad iframes;
    - the runner blocks those hosts during runs, so the inspected page differs from the page tests see;
    - ads that change between scans would show up as false "new" or "missing" elements in a rescan (not seen this time).
  - **Fix:** block the same third-party hosts during inspection, or mark elements inside ad containers (`ins.adsbygoogle`, Google ad iframes) and leave them out of plans and rescans.
- [ ] **Iframes aren't inspected.** Here they're all ads or reCAPTCHA, so little is lost on this site. Still a general gap.

### P3: polish

- [ ] The run's "blocked" list repeats long ad URLs, several per test. Group it by host.
- [ ] Long pages (`/`, `/products`): the screenshot covers only the top 6,000 px, so lower elements have no box in the preview.
- [ ] Model time on this site: plan design 38–42 s for 6 cases, code 10–24 s per call. Worth a line in the resources section.
- [ ] The site's API Testing exercises (`/api_list`) are outside a UI assistant's scope. Say so in the limitations.
- [ ] Not seen from here, but possible: a cookie-consent popup for visitors from other regions would need a dismiss step before every test.

## 3. What already works on this site

- Inspection of every page tried, with `data-qa`, id and placeholder locators where the site has them.
- Plan validation flagged every invented value as an assumption, so nothing invented could be approved without the tester.
- Code checks blocked every invented assertion: nothing ran with made-up values.
- G1 and G2: both runs passed (4/4 tests). Test time is about 1.5–4 s per test.
- The runner's isolation blocked third-party frames, which made the runs faster and stable.
- The rescan of an unchanged page reported no changes.
- The browser alert handling in the page object is ready for Contact Us's "Press OK to proceed!" confirm.

## 4. Suggested order

1. ~~Code prompt: only the assertion forms that are used~~ **done**, or assertions in plain code. **Small, and removes a manual edit from every run.**
2. Inspector: ~~collect clickable elements without `href`, ignore `javascript:` hrefs, strip icon characters, add `data-product-id` and class candidates~~ **done**; block ad hosts (open).
3. ~~Hover and upload actions; checks for validation messages~~ **done**; element counts and list rows (open).
4. Plan validation and prompt rules for fresh-browser cases, hidden first actions, and alerts versus popups.
5. Multi-page plans and "inspect after steps". **Largest change:** it unlocks login, cart, checkout and registration.
6. Test data placeholders and credentials, plus a clean-up step, once the team decides on real accounts.
