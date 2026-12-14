"""The full set of steps and expected results, and the "wait up to" timeout, end to end:
plan validation → code generation → code checks (and the intent changes of run_review)."""
import copy

import pytest

from backend import codegen, plan_design as pd, run_review
from backend.code_check import check_code
from code_fixtures import INSPECTION, element, loc, plan

# The Login Portal inspection plus elements of the other kinds a check or action needs.
ELEMENTS = INSPECTION["elements"] + [
    element(7, "input", [loc('locator("[id=\\"agree\\"]")', "css_id")], type="checkbox", name="agree"),
    element(8, "input", [loc('locator("[id=\\"cv\\"]")', "css_id")], type="file", name="cv"),
    element(9, "select", [loc('locator("[id=\\"country\\"]")', "css_id")], name="country"),
    element(10, "p", [loc('locator("[id=\\"greeting\\"]")', "css_id")], text="Hi there", name="greeting"),
]
CLICK = {"action": "click", "element_id": 4, "value": ""}
FULL = {**INSPECTION, "elements": ELEMENTS}


def one_case(steps=(), expected=()):
    p = plan()
    p["cases"] = [{"id": "TC1", "title": "Everything", "steps": list(steps) or [CLICK],
                   "expected": list(expected), "assumptions": []}]
    return p


def exp(check, element_id=None, value="", **extra):
    return {"check": check, "element_id": element_id, "value": value, "basis": "requirement",
            "confirmed": True, **extra}


def messages(problems, level=None):
    return [p["message"] for p in problems if level is None or p["level"] == level]


# ---------- the lists stay in step with each other ----------

def test_every_check_has_a_way_to_be_written_and_every_action_a_call():
    assert set(codegen.ASSERTIONS) | {"alert_text"} == set(pd.CHECKS)
    assert set(codegen.ACTION_CALLS) == set(pd.ACTIONS)
    for action, (params, _) in codegen.ACTION_CALLS.items():
        assert bool(params) == pd.ACTIONS[action], action


# ---------- plan validation ----------

def test_new_actions_and_checks_validate():
    p = one_case(
        steps=[{"action": "hover", "element_id": 4, "value": ""},
               {"action": "double_click", "element_id": 4, "value": ""},
               {"action": "type", "element_id": 2, "value": "tom"},
               {"action": "clear", "element_id": 3, "value": ""},
               {"action": "focus", "element_id": 2, "value": ""},
               {"action": "blur", "element_id": 2, "value": ""},
               {"action": "upload", "element_id": 8, "value": "sample.pdf"},
               {"action": "check", "element_id": 7, "value": ""},
               {"action": "select", "element_id": 9, "value": "Egypt"}],
        expected=[exp("disabled", 4), exp("checked", 7), exp("read_only", 2), exp("invalid", 2),
                  exp("validation_message", 2, "Please fill out this field."),
                  exp("attribute", 1, "/home", attribute="href"), exp("has_class", 4, "primary"),
                  exp("element_text_is", 10, "Hi"), exp("element_text_absent", 10, "Error"),
                  exp("url_is", None, "https://example.com/x"), exp("title_is", None, "Login Portal"),
                  exp("page_text_absent", None, "Welcome"), exp("empty", 3), exp("focused", 2)])
    assert pd.validate_plan(p, FULL) == []


@pytest.mark.parametrize("step, level, text", [
    ({"action": "upload", "element_id": 8, "value": "C:/Users/me/secret.txt"}, "error", "sample files"),
    ({"action": "upload", "element_id": 2, "value": "sample.txt"}, "error", "file input"),
    ({"action": "check", "element_id": 2, "value": ""}, "warning", "checkboxes"),
    ({"action": "select", "element_id": 2, "value": "x"}, "warning", "drop-down"),
    ({"action": "type", "element_id": 4, "value": "x"}, "warning", "text fields"),
    ({"action": "type", "element_id": 2, "value": ""}, "error", "'type' needs a value"),
])
def test_steps_that_cant_work(step, level, text):
    problems = pd.validate_plan(one_case([step], [exp("visible", 1)]), FULL)
    assert any(text in m for m in messages(problems, level)), problems


