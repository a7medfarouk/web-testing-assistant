"""Tests for backend/code_check.py: safety, locators against the inspection, POM rule, intent."""
import pytest

from backend import codegen
from backend.code_check import check_code
from code_fixtures import INSPECTION, TC1, TC2, plan

PLAN = plan()
PAGE_OBJECT, META = codegen.build_page_object(PLAN, INSPECTION, "insp1", 7, 3)
HEADER = codegen.tests_header(PLAN, 7, 3, META, "m")


def make_tests(*functions):
    return HEADER + "\n\n" + "\n\n\n".join(functions or (TC1, TC2)) + "\n"


def run(tests=None, page_object=PAGE_OBJECT, p=PLAN):
    return check_code(page_object, tests if tests is not None else make_tests(), p, INSPECTION)


def messages(result, level=None):
    return [p["message"] for p in result["problems"] if level is None or p["level"] == level]


def errors(result):
    return messages(result, "error")


def only_error(result, text):
    found = errors(result)
    assert len(found) == 1 and text in found[0], found


# ---------- good code ----------

def test_generated_page_object_and_good_tests_are_ready():
    result = run()
    assert result["problems"] == [] and result["ready"] is True
    assert result["tests_by_case"] == {"TC1": "test_tc1_wrong_password", "TC2": "test_tc2_home_link"}
    assert [l["property"] for l in result["locators"]] == ["home_link", "username_input",
                                                           "password_input", "login_button"]
    assert all(l["unique"] and l["stable"] and l["best"] for l in result["locators"])


def test_quotes_and_spacing_in_locators_dont_matter():
    edited = PAGE_OBJECT.replace('get_by_placeholder("Username", exact=True)',
                                 "get_by_placeholder('Username', exact = True)")
    assert run(page_object=edited)["ready"]


def test_another_observed_locator_of_the_same_element_is_fine():
    edited = PAGE_OBJECT.replace('get_by_placeholder("Username", exact=True)', "locator('[id=\"text\"]')")
    result = run(page_object=edited)
    assert result["ready"] and result["locators"][1]["best"] is False


# ---------- syntax and safety ----------

def test_syntax_errors_have_a_line():
    result = run(make_tests(TC1, "def test_tc2(page:\n    pass"))
    syntax = [p for p in result["problems"] if "Syntax error" in p["message"]]
    assert syntax and syntax[0]["file"] == "tests" and syntax[0]["line"] > 10


@pytest.mark.parametrize("line, text", [
    ("import os", "Import of 'os'"),
    ("import subprocess as s", "Import of 'subprocess'"),
    ("from pathlib import Path", "Import from 'pathlib'"),
    ("from playwright.sync_api import sync_playwright", "Import from 'playwright.sync_api'"),
    ("x = eval('1')", "'eval'"),
    ("x = open('f')", "'open'"),
    ("x = ().__class__", "'.__class__'"),
])
def test_unsafe_code_in_tests_is_an_error(line, text):
    only_error(run(make_tests(TC1, TC2).replace("import re\n", f"import re\n{line}\n")), text)


def test_page_evaluate_is_an_error_in_both_files():
    tc1 = TC1.replace("    login_portal.open()", "    login_portal.open()\n    login_portal.page.evaluate('1')")
    assert any("'.evaluate'" in m for m in errors(run(make_tests(tc1, TC2))))
    po = PAGE_OBJECT.replace("        self.page.goto(self.URL)",
                             "        self.page.goto(self.URL)\n        self.page.evaluate('x')")
    only_error(run(page_object=po), "'.evaluate'")


# ---------- page object locators ----------

def test_an_unobserved_locator_is_an_error():
    po = PAGE_OBJECT.replace('get_by_placeholder("Password", exact=True)', 'locator("#password")')
    result = run(page_object=po)
    assert any("was not observed in the inspection" in m for m in errors(result))
    assert any("Element #3, used by TC1, has no locator property" in m for m in errors(result))
    assert not result["ready"]


def test_a_locator_that_matched_several_elements_is_an_error():
    po = PAGE_OBJECT.replace('get_by_role("link", name="Home", exact=True)', 'locator("button.more")')
    assert any("matched 3 elements" in m for m in errors(run(page_object=po)))


def test_a_position_based_locator_is_a_warning():
    po = PAGE_OBJECT.replace('        self.body = page.locator("body")',
                             '        self.more_button = page.locator("div > button:nth-of-type(2)")\n'
                             '        self.body = page.locator("body")')
    result = run(page_object=po)
    assert result["ready"] and any("position" in m for m in messages(result, "warning"))


