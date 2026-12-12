"""Tests for the backend API. The runner and Ollama are replaced by fakes."""
import base64
import json

import pytest
from fastapi.testclient import TestClient

from backend import main

TINY_PNG = base64.b64encode(
    bytes.fromhex(
        "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
        "1f15c4890000000d4944415478da63f8cfc0f01f0005000201a0c5d6d30000000049454e44ae426082"
    )
).decode()


def fake_inspection():
    return {
        "url": "https://example.com/login",
        "title": "Login",
        "http_status": 200,
        "scan_seconds": 1.0,
        "browser": "chromium test",
        "element_count": 1,
        "truncated": False,
        "warnings": [],
        "elements": [{
            "id": 1, "tag": "input", "text": "", "label": "Email",
            "attributes": {"id": "email"}, "visible": True, "enabled": True,
            "form": None, "box": {"x": 0, "y": 0, "w": 10, "h": 10},
            "locators": [{"code": 'get_by_label("Email", exact=True)', "unique": True}],
        }],
        "screenshot_png": TINY_PNG,
    }


class FakeResponse:
    def __init__(self, status_code, body):
        self.status_code = status_code
        self._body = body

    def json(self):
        return self._body


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main.httpx, "post", lambda *a, **k: FakeResponse(200, fake_inspection()))
    return TestClient(main.app)


@pytest.fixture
def inspection_id(client):
    return client.post("/api/inspect", json={"url": "https://example.com/login"}).json()["inspection_id"]


@pytest.fixture
def plan_id(client, inspection_id):
    return client.post("/api/plans", json={"inspection_id": inspection_id, "goal": "g"}).json()["id"]


# ---------- existing endpoints still work ----------

def test_inspect_saves_json_and_screenshot(client, isolated_data):
    body = client.post("/api/inspect", json={"url": "https://example.com/login"}).json()
    assert body["has_screenshot"] is True and "screenshot_png" not in body
    folder = isolated_data / "inspections"
    assert (folder / f"{body['inspection_id']}.json").is_file()
    shot = client.get(f"/api/inspections/{body['inspection_id']}/screenshot")
    assert shot.status_code == 200 and shot.headers["content-type"] == "image/png"


def test_inspect_passes_runner_errors(monkeypatch):
    monkeypatch.setattr(main.httpx, "post", lambda *a, **k: FakeResponse(400, {"detail": "bad url"}))
    r = TestClient(main.app).post("/api/inspect", json={"url": "nope"})
    assert r.status_code == 400 and r.json()["detail"] == "bad url"


def test_inspect_when_runner_is_down(monkeypatch):
    def down(*a, **k):
        raise main.httpx.ConnectError("refused")
    monkeypatch.setattr(main.httpx, "post", down)
    r = TestClient(main.app).post("/api/inspect", json={"url": "https://example.com"})
    assert r.status_code == 502


def test_unknown_screenshot(client):
    assert client.get("/api/inspections/nope/screenshot").status_code == 404
    assert client.get("/api/inspections/..%2Fx/screenshot").status_code == 404


def test_summarize_uses_selected_elements(client, inspection_id, monkeypatch, isolated_data):
    seen = {}

    def fake_ask(goal, page, elements):
        seen["ids"] = [e["id"] for e in elements]
        return "answer", {"model": "m", "prompt_tokens": 1, "output_tokens": 2, "response_time_s": 0.1}
    monkeypatch.setattr(main, "ask_model", fake_ask)
    r = client.post("/api/summarize", json={"inspection_id": inspection_id, "goal": "g", "element_ids": [1]})
    assert r.status_code == 200 and r.json()["answer"] == "answer" and seen["ids"] == [1]
    assert (isolated_data / "model_calls.jsonl").is_file()
    bad = client.post("/api/summarize", json={"inspection_id": inspection_id, "element_ids": [99]})
    assert bad.status_code == 400
    assert client.post("/api/summarize", json={"inspection_id": "nope"}).status_code == 404


def test_frontend_is_served(client):
    page = client.get("/")
    assert page.status_code == 200 and "Web Testing Assistant" in page.text
    assert 'class="stages"' in page.text


# ---------- plans ----------

def test_create_plan(client, inspection_id):
    r = client.post("/api/plans", json={"inspection_id": inspection_id, "goal": "Check login"})
    assert r.status_code == 200
    assert r.json()["status"] == "draft" and r.json()["goal"] == "Check login"


