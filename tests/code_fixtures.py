"""Shared data for the Step 3 tests: a Login Portal inspection, an approved plan and good tests."""


def element(id, tag, locators, text="", label="", **attrs):
    return {"id": id, "tag": tag, "text": text, "label": label, "attributes": attrs,
            "visible": True, "enabled": True, "box": {"x": 0, "y": 0, "w": 10, "h": 10},
            "locators": locators}


def loc(code, strategy, unique=True, stable=True):
    return {"code": code, "strategy": strategy, "unique": unique, "stable": stable,
            "match_count": 1 if unique else 3}


INSPECTION = {
    "url": "https://example.com/Login-Portal/index.html",
    "title": "WebDriver | Login Portal",
    "elements": [
        element(1, "a", [loc('get_by_role("link", name="Home", exact=True)', "role")], text="Home"),
        element(2, "input", [loc('get_by_placeholder("Username", exact=True)', "placeholder"),
                             loc('locator("[id=\\"text\\"]")', "css_id")], placeholder="Username"),
        element(3, "input", [loc('get_by_placeholder("Password", exact=True)', "placeholder")],
                placeholder="Password"),
        element(4, "button", [loc('get_by_role("button", name="Login", exact=True)', "role")],
                text="Login"),
        element(5, "button", [loc('locator("button.more")', "css_class", unique=False),
                              loc('locator("div > button:nth-of-type(2)")', "css_path", stable=False)],
                text="More"),
        element(6, "p", [loc('locator("p.msg")', "css_class", unique=False)], text="Hi"),
    ],
}


def plan(**changes):
    case = {
        "id": "TC1", "title": "Wrong password is rejected",
        "steps": [
            {"action": "fill", "element_id": 2, "value": "testuser"},
            {"action": "fill", "element_id": 3, "value": "wrong"},
            {"action": "click", "element_id": 4, "value": ""},
        ],
        "expected": [
            {"check": "alert_text", "element_id": None, "value": "validation failed",
             "basis": "requirement", "confirmed": True},
            {"check": "element_value", "element_id": 2, "value": "testuser",
             "basis": "observed", "confirmed": True},
        ],
        "assumptions": [],
    }
    case.update(changes)
    second = {
        "id": "TC2", "title": "Home link is shown",
        "steps": [],
        "expected": [{"check": "visible", "element_id": 1, "value": "", "basis": "observed",
                      "confirmed": True},
                     {"check": "url_contains", "element_id": None, "value": "Login-Portal",
                      "basis": "observed", "confirmed": True}],
        "assumptions": [],
    }
    return {"goal": "Login rejects wrong passwords", "requirements": "", "clarifications": [],
            "cases": [case, second]}


TC1 = '''def test_tc1_wrong_password(page):
    """TC1 · Wrong password is rejected"""
    login_portal = LoginPortalPage(page)
    login_portal.open()
    login_portal.fill_username_input("testuser")
    login_portal.fill_password_input("wrong")
    login_portal.click_login_button()
    assert "validation failed" in login_portal.wait_for_alert()
    expect(login_portal.username_input).to_have_value("testuser")'''

TC2 = '''def test_tc2_home_link(page):
    """TC2 · Home link is shown"""
    login_portal = LoginPortalPage(page)
    login_portal.open()
    expect(login_portal.home_link).to_be_visible()
    expect(login_portal.page).to_have_url(re.compile(re.escape("Login-Portal")))'''


def reply(*functions, ids=("TC1", "TC2")):
    """What the model answers: one entry per test function."""
    return {"tests": [{"case_id": i, "code": f} for i, f in zip(ids, functions)]}
