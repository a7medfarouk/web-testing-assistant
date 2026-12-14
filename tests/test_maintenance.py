"""Step 5: rescan comparison, locator repairs and gate G3.

The fixtures practice_v1.json / practice_v2.json are real inspections of the practice
site (practice/server.py), version 1 and 2. A test at the end scans the site again with
a real headless browser and checks the same result (skipped without Chromium).
"""
import copy
import json
import socket
import threading
import time
from pathlib import Path

import pytest
from chromium_check import chromium_launches
from fastapi.testclient import TestClient

from backend import codegen, db, main, maintenance, plan_design

FIXTURES = Path(__file__).parent / "fixtures"


def scan(version):
    return json.loads((FIXTURES / f"practice_v{version}.json").read_text(encoding="utf-8"))


def plan():
    """TC1 uses the username, password and the Sign in button; TC2 the Remember me box."""
    return plan_design.normalize_plan({"goal": "Login", "cases": [
        {"id": "TC1", "title": "Wrong password is rejected", "steps": [
            {"action": "fill", "element_id": 1, "value": "demo"},
            {"action": "fill", "element_id": 2, "value": "wrong"},
            {"action": "click", "element_id": 4, "value": ""}],
         "expected": [{"check": "page_text", "element_id": None, "value": "Wrong username or password.",
                       "basis": "requirement", "confirmed": True},
                      {"check": "element_text", "element_id": 4, "value": "Sign in",
                       "basis": "observed", "confirmed": True}],
         "assumptions": []},
        {"id": "TC2", "title": "Remember me can be ticked", "steps": [
            {"action": "check", "element_id": 3, "value": ""}],
         "expected": [{"check": "visible", "element_id": 3, "value": "", "basis": "observed", "confirmed": True}],
         "assumptions": []},
    ]})


TESTS = '''

def test_tc1_wrong_password(page):
    sign_in_page = SignInPage(page)
    sign_in_page.open()
    sign_in_page.fill_username_input("demo")
    sign_in_page.fill_password_input("wrong")
    sign_in_page.click_sign_in_button()
    expect(sign_in_page.body).to_contain_text("Wrong username or password.")
    expect(sign_in_page.sign_in_button).to_have_text("Sign in")


def test_tc2_remember_me(page):
    sign_in_page = SignInPage(page)
    sign_in_page.open()
    sign_in_page.check_remember_me_input()
    expect(sign_in_page.remember_me_input).to_be_visible()
'''


def compare_practice():
    used = maintenance.used_elements(plan())
    return maintenance.compare(scan(1), scan(2), used)


# ---------- comparison ----------

def test_the_practice_site_change_is_sorted_as_designed():
    result = compare_practice()
    status = {i["element"]["name"]: i["status"] for i in result["items"]}
    assert status == {"Username": "changed", "Password": "unchanged", "Remember me": "missing",
                      "Sign in": "ambiguous", "Forgot password?": "unchanged"}
    assert result["counts"] == {"unchanged": 2, "changed": 1, "ambiguous": 1, "missing": 1, "new": 3}
    assert [n["name"] for n in result["new"]] == ["Sign in", "Continue", "Create an account"]
    assert [n["candidate_for"] for n in result["new"]] == [[4], [4], []]


def test_a_locator_change_comes_with_evidence():
    item = compare_practice()["items"][0]
    best = item["candidates"][0]
    assert item["match_id"] == 2 and item["located_id"] is None
    assert best["locator"] == 'get_by_role("textbox", name="User name", exact=True)'
    assert 'same name "username"' in best["evidence"] and "same position" in best["evidence"]
    assert 'id changed: "username" → "login-user"' in best["evidence"]
    assert best["score"] >= maintenance.CONFIDENT


def test_the_old_locator_finding_another_element_is_ambiguous():
    item = compare_practice()["items"][3]  # Sign in button
    assert item["status"] == "ambiguous" and item["match_id"] is None
    names = [(c["element"]["name"], c["located"]) for c in item["candidates"]]
    assert names == [("Continue", False), ("Sign in", True)]
    assert item["candidates"][1]["evidence"][0] == "the old locator finds this element now"