def test_create_plan_needs_a_real_inspection(client):
    assert client.post("/api/plans", json={"inspection_id": "nope"}).status_code == 404


def test_list_plans(client, inspection_id, plan_id):
    assert [p["id"] for p in client.get("/api/plans").json()] == [plan_id]
    assert len(client.get("/api/plans", params={"inspection_id": inspection_id}).json()) == 1
    assert client.get("/api/plans", params={"inspection_id": "other"}).json() == []


def test_get_plan_with_latest_versions(client, plan_id):
    body = client.get(f"/api/plans/{plan_id}").json()
    assert body["latest"] == {"plan": None, "page_object": None, "tests": None}
    client.post(f"/api/plans/{plan_id}/versions", json={"kind": "tests", "content": "code"})
    assert client.get(f"/api/plans/{plan_id}").json()["latest"]["tests"]["content"] == "code"
    assert client.get("/api/plans/999").status_code == 404


def test_save_version_text_and_json(client, plan_id):
    r = client.post(f"/api/plans/{plan_id}/versions", json={"kind": "tests", "content": "x = 1", "note": "n"})
    assert r.json()["version"] == 1 and r.json()["source"] == "tester" and r.json()["note"] == "n"
    r = client.post(f"/api/plans/{plan_id}/versions", json={"kind": "plan", "content": {"cases": [{"title": "A"}]}})
    content = r.json()["content"]
    assert content.startswith("{\n  \"goal\"")  # stored as readable JSON, in the full plan shape
    assert json.loads(content)["cases"][0]["title"] == "A"


def test_save_version_rejects_bad_input(client, plan_id):
    assert client.post(f"/api/plans/{plan_id}/versions", json={"kind": "readme", "content": "x"}).status_code == 400
    assert client.post("/api/plans/999/versions", json={"kind": "plan", "content": "x"}).status_code == 404
    assert client.post(f"/api/plans/{plan_id}/versions", json={"kind": "plan"}).status_code == 422


def test_version_history_and_get(client, plan_id):
    for text in ("one", "two"):
        client.post(f"/api/plans/{plan_id}/versions", json={"kind": "plan", "content": text})
    history = client.get(f"/api/plans/{plan_id}/versions", params={"kind": "plan"}).json()
    assert [v["version"] for v in history] == [1, 2]
    assert client.get(f"/api/plans/{plan_id}/versions/plan/1").json()["content"] == "one"
    assert client.get(f"/api/plans/{plan_id}/versions/plan/5").status_code == 404
    assert client.get(f"/api/plans/{plan_id}/versions", params={"kind": "x"}).status_code == 400


def test_diff_and_restore(client, plan_id):
    for text in ("a\nb", "a\nc"):
        client.post(f"/api/plans/{plan_id}/versions", json={"kind": "tests", "content": text})
    diff = client.get(f"/api/plans/{plan_id}/diff", params={"kind": "tests", "a": 1, "b": 2}).json()["diff"]
    assert "-b" in diff and "+c" in diff
    assert client.get(f"/api/plans/{plan_id}/diff", params={"kind": "tests", "a": 1, "b": 9}).status_code == 404

    restored = client.post(f"/api/plans/{plan_id}/versions/tests/1/restore").json()
    assert restored["version"] == 3 and restored["content"] == "a\nb" and restored["source"] == "restore"
    assert client.post(f"/api/plans/{plan_id}/versions/tests/9/restore").status_code == 404
    assert client.post(f"/api/plans/{plan_id}/versions/readme/1/restore").status_code == 400


# ---------- Step 2: test design and approval (G1) ----------

from backend import plan_design  # noqa: E402

MODEL_USAGE = {"model": "m", "model_digest": None, "prompt_tokens": 100, "output_tokens": 50, "response_time_s": 2.0}


def model_reply(cases, questions=()):
    return json.dumps({"questions": list(questions), "cases": cases})


def case(element_id=1, basis="observed", check="visible"):
    return {"title": "Email field is shown",
            "steps": [{"action": "fill", "element_id": element_id, "value": "a@b.c"}],
            "expected": [{"check": check, "element_id": element_id, "value": "", "basis": basis}]}