@pytest.mark.parametrize("narrowed", [
    'page.locator("form").get_by_placeholder("Password", exact=True)',
    'page.get_by_placeholder("Password", exact=True).nth(0)',
    'page.get_by_placeholder("Password", exact=True).first',
])
def test_narrowed_locators_are_errors(narrowed):
    po = PAGE_OBJECT.replace('page.get_by_placeholder("Password", exact=True)', narrowed)
    assert errors(run(page_object=po))


def test_the_url_must_be_the_inspected_page():
    po = PAGE_OBJECT.replace("https://example.com/Login-Portal/index.html", "https://evil.example")
    only_error(run(page_object=po), "URL must be the inspected page")


def test_page_object_needs_one_class_and_its_helpers():
    only_error(run(page_object=PAGE_OBJECT + "\n\nclass Other:\n    pass\n"), "exactly one class")
    po = PAGE_OBJECT.replace("def wait_for_alert(", "def wait_alert(")
    assert any("needs its wait_for_alert() method" in m for m in errors(run(page_object=po)))


# ---------- tests use only the page object ----------

@pytest.mark.parametrize("line, text", [
    ('    page.goto("https://example.com")', "not page.goto"),
    ('    page.locator("#x").click()', "not page.locator"),
    ('    login_portal.page.get_by_text("x").click()', "builds a locator"),
    ('    login_portal.page.reload()', "only inside expect"),
    ('    login_portal.logout()', "has no member 'logout'"),
    ('    login_portal._on_dialog(None)', "internal to the page object"),
    ('    pytest.skip("later")', "pytest.skip isn't allowed"),
])
def test_tests_may_only_use_the_page_object(line, text):
    tc2 = TC2.replace("    login_portal.open()", f"    login_portal.open()\n{line}")
    assert any(text in m for m in errors(run(make_tests(TC1, tc2)))), errors(run(make_tests(TC1, tc2)))


def test_try_except_is_an_error():
    tc2 = TC2.replace("    expect(login_portal.home_link).to_be_visible()",
                      "    try:\n        expect(login_portal.home_link).to_be_visible()\n"
                      "    except AssertionError:\n        pass")
    assert any("try/except" in m for m in errors(run(make_tests(TC1, tc2))))


def test_the_page_object_must_be_imported():
    tests = make_tests().replace("from login_portal_page import LoginPortalPage", "")
    assert any("must import LoginPortalPage" in m for m in errors(run(tests)))


# ---------- intent ----------

def test_a_missing_test_is_an_error():
    only_error(run(make_tests(TC1)), "No test for TC2")


def test_two_tests_for_one_case_is_an_error():
    only_error(run(make_tests(TC1, TC2, TC2.replace("test_tc2_home_link", "test_tc2_again"))),
               "TC2 has 2 tests")


def test_a_test_outside_the_plan_is_a_warning():
    result = run(make_tests(TC1, TC2, "def test_bonus(page):\n    pass"))
    assert result["ready"] and "test_bonus doesn't belong" in messages(result, "warning")[0]


@pytest.mark.parametrize("old, new, text", [
    ('fill_password_input("wrong")', 'fill_password_input("Wrong")',
     "Step 2 should be fill element #3 with 'wrong'"),
    ('    login_portal.click_login_button()\n', "", "Step 3 (click element #4) is missing"),
    ('    login_portal.click_login_button()\n',
     '    login_portal.click_login_button()\n    login_portal.click_login_button()\n',
     "Extra step 4 (click element #4)"),
    ('    login_portal.open()\n', "", "must call open() before its first step"),
    ('fill_username_input("testuser")', "fill_username_input(name)", "plain string"),
])
def test_steps_must_match_the_approved_case(old, new, text):
    assert any(text in m for m in errors(run(make_tests(TC1.replace(old, new), TC2)))), \
        errors(run(make_tests(TC1.replace(old, new), TC2)))


def test_reordered_steps_are_errors():
    tc1 = TC1.replace('    login_portal.fill_username_input("testuser")\n    login_portal.fill_password_input("wrong")',
                      '    login_portal.fill_password_input("wrong")\n    login_portal.fill_username_input("testuser")')
    assert len([m for m in errors(run(make_tests(tc1, TC2))) if "Step " in m]) == 2