def test_an_identical_rescan_is_all_unchanged():
    result = maintenance.compare(scan(1), scan(1))
    assert {i["status"] for i in result["items"]} == {"unchanged"}
    assert result["new"] == [] and all(i["match_id"] == i["element_id"] for i in result["items"])


def test_different_kinds_never_match():
    v1 = scan(1)["elements"]
    assert maintenance.score(v1[0], v1[2]) is None      # text field vs checkbox
    assert maintenance.score(v1[3], v1[4]) is None      # button vs link
    assert maintenance.score(v1[0], v1[1]) is not None  # text vs password: both text fields


def test_two_equally_good_candidates_are_ambiguous():
    old = scan(1)
    new = copy.deepcopy(old)
    twin = copy.deepcopy(new["elements"][4])  # a second "Forgot password?" link right next to it
    twin["id"], twin["box"] = 6, {**twin["box"], "x": twin["box"]["x"] + 5}
    for e in (new["elements"][4], twin):
        e["locators"] = [{**l, "unique": False} for l in e["locators"]]
    new["elements"].append(twin)
    item = maintenance.compare(old, new)["items"][4]
    assert item["status"] == "ambiguous" and {c["element_id"] for c in item["candidates"]} == {5, 6}


def test_two_old_elements_cannot_claim_the_same_new_one():
    old = scan(1)
    old["elements"].append({**copy.deepcopy(old["elements"][4]), "id": 6})  # duplicate link, as if two existed
    items = maintenance.compare(old, scan(1))["items"]
    assert [i["status"] for i in items if i["element"]["name"] == "Forgot password?"] == ["ambiguous", "ambiguous"]


# ---------- applying ----------

def test_resolve_takes_answers_only_from_the_candidates():
    result = compare_practice()
    assert maintenance.resolve(result, {4: 4}) == {1: 2, 2: 3, 4: 4, 5: 5}
    assert 4 not in maintenance.resolve(result, {4: None})  # "none of these"
    with pytest.raises(ValueError):
        maintenance.resolve(result, {4: 6})  # Create an account isn't a candidate


def test_renumbering_keeps_the_plan_numbers():
    ids = maintenance.id_map(scan(1), scan(2), {1: 2, 2: 3, 4: 4, 5: 5})
    assert ids == {2: 1, 3: 2, 4: 4, 5: 5, 1: 6, 6: 7}  # unmatched: after the old highest (5)
    kept = [scan(1)["elements"][2]]
    out = maintenance.renumber(scan(2), ids, kept)
    by_id = {e["id"]: e for e in out["elements"]}
    assert by_id[1]["label"] == "User name" and by_id[1]["rescan_id"] == 2
    assert by_id[3]["missing"] is True and by_id[3]["box"] is None


def test_a_repair_changes_only_the_locator_lines():
    cases = plan()
    source, meta = codegen.build_page_object(cases, scan(1), "v1", 1, 1)
    ids = maintenance.id_map(scan(1), scan(2), {1: 2, 2: 3, 4: 4, 5: 5})
    new = {e["id"]: e for e in maintenance.renumber(scan(2), ids)["elements"]}
    repaired, changes = maintenance.repair_page_object(source, meta["names"], {1: new[1], 4: new[4]})
    diff = [(a, b) for a, b in zip(source.split("\n"), repaired.split("\n")) if a != b]
    assert len(source.split("\n")) == len(repaired.split("\n")) and len(diff) == 4  # 2 locators + 2 comments
    assert '        self.username_input = page.get_by_role("textbox", name="User name", exact=True)' in repaired
    assert '        self.sign_in_button = page.get_by_role("button", name="Continue", exact=True)' in repaired
    assert "# element #1 · <input> User name · role · unique, stable" in repaired
    assert [c["prop"] for c in changes] == ["username_input", "sign_in_button"]