@pytest.fixture
def fake_model(monkeypatch):
    """Replace the Ollama call. Set fake_model.replies to what the model should answer."""
    class Fake:
        replies = []
        calls = []

    def chat(messages, format=None, options=None):
        Fake.calls.append(messages)
        return Fake.replies.pop(0), dict(MODEL_USAGE)
    monkeypatch.setattr(plan_design.model_client, "chat", chat)
    return Fake


def generate(client, plan_id, **body):
    return client.post(f"/api/plans/{plan_id}/generate", json={"goal": "Check login", **body})


def test_generate_saves_a_model_version_with_problems(client, plan_id, fake_model, isolated_data):
    fake_model.replies = [model_reply([case()], questions=["What happens after login?"])]
    r = generate(client, plan_id, requirements="Login needs an email")
    assert r.status_code == 200
    body = r.json()
    assert body["version"] == 1 and body["source"] == "model" and body["note"] == "Designed by the model"
    saved = json.loads(body["content"])
    assert saved["goal"] == "Check login" and saved["requirements"] == "Login needs an email"
    assert saved["cases"][0]["id"] == "TC1"
    assert body["summary"] == {"errors": 0, "to_confirm": 1, "warnings": 0, "can_approve": False}
    assert body["usage"]["prompt_tokens"] == 100 and body["elements_used"] == 1

    log = [json.loads(line) for line in (isolated_data / "model_calls.jsonl").read_text().splitlines()]
    assert log[-1]["purpose"] == "plan_design" and log[-1]["version"] == 1
    assert log[-1]["prompt_tokens"] == 100 and log[-1]["questions"] == 1


def test_generate_flags_unknown_elements(client, plan_id, fake_model):
    fake_model.replies = [model_reply([case(element_id=42)])]
    body = generate(client, plan_id).json()
    assert body["summary"]["errors"] >= 1 and body["summary"]["can_approve"] is False
    assert any("#42" in p["message"] for p in body["problems"])


def test_generate_checks_selected_elements_and_inspection(client, plan_id, fake_model):
    assert generate(client, plan_id, element_ids=[99]).status_code == 400
    assert client.post("/api/plans/999/generate", json={}).status_code == 404


def test_generate_reports_model_errors(client, plan_id, fake_model, isolated_data):
    fake_model.replies = ["not json", "still not json"]
    r = generate(client, plan_id)
    assert r.status_code == 502 and "readable JSON" in r.json()["detail"]
    assert client.get(f"/api/plans/{plan_id}").json()["latest"]["plan"] is None  # nothing saved
    log = [json.loads(line) for line in (isolated_data / "model_calls.jsonl").read_text().splitlines()]
    assert log[-1]["attempts"] == 2 and "error" in log[-1]


def test_refine_sends_answers_and_current_cases(client, plan_id, fake_model):
    fake_model.replies = [model_reply([case()], questions=["What happens after login?"])]
    first = json.loads(generate(client, plan_id).json()["content"])
    first["clarifications"][0]["answer"] = "The dashboard opens"
    fake_model.replies = [model_reply([case()])]
    r = generate(client, plan_id, base=first)
    assert r.json()["note"] == "Refined by the model" and r.json()["version"] == 2
    prompt = fake_model.calls[-1][1]["content"]
    assert "A: The dashboard opens" in prompt and "Current test cases" in prompt
    refined = json.loads(r.json()["content"])
    assert refined["clarifications"][0]["answer"] == "The dashboard opens"  # kept
    assert r.json()["summary"]["can_approve"] is True


def test_tester_save_is_validated_and_normalized(client, plan_id):
    content = {"cases": [{"title": "T", "steps": [{"action": "click", "element_id": "1"}],
                          "expected": [{"check": "page_text", "value": "Hi", "basis": "requirement"}]}]}
    r = client.post(f"/api/plans/{plan_id}/versions", json={"kind": "plan", "content": content})
    body = r.json()
    assert body["source"] == "tester" and body["summary"]["can_approve"] is True
    assert json.loads(body["content"])["cases"][0]["steps"][0]["element_id"] == 1
    bad = client.post(f"/api/plans/{plan_id}/versions", json={"kind": "plan", "content": "not json"}).json()
    assert bad["summary"]["errors"] == 1 and "not valid JSON" in bad["problems"][0]["message"]
    # code versions don't get plan problems
    assert "problems" not in client.post(f"/api/plans/{plan_id}/versions", json={"kind": "tests", "content": "x"}).json()


