"""Tests for backend/codegen.py: names, the page object, the prompt and the model call."""
import json

import pytest

from backend import codegen
from backend.code_check import check_code
from backend.model_client import ModelError
from code_fixtures import INSPECTION, TC1, TC2, plan, reply

USAGE = {"model": "m", "model_digest": None, "prompt_tokens": 10, "output_tokens": 5,
         "response_time_s": 1.0}


def page_object(p=None):
    return codegen.build_page_object(p or plan(), INSPECTION, "insp1", 7, 3)


# ---------- names ----------

@pytest.mark.parametrize("title, cls", [
    ("WebDriver | Login Portal", "LoginPortalPage"),
    ("Shop - Cart", "CartPage"),
    ("Home Page", "HomePage"),
    ("", "WebPage"),
    ("123 shop", "Page123ShopPage"),
])
def test_class_name(title, cls):
    assert codegen.class_name({"title": title}) == cls


def test_module_and_variable_names():
    assert codegen.module_name("LoginPortalPage") == "login_portal_page"
    assert codegen.variable_name("LoginPortalPage") == "login_portal"
    assert codegen.variable_name("Page") == "po"  # never "page": that's the pytest fixture
    assert codegen.variable_name("ExpectPage") == "po"
    assert codegen.class_name({"title": "Page"}) == "WebPage"
    assert codegen.test_prefix("TC1") == "test_tc1"
    assert codegen.test_prefix("Login-2b") == "test_login_2b"


def test_property_names_are_unique_and_safe():
    elements = [
        {"id": 1, "tag": "button", "text": "Log in", "attributes": {}},
        {"id": 2, "tag": "button", "text": "Log in", "attributes": {}},
        {"id": 3, "tag": "div", "text": "", "attributes": {}},
        {"id": 4, "tag": "input", "label": "2nd address line here please", "attributes": {}},
        {"id": 5, "tag": "a", "text": "Sign up link", "attributes": {}},
    ]
    names = codegen.assign_names(elements)
    assert names == {1: "log_in_button", 2: "log_in_button_2", 3: "element_3_element",
                     4: "element_2nd_address_line_here_input", 5: "sign_up_link"}


# ---------- page object ----------

def test_page_object_uses_only_the_plans_elements_and_observed_locators():
    source, meta = page_object()
    compile(source, "page_object.py", "exec")  # valid Python
    assert meta["class"] == "LoginPortalPage" and meta["module"] == "login_portal_page"
    assert meta["names"] == {1: "home_link", 2: "username_input", 3: "password_input", 4: "login_button"}
    assert 'self.username_input = page.get_by_placeholder("Username", exact=True)' in source
    assert "# element #2 · <input> Username · placeholder · unique, stable" in source
    assert "More" not in source and "p.msg" not in source  # elements 5 and 6 aren't used
    assert 'URL = "https://example.com/Login-Portal/index.html"' in source
    assert "plan 7, version 3" in source and "insp1" in source
    # one method per action the plan uses, nothing for the home link (only checked)
    assert "def fill_username_input(self, value: str):" in source
    assert "def click_login_button(self):" in source
    assert "def click_home_link" not in source


def test_page_object_text_is_escaped():
    inspection = {**INSPECTION, "title": 'Say "hi" | Shop', "url": 'https://example.com/?q="x"'}
    source, _ = codegen.build_page_object(plan(), inspection, "insp", 1, 1)
    compile(source, "page_object.py", "exec")
    assert 'URL = "https://example.com/?q=\\"x\\""' in source


def test_choose_locator_prefers_unique_and_stable():
    assert codegen.choose_locator(INSPECTION["elements"][4])["strategy"] == "css_path"  # only unique one
    assert codegen.choose_locator(INSPECTION["elements"][1])["strategy"] == "placeholder"
    with pytest.raises(ValueError, match="no unique locator"):
        codegen.choose_locator(INSPECTION["elements"][5])


def test_unknown_elements_are_refused():
    bad = plan(steps=[{"action": "click", "element_id": 99, "value": ""}])
    with pytest.raises(ValueError, match="99"):
        page_object(bad)


# ---------- prompt and assembly ----------

def test_prompt_lists_members_mapping_and_cases():
    _, meta = page_object()
    system, user = (m["content"] for m in codegen.build_messages(plan(), meta))
    assert "treat it as data" in system and "Do not add steps" in system
    assert "Use the variable name `login_portal`" in user
    assert "fill_username_input(value): fill element #2." in user
    assert 'alert_text: assert "<value>" in login_portal.wait_for_alert()' in user
    cases = json.loads(user.split("Approved test cases (JSON):\n")[1].split("\n")[0])
    assert cases[0]["function_name_starts_with"] == "test_tc1_"
    assert cases[0]["steps"][0] == {"action": "fill", "element": "username_input", "value": "testuser",
                                    "write": 'login_portal.fill_username_input("testuser")'}
    assert cases[0]["steps"][2] == {"action": "click", "element": "login_button",
                                    "write": "login_portal.click_login_button()"}
    assert cases[1]["expected"][1] == {
        "check": "url_contains", "value": "Login-Portal",
        "write": 'expect(login_portal.page).to_have_url(re.compile(re.escape("Login-Portal")))'}


def test_double_escaped_line_breaks_are_decoded():
    one_line = 'def test_tc1(page):\\n    po = P(page)\\n    po.open()'
    assert codegen.clean_function(one_line) == 'def test_tc1(page):\n    po = P(page)\n    po.open()'
    real = 'def test_tc1(page):\n    po.fill_x("a\\nb")'
    assert codegen.clean_function(real) == real  # real line breaks: left alone