def test_a_repaired_pattern_locator_brings_its_import():
    cases = plan()
    source, meta = codegen.build_page_object(cases, scan(1), "v1", 1, 1)
    assert "import re" not in source
    ids = maintenance.id_map(scan(1), scan(2), {1: 2, 2: 3, 4: 4, 5: 5})
    new = {e["id"]: e for e in maintenance.renumber(scan(2), ids)["elements"]}
    new[4]["locators"] = [{"strategy": "role", "code": 'get_by_role("button", name=re.compile("^\\\\W*Continue$"))',
                           "match_count": 1, "unique": True, "stable": True}]
    repaired, _ = maintenance.repair_page_object(source, meta["names"], {4: new[4]})
    assert "\nimport re\n\nfrom playwright.sync_api import Page" in repaired
    compile(repaired, "page_object.py", "exec")


def test_text_checks_on_a_changed_element_are_flagged_not_changed():
    warnings = maintenance.text_warnings(plan(), {4: 4}, scan(1), scan(2))
    assert len(warnings) == 1 and warnings[0]["case"] == "TC1"
    assert 'now shows "Continue"' in warnings[0]["message"]
    assert maintenance.text_warnings(plan(), {4: 1}, scan(1), scan(2)) == []  # the header button says Sign in


# ---------- API and gate G3 ----------

class FakeResponse:
    def __init__(self, data):
        self.status_code, self._data = 200, data

    def json(self):
        return self._data


@pytest.fixture
def site(monkeypatch):
    """The runner's /inspect returns the practice site at its current version."""
    class Site:
        version = 1
        runs = []

    def post(url, json=None, timeout=None):
        if url.endswith("/run"):
            Site.runs.append(json)
            return FakeResponse({"results": [], "duration_s": 1.0, "error": "not run in this test",
                                 "blocked": [], "exit_code": 1, "output": "", "target": "127.0.0.1"})
        return FakeResponse(scan(Site.version))
    monkeypatch.setattr(main.httpx, "post", post)
    return Site


@pytest.fixture
def client(site):
    with TestClient(main.app) as c:
        yield c


@pytest.fixture
def coded_plan(client):
    """An approved plan with code built from the v1 inspection (no model needed)."""
    inspection_id = client.post("/api/inspect", json={"url": "http://127.0.0.1:8002/"}).json()["inspection_id"]
    plan_id = client.post("/api/plans", json={"inspection_id": inspection_id}).json()["id"]
    version = client.post(f"/api/plans/{plan_id}/versions", json={"kind": "plan", "content": plan()}).json()
    assert client.post(f"/api/plans/{plan_id}/approve", json={"version": version["version"]}).status_code == 200
    source, meta = codegen.build_page_object(plan(), scan(1), inspection_id, plan_id, version["version"])
    header = codegen.tests_header(plan(), plan_id, version["version"], meta, "test")
    db.save_version(plan_id, "page_object", source, source="generator", plan_version=version["version"])
    db.save_version(plan_id, "tests", header + TESTS, source="generator", plan_version=version["version"])
    code = client.get(f"/api/plans/{plan_id}").json()["code"]
    assert code["ready"], code["problems"]
    return {"id": plan_id, "inspection_id": inspection_id}


def test_rescan_needs_code(client):
    inspection_id = client.post("/api/inspect", json={"url": "http://127.0.0.1:8002/"}).json()["inspection_id"]
    plan_id = client.post("/api/plans", json={"inspection_id": inspection_id}).json()["id"]
    assert client.post(f"/api/plans/{plan_id}/rescan").status_code == 409