def test_approve_is_blocked_until_the_plan_is_valid(client, plan_id, fake_model):
    assert client.post(f"/api/plans/{plan_id}/approve", json={"version": 1}).status_code == 409  # no version yet

    fake_model.replies = [model_reply([case(basis="assumption")])]
    generate(client, plan_id)
    r = client.post(f"/api/plans/{plan_id}/approve", json={"version": 1})
    assert r.status_code == 409 and r.json()["detail"]["summary"]["to_confirm"] == 1

    plan = json.loads(client.get(f"/api/plans/{plan_id}").json()["latest"]["plan"]["content"])
    plan["cases"][0]["expected"][0]["confirmed"] = True
    client.post(f"/api/plans/{plan_id}/versions", json={"kind": "plan", "content": plan})

    assert client.post(f"/api/plans/{plan_id}/approve", json={"version": 1}).status_code == 409  # stale version
    approved = client.post(f"/api/plans/{plan_id}/approve", json={"version": 2})
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved" and approved.json()["approved_version"] == 2


def test_editing_an_approved_plan_goes_back_to_draft(client, plan_id, fake_model):
    fake_model.replies = [model_reply([case()])]
    generate(client, plan_id)
    client.post(f"/api/plans/{plan_id}/approve", json={"version": 1})
    plan = json.loads(client.get(f"/api/plans/{plan_id}").json()["latest"]["plan"]["content"])
    plan["cases"][0]["title"] = "Renamed"
    client.post(f"/api/plans/{plan_id}/versions", json={"kind": "plan", "content": plan})
    body = client.get(f"/api/plans/{plan_id}").json()
    assert body["status"] == "draft" and body["approved_version"] == 1
    assert body["latest"]["plan"]["version"] == 2 and "summary" in body["latest"]["plan"]

    restored = client.post(f"/api/plans/{plan_id}/versions/plan/1/restore").json()
    assert restored["version"] == 3 and restored["summary"]["can_approve"] is True
    assert client.get(f"/api/plans/{plan_id}").json()["status"] == "draft"


def test_frontend_has_the_plan_tab(client):
    page = client.get("/").text
    assert 'data-stage="plan"' in page and 'id="stage-plan"' in page and "plan.js" in page
    assert client.get("/plan.js").status_code == 200


# ---------- Step 3: code generation and checks ----------

GOOD_TEST = '''def test_tc1_email(page):
    """TC1 · Email field is shown"""
    login = LoginPage(page)
    login.open()
    login.fill_email_input("a@b.c")
    expect(login.email_input).to_have_value("a@b.c")'''


def code_reply(code=GOOD_TEST):
    return json.dumps({"tests": [{"case_id": "TC1", "code": code}]})


@pytest.fixture
def approved_plan(client, plan_id, fake_model):
    """A plan whose newest version (1) is approved: fill the email, check its value."""
    content = {"cases": [{"title": "Email field is shown",
                          "steps": [{"action": "fill", "element_id": 1, "value": "a@b.c"}],
                          "expected": [{"check": "element_value", "element_id": 1, "value": "a@b.c",
                                        "basis": "observed"}]}]}
    client.post(f"/api/plans/{plan_id}/versions", json={"kind": "plan", "content": content})
    assert client.post(f"/api/plans/{plan_id}/approve", json={"version": 1}).status_code == 200
    return plan_id


def generate_code(client, plan_id):
    return client.post(f"/api/plans/{plan_id}/code")


def model_log(folder):
    return [json.loads(line) for line in (folder / "model_calls.jsonl").read_text().splitlines()]


def test_code_needs_an_approved_plan(client, plan_id):
    r = generate_code(client, plan_id)
    assert r.status_code == 409 and "Approve the test plan" in r.json()["detail"]
    assert client.get(f"/api/plans/{plan_id}").json()["code"] is None