@pytest.mark.parametrize("expected, level, text", [
    (exp("attribute", 1, "/home"), "error", "attribute's name"),
    (exp("attribute", 1, "/home", attribute="on click"), "error", "attribute's name"),
    (exp("checked", 2), "warning", "checkboxes"),
    (exp("invalid", 4), "warning", "only validates form fields"),
    (exp("page_text_absent", None, ""), "error", "needs a value"),
    (exp("visible", 1, timeout_s=0.5), "error", "whole number of seconds"),
    (exp("visible", 1, timeout_s=61), "error", "from 1 to 60"),
    (exp("visible", 1, timeout_s="soon"), "error", "whole number"),
])
def test_expected_results_that_cant_work(expected, level, text):
    problems = pd.validate_plan(one_case([], [expected]), FULL)
    assert any(text in m for m in messages(problems, level)), problems


def test_an_attribute_with_an_empty_value_is_a_real_check():
    assert pd.validate_plan(one_case([], [exp("attribute", 2, "", attribute="readonly")]), FULL) == []


def test_long_waits_in_one_case_are_a_warning():
    expected = [exp("visible", 1, timeout_s=40), exp("hidden", 4, timeout_s=30)]
    problems = pd.validate_plan(one_case([], expected), FULL)
    assert messages(problems) == ["If every expected result waited as long as it may, this case would take 70 s."]


def test_a_step_on_an_element_in_a_hidden_area_is_a_warning():
    clipped = copy.deepcopy(FULL)
    clipped["elements"][3]["clipped"] = True
    problems = pd.validate_plan(one_case([{"action": "click", "element_id": 4, "value": ""}],
                                         [exp("visible", 1)]), clipped)
    assert any("inside a hidden area" in m and "reveal it first" in m for m in messages(problems, "warning"))


def test_normalize_stores_wait_and_attribute_only_when_set():
    case = pd.normalize_case({"steps": [], "expected": [
        {"check": "visible", "element_id": 1},
        {"check": "visible", "element_id": 1, "timeout_s": "15"},
        {"check": "visible", "element_id": 1, "timeout_s": 0},
        {"check": "attribute", "element_id": 1, "attribute": " href ", "value": "/"},
    ]}, 1)
    first, waited, zero, attribute = case["expected"]
    assert "timeout_s" not in first and "attribute" not in first  # older plans keep their shape
    assert waited["timeout_s"] == 15 and "timeout_s" not in zero
    assert attribute["attribute"] == "href"


def test_the_model_sees_data_ids_and_hidden_areas():
    shown = pd.element_for_prompt({**ELEMENTS[3], "attributes": {"data-product-id": "1", "class": "x"},
                                   "clipped": True, "found_by": "pointer_cursor"})
    assert shown["attributes"] == {"data-product-id": "1"}
    assert shown["hidden_until_shown"] is True and shown["clickable_by_script"] is True
    assert "hidden_until_shown" not in pd.element_for_prompt(ELEMENTS[0])


def test_the_schema_offers_every_action_check_and_the_wait():
    schema = pd.response_schema()["properties"]["cases"]["items"]["properties"]
    assert schema["steps"]["items"]["properties"]["action"]["enum"] == list(pd.ACTIONS)
    expected = schema["expected"]["items"]["properties"]
    assert expected["check"]["enum"] == list(pd.CHECKS)
    assert expected["timeout_s"] == {"type": "integer"} and "attribute" in expected


# ---------- code: every form written by codegen is accepted by the checks ----------

ALL_EXPECTED = [
    exp("visible", 1), exp("hidden", 5), exp("enabled", 4), exp("disabled", 4), exp("checked", 7),
    exp("unchecked", 7), exp("editable", 2), exp("read_only", 3), exp("focused", 2), exp("empty", 3),
    exp("element_text", 10, "Hi"), exp("element_text_is", 10, "Hi there"),
    exp("element_text_absent", 10, "Error"), exp("element_value", 2, ""),
    exp("attribute", 1, "/home", attribute="href"), exp("has_class", 4, "primary"),
    exp("invalid", 2), exp("validation_message", 2, "Please fill out this field."),
    exp("url_contains", None, "Login"), exp("url_is", None, "https://example.com/Login-Portal/index.html"),
    exp("title_contains", None, "Login"), exp("title_is", None, "WebDriver | Login Portal"),
    exp("page_text", None, "Welcome"), exp("page_text_absent", None, "Error"),
    exp("alert_text", None, "validation failed", timeout_s=12), exp("page_text", None, "Done", timeout_s=30),
]
ALL_STEPS = [{"action": a, "element_id": e, "value": v} for a, e, v in [
    ("hover", 4, ""), ("double_click", 4, ""), ("type", 2, "tom"), ("clear", 3, ""), ("focus", 2, ""),
    ("blur", 2, ""), ("upload", 8, "sample.png"), ("check", 7, ""), ("uncheck", 7, ""),
    ("select", 9, "Egypt"), ("press", 2, "Enter"), ("fill", 3, "secret"), ("click", 4, ""),
]]