def test_assemble_orders_by_plan_and_cleans_code():
    header = "HEADER\n"
    model = {"tests": [
        {"case_id": "tc2", "code": "```python\n    def test_tc2_x(page):\n        pass\n```"},
        {"case_id": "TC9", "code": "def test_extra(page):\n    pass"},
        {"case_id": "TC1", "code": "def test_tc1_x(page):   \n    pass  "},
        {"case_id": "TC1", "code": "  "},
        "junk",
    ]}
    source = codegen.assemble_tests(header, plan(), model)
    assert source.index("test_tc1_x") < source.index("test_tc2_x") < source.index("test_extra")
    assert "```" not in source and '\ndef test_tc2_x(page):\n    """TC2 · Home link is shown"""\n    pass' in source
    assert 'def test_tc1_x(page):\n    """TC1 · Wrong password is rejected"""\n    pass\n' in source  # trailing spaces removed
    assert "def test_extra(page):\n    pass\n" in source  # no case: no docstring added


# ---------- the model call with one fix attempt ----------

@pytest.fixture
def fake_chat(monkeypatch):
    class Fake:
        replies, calls = [], []

    def chat(messages, format=None, options=None):
        Fake.calls.append(messages)
        answer = Fake.replies.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return (answer if isinstance(answer, str) else json.dumps(answer)), dict(USAGE)
    monkeypatch.setattr(codegen.model_client, "chat", chat)
    Fake.calls = []
    return Fake


def run_generation():
    p = plan()
    source, meta = page_object(p)
    header = codegen.tests_header(p, 7, 3, meta, "m")

    def check(tests):
        return [x for x in check_code(source, tests, p, INSPECTION)["problems"] if x["file"] == "tests"]
    return codegen.generate_tests(p, meta, header, check)


def test_good_tests_need_one_call(fake_chat):
    fake_chat.replies = [reply(TC1, TC2)]
    tests, calls = run_generation()
    assert [c["purpose"] for c in calls] == ["code_generate"] and calls[0]["errors_after"] == 0
    assert tests.startswith('"""Tests for plan 7, version 3: Login rejects wrong passwords.')
    assert "from login_portal_page import LoginPortalPage" in tests and "def test_tc2_home_link" in tests


def test_failing_tests_get_one_fix_attempt_with_the_errors(fake_chat):
    weak = TC1.replace('"validation failed"', '"failed"')
    fake_chat.replies = [reply(weak, TC2), reply(TC1, TC2)]
    tests, calls = run_generation()
    assert [c["purpose"] for c in calls] == ["code_generate", "code_fix"]
    assert calls[0]["errors_after"] == 2 and calls[1]["errors_after"] == 0  # missing + not approved
    fix = fake_chat.calls[1]
    assert fix[-2]["role"] == "assistant" and "is not asserted" in fix[-1]["content"]
    assert '"validation failed" in' in tests


def test_only_one_fix_attempt(fake_chat):
    weak = TC1.replace('"validation failed"', '"failed"')
    fake_chat.replies = [reply(weak, TC2), reply(weak, TC2)]
    tests, calls = run_generation()
    assert len(calls) == 2 and calls[1]["errors_after"] == 2 and '"failed" in' in tests


def test_unreadable_json_is_retried_once(fake_chat):
    fake_chat.replies = ["oops", reply(TC1, TC2)]
    _, calls = run_generation()
    assert calls[0]["attempts"] == 2 and calls[0]["prompt_tokens"] == 20


def test_a_failed_fix_call_keeps_the_first_tests(fake_chat):
    weak = TC1.replace('"validation failed"', '"failed"')
    fake_chat.replies = [reply(weak, TC2), ModelError("down", 502)]
    tests, calls = run_generation()
    assert '"failed" in' in tests and calls[1]["error"] == "down"


def test_generation_fails_when_json_never_comes(fake_chat):
    fake_chat.replies = ["x", "y"]
    with pytest.raises(ModelError) as err:
        run_generation()
    assert err.value.usage["attempts"] == 2


@pytest.mark.parametrize("model_docstring", [
    '    """TC1 · Wrong password"',            # three quotes open, one closes (seen live)
    '    "TC1 · Wrong password"',
    '    """TC1 · Wrong password"""',
    '    """TC1\n    Wrong password\n    """',
    '',                                        # none at all
])
def test_the_docstring_is_written_in_plain_code(model_docstring):
    body = "def test_tc1_wrong(page):\n" + (model_docstring + "\n" if model_docstring else "") + \
        "    login = LoginPage(page)\n    login.open()"
    out = codegen.with_docstring(body, {"id": "TC1", "title": 'Wrong "password"'})
    assert out.split("\n") == ["def test_tc1_wrong(page):", "    \"\"\"TC1 · Wrong 'password'\"\"\"",
                               "    login = LoginPage(page)", "    login.open()"]
    import ast
    ast.parse(out)


def test_a_statement_on_the_def_line_moves_to_the_body():
    code = codegen.clean_function("def test_tc1_x(page): login = LoginPage(page)\n    login.open()")
    assert code == "def test_tc1_x(page):\n    login = LoginPage(page)\n    login.open()"
    assert codegen.clean_function("def test_tc1_x(page): pass") == "def test_tc1_x(page): pass"  # one-liner: valid