def test_generate_code_saves_both_files_checked(client, approved_plan, fake_model, isolated_data):
    fake_model.replies = [code_reply()]
    r = generate_code(client, approved_plan)
    assert r.status_code == 200
    body = r.json()
    assert body["page_object"]["source"] == "generator" and body["page_object"]["plan_version"] == 1
    assert "class LoginPage:" in body["page_object"]["content"]
    assert body["tests"]["source"] == "model" and "from login_page import LoginPage" in body["tests"]["content"]
    assert body["code"]["ready"] is True and body["code"]["stale"] is False
    assert body["code"]["locators"][0]["property"] == "email_input"
    assert [c["purpose"] for c in body["calls"]] == ["code_generate"]
    log = model_log(isolated_data)[-1]
    assert log["purpose"] == "code_generate" and log["plan_version"] == 1 and log["errors_after"] == 0
    assert client.get(f"/api/plans/{approved_plan}").json()["code"]["ready"] is True


def test_the_model_gets_one_fix_attempt(client, approved_plan, fake_model, isolated_data):
    no_assert = GOOD_TEST.rsplit("\n", 1)[0]
    fake_model.replies = [code_reply(no_assert), code_reply()]
    body = generate_code(client, approved_plan).json()
    assert [c["purpose"] for c in body["calls"]] == ["code_generate", "code_fix"]
    assert "after one fix attempt" in body["tests"]["note"] and body["code"]["ready"]
    assert "is not asserted" in fake_model.calls[-1][-1]["content"]
    assert [l["purpose"] for l in model_log(isolated_data)][-2:] == ["code_generate", "code_fix"]


def test_code_that_still_fails_is_saved_with_its_problems(client, approved_plan, fake_model):
    no_assert = GOOD_TEST.rsplit("\n", 1)[0]
    fake_model.replies = [code_reply(no_assert), code_reply(no_assert)]
    body = generate_code(client, approved_plan).json()
    assert body["tests"]["version"] == 1 and body["code"]["ready"] is False
    assert body["code"]["summary"]["errors"] == 1


def test_model_errors_return_502_and_save_nothing(client, approved_plan, fake_model, isolated_data):
    fake_model.replies = ["nope", "nope"]
    r = generate_code(client, approved_plan)
    assert r.status_code == 502 and client.get(f"/api/plans/{approved_plan}").json()["code"] is None
    assert model_log(isolated_data)[-1]["purpose"] == "code_generate" and "error" in model_log(isolated_data)[-1]


def test_tester_edits_are_checked_and_keep_the_plan_version(client, approved_plan, fake_model):
    fake_model.replies = [code_reply()]
    tests = generate_code(client, approved_plan).json()["tests"]["content"]
    edited = tests.replace('to_have_value("a@b.c")', 'to_have_value("a@b")')
    body = client.post(f"/api/plans/{approved_plan}/versions", json={"kind": "tests", "content": edited}).json()
    assert body["version"] == 2 and body["source"] == "tester" and body["plan_version"] == 1
    assert body["code"]["ready"] is False
    assert any("is not asserted" in p["message"] for p in body["code"]["problems"])

    restored = client.post(f"/api/plans/{approved_plan}/versions/tests/1/restore").json()
    assert restored["plan_version"] == 1 and restored["code"]["ready"] is True


def test_code_goes_stale_when_the_plan_changes(client, approved_plan, fake_model):
    fake_model.replies = [code_reply()]
    generate_code(client, approved_plan)
    plan = json.loads(client.get(f"/api/plans/{approved_plan}").json()["latest"]["plan"]["content"])
    plan["cases"][0]["title"] = "Renamed"
    client.post(f"/api/plans/{approved_plan}/versions", json={"kind": "plan", "content": plan})
    code = client.get(f"/api/plans/{approved_plan}").json()["code"]
    assert code["stale"] is True and code["ready"] is False and code["summary"]["errors"] == 0

    client.post(f"/api/plans/{approved_plan}/approve", json={"version": 2})
    assert client.get(f"/api/plans/{approved_plan}").json()["code"]["stale"] is True  # code is from v1
    fake_model.replies = [code_reply()]
    assert generate_code(client, approved_plan).json()["code"]["plan_version"] == 2


def test_code_saved_without_generation_is_not_ready(client, plan_id):
    client.post(f"/api/plans/{plan_id}/versions", json={"kind": "tests", "content": "x"})
    code = client.get(f"/api/plans/{plan_id}").json()["code"]
    assert code["ready"] is False and "isn't linked to an approved plan" in code["problems"][0]["message"]


def test_frontend_has_the_code_tab(client):
    page = client.get("/").text
    assert 'data-stage="code"' in page and 'id="stage-code"' in page and "code.js" in page
    assert client.get("/code.js").status_code == 200