def write_tests(p, meta, header, var="po"):
    """The test file as the 'write' lines of the prompt put it together."""
    case = codegen.cases_for_prompt(p, meta["names"], var)[0]
    body = [f"    {var} = {meta['class']}(page)", f"    {var}.open()"]
    body += [f"    {s['write']}" for s in case["steps"]] + [f"    {e['write']}" for e in case["expected"]]
    return header + "\n\ndef test_tc1_everything(page):\n" + "\n".join(body) + "\n"


@pytest.fixture
def everything():
    p = one_case(ALL_STEPS, ALL_EXPECTED)
    page_object, meta = codegen.build_page_object(p, FULL, "insp1", 7, 3)
    header = codegen.tests_header(p, 7, 3, meta, "m")
    return p, page_object, meta, header


def test_every_step_and_check_round_trips(everything):
    p, page_object, meta, header = everything
    tests = write_tests(p, meta, header)
    result = check_code(page_object, tests, p, FULL)
    # element #5 only has a position-based locator: a warning, nothing else
    assert messages(result["problems"]) == [
        "Locator for element #5 depends on the element's position in the page; layout changes can break it."]
    assert result["ready"]


def test_the_written_forms(everything):
    p, page_object, meta, header = everything
    tests = write_tests(p, meta, header)
    for line in [
        "po.hover_login_button()", "po.double_click_login_button()", 'po.type_username_input("tom")',
        'po.upload_cv_input("sample.png")',
        "expect(po.agree_input).not_to_be_checked()",
        "expect(po.password_input).not_to_be_editable()",
        'expect(po.home_link).to_have_attribute("href", "/home")',
        'expect(po.username_input).not_to_have_js_property("validationMessage", "")',
        'expect(po.username_input).to_have_js_property("validationMessage", "Please fill out this field.")',
        'expect(po.page).to_have_url("https://example.com/Login-Portal/index.html")',
        'expect(po.body).not_to_contain_text("Error")',
        'assert "validation failed" in po.wait_for_alert(timeout_ms=12000)',
        'expect(po.body).to_contain_text("Done", timeout=30000)',
    ]:
        assert line in tests, line
    assert "self.cv_input.set_input_files(file_name)" in page_object
    assert "self.login_button.dblclick()" in page_object and "press_sequentially(text)" in page_object


@pytest.mark.parametrize("old, new, text", [
    # the approved wait is part of the expected result
    ('to_contain_text("Done", timeout=30000)', 'to_contain_text("Done")', "not asserted"),
    ('to_contain_text("Done", timeout=30000)', 'to_contain_text("Done", timeout=60000)', "not asserted"),
    ("wait_for_alert(timeout_ms=12000)", "wait_for_alert()", "not asserted"),
    # arguments that accept more than the approved value
    ('to_contain_text("Done", timeout=30000)', 'to_contain_text("Done", timeout=30000, ignore_case=True)',
     "'ignore_case=' changes what the assertion accepts"),
    ('to_have_text("Hi there")', 'to_have_text(re.compile(".*"))', "with the approved value as a plain string"),
    ('to_have_attribute("href", "/home")', 'to_have_attribute("href", re.compile("/"))', "plain string"),
    ('not_to_have_js_property("validationMessage", "")', 'not_to_have_js_property("value", "")',
     "plain string"),
    # a reversed check
    ("not_to_be_checked()", "to_be_checked()", "isn't in the approved case"),
    ('not_to_contain_text("Error")', 'to_contain_text("Error")', "isn't in the approved case"),
])
def test_changed_assertions_are_errors(everything, old, new, text):
    p, page_object, meta, header = everything
    tests = write_tests(p, meta, header)
    assert old in tests
    result = check_code(page_object, tests.replace(old, new, 1), p, FULL)
    assert not result["ready"] and any(text in m for m in messages(result["problems"], "error")), \
        result["problems"]


def test_a_wait_equal_to_the_default_is_no_wait(everything):
    p, page_object, meta, header = everything
    tests = write_tests(p, meta, header).replace("to_be_focused()", "to_be_focused(timeout=5000)")
    assert check_code(page_object, tests, p, FULL)["ready"]