def test_rescan_compares_and_changes_nothing_yet(client, site, coded_plan):
    site.version = 2
    rescan = client.post(f"/api/plans/{coded_plan['id']}/rescan").json()
    assert rescan["status"] == "open" and rescan["base_inspection_id"] == coded_plan["inspection_id"]
    items = {i["element_id"]: i for i in rescan["comparison"]["items"]}
    assert items[1]["status"] == "changed" and items[1]["property"] == "username_input"
    assert items[1]["used_by"] == ["TC1"] and items[3]["used_by"] == ["TC2"]
    assert items[5]["used_by"] == [] and items[5]["property"] is None
    assert rescan["base"]["element_count"] == 5 and rescan["new"]["element_count"] == 6
    plan_now = client.get(f"/api/plans/{coded_plan['id']}").json()
    assert plan_now["latest"]["page_object"]["version"] == 1 and plan_now["code"]["ready"]
    assert client.get(f"/api/plans/{coded_plan['id']}/rescans").json()[0]["id"] == rescan["id"]


def test_g3_needs_an_answer_for_every_ambiguous_element(client, site, coded_plan):
    site.version = 2
    rescan = client.post(f"/api/plans/{coded_plan['id']}/rescan").json()
    r = client.post(f"/api/rescans/{rescan['id']}/apply", json={"choices": {}})
    assert r.status_code == 400 and "element #4" in r.json()["detail"]
    r = client.post(f"/api/rescans/{rescan['id']}/apply", json={"choices": {"4": 6}})
    assert r.status_code == 400 and "isn't one of its candidates" in r.json()["detail"]


def test_g3_repairs_only_locators_and_keeps_the_intent(client, site, coded_plan):
    plan_id = coded_plan["id"]
    before = client.get(f"/api/plans/{plan_id}").json()
    site.version = 2
    rescan = client.post(f"/api/plans/{plan_id}/rescan").json()
    r = client.post(f"/api/rescans/{rescan['id']}/apply", json={"choices": {"4": 4}})
    assert r.status_code == 200, r.text
    body = r.json()
    assert [c["prop"] for c in body["changes"]] == ["username_input", "sign_in_button"]
    assert body["affected_tests"] == ["test_tc1_wrong_password"]
    assert body["unresolved"] == [{"element_id": 3, "used_by": ["TC2"], "name": "Remember me", "status": "missing"}]
    assert body["warnings"][0]["case"] == "TC1"  # the button now says Continue

    after = client.get(f"/api/plans/{plan_id}").json()
    po = after["latest"]["page_object"]
    assert po["version"] == 2 and po["source"] == "repair" and po["note"].startswith(f"Repair from rescan #{rescan['id']}")
    assert after["latest"]["plan"]["version"] == before["latest"]["plan"]["version"]   # plan untouched
    assert after["status"] == "approved"
    assert after["latest"]["tests"]["version"] == before["latest"]["tests"]["version"]  # tests untouched
    old_lines, new_lines = before["latest"]["page_object"]["content"].split("\n"), po["content"].split("\n")
    assert sum(a != b for a, b in zip(old_lines, new_lines)) == 4

    # Checked against the rescan now: ready, with a warning for the missing Remember me box.
    code = after["code"]
    assert code["ready"] and code["summary"]["errors"] == 0
    assert any("wasn't found in the last rescan, so TC2" in p["message"] for p in code["problems"])
    assert {l["element_id"]: l["code"] for l in code["locators"]}[1] == \
        'get_by_role("textbox", name="User name", exact=True)'

    # The current inspection has the plan's numbers and the rescan's screenshot id.
    current = client.get(f"/api/inspections/{coded_plan['inspection_id']}?current=true").json()
    assert current["screenshot_id"] == rescan["new_inspection_id"] and current["rescan_id"] == rescan["id"]
    assert {e["id"]: e["label"] or e["text"] for e in current["elements"]}[1] == "User name"

    # Recent inspections label the rescan; the rescan can't be applied twice.
    listed = {i["inspection_id"]: i for i in client.get("/api/inspections").json()}
    assert listed[rescan["new_inspection_id"]]["rescan_of"]["plan_id"] == plan_id
    assert client.post(f"/api/rescans/{rescan['id']}/apply", json={"choices": {"4": 4}}).status_code == 409

    # G2 still guards the rerun: it records the repaired page object version.
    run = client.post(f"/api/plans/{plan_id}/runs", json={
        "page_object_version": 2, "tests_version": after["latest"]["tests"]["version"],
        "tests": body["affected_tests"]}).json()
    assert run["page_object_version"] == 2 and site.runs[-1]["selected"] == ["test_tc1_wrong_password"]
    assert 'name="User name"' in site.runs[-1]["page_object"]