def test_a_weakened_assertion_is_an_error():
    result = run(make_tests(TC1.replace('"validation failed"', '"failed"'), TC2))
    found = errors(result)
    assert len(found) == 2 and "Expected result 1 (alert_text = 'validation failed') is not asserted" in found[0]
    assert "Assertion alert_text = 'failed' isn't in the approved case" in found[1]


def test_a_removed_assertion_is_an_error():
    tc2 = TC2.replace("    expect(login_portal.home_link).to_be_visible()\n", "")
    only_error(run(make_tests(TC1, tc2)), "Expected result 1 (visible on element #1)")


def test_a_reversed_assertion_is_an_error():
    tc2 = TC2.replace("to_be_visible()", "to_be_hidden()")
    found = errors(run(make_tests(TC1, tc2)))
    assert len(found) == 2 and "is not asserted" in found[0] and "isn't in the approved case" in found[1]


def test_an_extra_assertion_is_an_error():
    # Seen live: the 7B added a URL check for https://example.com/login that no case asked for.
    tc1 = TC1.replace("    assert ", "    expect(login_portal.page).to_have_url(re.compile(re.escape(\"https://example.com\")))\n    assert ", 1)
    only_error(run(make_tests(tc1, TC2)), "Assertion url_contains = 'https://example.com' isn't in the approved case")


def test_an_assertion_before_the_steps_is_a_warning():
    tc1 = TC1.replace('    login_portal.open()\n',
                      '    login_portal.open()\n    expect(login_portal.username_input).to_have_value("testuser")\n', 1)
    tc1 = tc1.rsplit("\n", 1)[0]  # drop the original one at the end
    result = run(make_tests(tc1, TC2))
    assert result["ready"] and "checked before the last step" in messages(result, "warning")[0]


@pytest.mark.parametrize("old, new", [
    ('assert "validation failed" in login_portal.wait_for_alert()',
     'assert login_portal.wait_for_alert() == "validation failed"'),
    ("to_be_visible()", "not_to_be_hidden()"),
    ('to_have_url(re.compile(re.escape("Login-Portal")))', 'to_have_url("Login-Portal")'),
])
def test_equivalent_or_stronger_assertions_are_accepted(old, new):
    result = run(make_tests(TC1.replace(old, new), TC2.replace(old, new)))
    assert result["ready"], result["problems"]


def test_page_text_and_element_text():
    p = plan(expected=[{"check": "page_text", "element_id": None, "value": "Welcome", "basis": "observed",
                        "confirmed": True}])
    tc1 = TC1.split("    assert")[0] + '    expect(login_portal.body).to_contain_text("Welcome")'
    po, _ = codegen.build_page_object(p, INSPECTION, "insp1", 7, 3)
    assert run(make_tests(tc1, TC2), page_object=po, p=p)["ready"]
    wrong = tc1.replace("login_portal.body", "login_portal.username_input")
    assert any("page_text = 'Welcome'" in m for m in errors(run(make_tests(wrong, TC2), page_object=po, p=p)))


def test_unchecked_page_object_stops_test_checks():
    result = run(page_object="def broken(:\n")
    assert any("can't be checked until the page object is fixed" in m for m in errors(result))


@pytest.mark.parametrize("extra, text", [
    ("@pytest.fixture(autouse=True)\ndef _limit_to_target():\n    yield", "Decorators aren't allowed"),
    ("def pytest_generate_tests(metafunc):\n    pass", "'pytest_generate_tests' isn't allowed"),
    ("class TestMore:\n    pass", "'TestMore' isn't allowed"),
])
def test_fixtures_hooks_and_classes_are_errors(extra, text):
    assert any(text in m for m in errors(run(make_tests(TC1, TC2, extra))))


def test_intent_errors_carry_the_exact_line_to_write():
    result = run(make_tests(TC1.replace('"validation failed"', '"failed"')
                           .replace('    login_portal.click_login_button()\n', ''), TC2))
    hints = {p["message"].split(" (")[0]: p.get("hint") for p in result["problems"] if p["level"] == "error"}
    assert hints["Step 3"] == "login_portal.click_login_button()"
    assert hints["Expected result 1"] == 'assert "validation failed" in login_portal.wait_for_alert()'


def test_fix_message_includes_the_hints():
    message = codegen.fix_message([{"file": "tests", "line": 13, "message": "Expected result 2 is not asserted.",
                                    "hint": 'expect(po.x).to_have_value("")'}])
    assert 'Write exactly: expect(po.x).to_have_value("")' in message