def test_old_wordings_still_count():
    p = one_case([], [exp("enabled", 4), exp("disabled", 5)])
    page_object, meta = codegen.build_page_object(p, FULL, "insp1", 7, 3)
    tests = write_tests(p, meta, codegen.tests_header(p, 7, 3, meta, "m"))
    tests = tests.replace("login_button).to_be_enabled()", "login_button).not_to_be_disabled()")
    tests = tests.replace("more_button).to_be_disabled()", "more_button).not_to_be_enabled()")
    assert "not_to_be_disabled()" in tests and "not_to_be_enabled()" in tests
    assert check_code(page_object, tests, p, FULL)["ready"]


@pytest.mark.parametrize("edit", [
    ('set_input_files(file_name)', 'set_input_files("C:/Windows/win.ini")'),
    ('set_input_files(file_name)', 'set_input_files([file_name, "/etc/passwd"])'),
])
def test_an_upload_of_another_file_is_an_error(everything, edit):
    p, page_object, meta, header = everything
    result = check_code(page_object.replace(*edit), write_tests(p, meta, header), p, FULL)
    assert any("sample files" in m for m in messages(result["problems"], "error"))


def test_set_input_files_is_still_banned_in_tests(everything):
    p, page_object, meta, header = everything
    tests = write_tests(p, meta, header).replace("    po.open()\n",
                                                 '    po.open()\n    po.cv_input.set_input_files("x")\n')
    result = check_code(page_object, tests, p, FULL)
    assert any("'.set_input_files' isn't allowed" in m for m in messages(result["problems"], "error"))


def test_the_prompt_explains_only_the_forms_the_cases_use():
    p = one_case([{"action": "hover", "element_id": 4, "value": ""}], [exp("disabled", 4, timeout_s=10)])
    _, meta = codegen.build_page_object(p, FULL, "insp1", 7, 3)
    user = codegen.build_messages(p, meta)[1]["content"]
    assert "- disabled: expect(login_portal.<element>).to_be_disabled()" in user
    assert "- hover: login_portal.hover_<element>()" in user
    assert "to_have_url" not in user and "to_have_title" not in user and "fill_" not in user
    assert '"wait_up_to_s": 10' in user
    assert "expect(login_portal.login_button).to_be_disabled(timeout=10000)" in user


def test_a_page_object_imports_re_only_for_a_pattern_locator():
    p = one_case([{"action": "click", "element_id": 1, "value": ""}], [exp("visible", 1)])
    page_object, _ = codegen.build_page_object(p, FULL, "insp1", 7, 3)
    assert "import re" not in page_object
    icon = copy.deepcopy(FULL)
    icon["elements"][0]["locators"] = [loc('get_by_role("link", name=re.compile("^\\\\W*Home$"))', "role")]
    page_object, meta = codegen.build_page_object(p, icon, "insp1", 7, 3)
    assert '"""\nimport re\n\nfrom playwright.sync_api import Page\n' in page_object
    tests = write_tests(p, meta, codegen.tests_header(p, 7, 3, meta, "m"))
    assert check_code(page_object, tests, p, icon)["ready"]


def test_a_run_gets_extra_time_for_approved_waits():
    from backend import main

    p = one_case([], [exp("visible", 1, timeout_s=60), exp("hidden", 4, timeout_s=3)])
    p["cases"].append({"id": "TC2", "title": "Other", "steps": [CLICK], "assumptions": [],
                       "expected": [exp("page_text", None, "x", timeout_s=45)]})
    tests = {"TC1": "test_tc1_a", "TC2": "test_tc2_b"}
    assert main._run_timeout(p, tests, None) == main.RUN_TIMEOUT_S + 55 + 40
    assert main._run_timeout(p, tests, ["test_tc2_b"]) == main.RUN_TIMEOUT_S + 40
    p["cases"][1]["expected"] *= 10
    assert main._run_timeout(p, tests, None) == main.MAX_RUN_TIMEOUT_S


# ---------- intent changes (revisions, history) ----------

def test_a_longer_wait_is_a_looser_expected_result():
    old = one_case([], [exp("page_text", None, "Done", timeout_s=10)])
    new = copy.deepcopy(old)
    new["cases"][0]["expected"][0]["timeout_s"] = 30
    (change,) = run_review.intent_changes(old, new)
    assert change["kind"] == "expected_changed" and change["weakens"]
    assert "waiting up to 30 s" in change["message"] and "(looser)" in change["message"]
    new["cases"][0]["expected"][0]["timeout_s"] = 5
    (change,) = run_review.intent_changes(old, new)
    assert not change["weakens"]