def test_choosing_the_element_the_old_locator_finds_needs_no_repair(client, site, coded_plan):
    site.version = 2
    rescan = client.post(f"/api/plans/{coded_plan['id']}/rescan").json()
    body = client.post(f"/api/rescans/{rescan['id']}/apply", json={"choices": {"4": 1}}).json()
    assert [c["prop"] for c in body["changes"]] == ["username_input"]  # the header button keeps "Sign in"
    assert body["warnings"] == []


def test_a_rescan_is_superseded_by_a_newer_one(client, site, coded_plan):
    site.version = 2
    first = client.post(f"/api/plans/{coded_plan['id']}/rescan").json()
    client.post(f"/api/plans/{coded_plan['id']}/rescan")
    assert client.get(f"/api/rescans/{first['id']}").json()["status"] == "superseded"
    assert client.post(f"/api/rescans/{first['id']}/apply", json={"choices": {"4": 4}}).status_code == 409


def test_code_edited_after_the_rescan_needs_a_new_rescan(client, site, coded_plan):
    site.version = 2
    rescan = client.post(f"/api/plans/{coded_plan['id']}/rescan").json()
    po = client.get(f"/api/plans/{coded_plan['id']}").json()["latest"]["page_object"]["content"]
    client.post(f"/api/plans/{coded_plan['id']}/versions", json={"kind": "page_object", "content": po + "\n"})
    r = client.post(f"/api/rescans/{rescan['id']}/apply", json={"choices": {"4": 4}})
    assert r.status_code == 409 and "rescan the page again" in r.json()["detail"]


def test_a_second_rescan_compares_with_the_repaired_state(client, site, coded_plan):
    site.version = 2
    rescan = client.post(f"/api/plans/{coded_plan['id']}/rescan").json()
    client.post(f"/api/rescans/{rescan['id']}/apply", json={"choices": {"4": 4}})
    again = client.post(f"/api/plans/{coded_plan['id']}/rescan").json()
    assert again["base_inspection_id"] == rescan["new_inspection_id"]
    status = {i["element_id"]: i["status"] for i in again["comparison"]["items"]}
    assert status[1] == "unchanged" and status[4] == "unchanged" and status[3] == "missing"


def test_frontend_has_the_maintain_tab(client):
    html = client.get("/").text
    assert 'data-stage="maintain"' in html and 'id="stage-maintain"' in html and "maintain.js" in html
    assert client.get("/maintain.js").status_code == 200


# ---------- the practice site itself, scanned with a real browser ----------

@pytest.mark.skipif(not chromium_launches(), reason="Playwright's Chromium isn't installed "
                                                 "(uv run playwright install chromium)")
def test_the_practice_site_scans_as_designed():
    import uvicorn
    from practice import server as practice
    from runner.inspector import inspect_page

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(practice.app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    while not srv.started:
        time.sleep(0.05)
    try:
        url = f"http://127.0.0.1:{port}/"
        practice.state["version"] = "1"
        v1 = inspect_page(url, headless=True)
        practice.state["version"] = "2"
        v2 = inspect_page(url, headless=True)
    finally:
        practice.state["version"] = "1"
        srv.should_exit = True
        thread.join(5)
    result = maintenance.compare(v1, v2, maintenance.used_elements(plan()))
    assert result["counts"] == {"unchanged": 2, "changed": 1, "ambiguous": 1, "missing": 1, "new": 3}