def test_a_new_check_kind_shows_as_removed_and_added():
    old = one_case([], [exp("element_text_is", 10, "Hi there")])
    new = one_case([], [exp("element_text", 10, "Hi there")])
    kinds = {c["kind"]: c["weakens"] for c in run_review.intent_changes(old, new)}
    assert kinds == {"expected_removed": True, "expected_added": False}


# ---------- a real run of the new steps and the wait (needs Chromium) ----------

OPTIONS_PAGE = b"""<!doctype html><title>Options</title>
<button id="menu">Menu</button> <a id="secret" href="#x" style="display:none">Secret link</a>
<input type="file" id="cv"> <p id="picked"></p>
<button id="slow">Slow</button> <p id="late"></p>
<button id="twice">Twice</button> <p id="twice-out"></p>
<input id="email" type="email" required>
<script>
  menu.addEventListener('mouseenter', () => { secret.style.display = 'inline'; });
  cv.addEventListener('change', () => { picked.textContent = cv.files[0].name; });
  slow.addEventListener('click', () => setTimeout(() => { late.textContent = 'Done'; }, 7000));
  twice.addEventListener('dblclick', () => { document.getElementById('twice-out').textContent = 'twice'; });
</script>"""


def _by_id(n, tag, element_id, **attrs):
    found = element(n, tag, [loc(f'locator("[id=\\"{element_id}\\"]")', "css_id")], **attrs)
    found["attributes"]["id"] = element_id  # element()'s own first argument is called id
    return found


OPTIONS_INSPECTION = {"title": "Options", "elements": [
    _by_id(1, "button", "menu"), _by_id(2, "a", "secret"), _by_id(3, "input", "cv", type="file"),
    _by_id(4, "p", "picked"), _by_id(5, "button", "slow"), _by_id(6, "p", "late"),
    _by_id(7, "button", "twice"), _by_id(8, "p", "twice-out"), _by_id(9, "input", "email", type="email"),
]}


@pytest.mark.skipif(not __import__("chromium_check").chromium_launches(),
                    reason="Playwright's Chromium isn't installed (uv run playwright install chromium)")
def test_new_steps_and_the_wait_on_a_real_page():
    import http.server
    import threading

    from runner import executor

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(OPTIONS_PAGE)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    inspection = {**OPTIONS_INSPECTION, "url": url}
    step = lambda action, n, value="": {"action": action, "element_id": n, "value": value}
    p = one_case()
    p["cases"] = [
        {"id": "TC1", "title": "Everything works", "assumptions": [],
         "steps": [step("hover", 1), step("upload", 3, "sample.txt"), step("double_click", 7),
                   step("focus", 9), step("blur", 9), step("click", 5)],
         "expected": [exp("visible", 2), exp("element_text", 4, "sample.txt"),
                      exp("element_text_is", 8, "twice"), exp("invalid", 9),
                      exp("attribute", 9, "email", attribute="type"),
                      exp("page_text", None, "Done", timeout_s=12)]},
        {"id": "TC2", "title": "Without the wait", "assumptions": [],
         "steps": [step("click", 5)], "expected": [exp("page_text", None, "Done")]},
    ]
    assert pd.validate_plan(p, inspection) == []
    page_object, meta = codegen.build_page_object(p, inspection, "insp", 1, 1)
    header = codegen.tests_header(p, 1, 1, meta, "m")
    functions = []
    for case in codegen.cases_for_prompt(p, meta["names"], "po"):
        body = [f"    po = {meta['class']}(page)", "    po.open()"]
        body += [f"    {s['write']}" for s in case["steps"]] + [f"    {e['write']}" for e in case["expected"]]
        functions.append(f"def {case['function_name_starts_with']}run(page):\n" + "\n".join(body))
    tests = header + "\n\n" + "\n\n\n".join(functions) + "\n"
    assert check_code(page_object, tests, p, inspection)["ready"]
    try:
        result = executor.run_tests(page_object, meta["module"], tests, url)
    finally:
        server.shutdown()
    outcomes = {r["test_name"]: r for r in result["results"]}
    assert result["error"] is None, result
    assert outcomes["test_tc1_run"]["outcome"] == "passed", outcomes["test_tc1_run"]
    # the same result without the approved wait fails after the default 5 s
    assert outcomes["test_tc2_run"]["outcome"] == "failed"
    assert "5000" in outcomes["test_tc2_run"]["details"] or "5s" in outcomes["test_tc2_run"]["details"]
