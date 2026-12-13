"""Step 4 API tests: approve and run (G2), stored results, revisions from feedback.

The runner and Ollama are fakes; fixtures come from test_api.py.
"""
import json

import pytest

from backend import main
from test_api import (GOOD_TEST, TINY_PNG, FakeResponse, approved_plan, client, code_reply,  # noqa: F401
                      fake_inspection, fake_model, inspection_id, model_log, plan_id)


class FakeRunner:
    """Answers /inspect like the real runner and records what /run was asked to do."""

    def __init__(self):
        self.runs = []
        self.reply = None  # FakeResponse for /run, or an exception to raise

    def post(self, url, json=None, timeout=None):
        if url.endswith("/inspect"):
            return FakeResponse(200, fake_inspection())
        self.runs.append(json)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply or FakeResponse(200, runner_result())


def runner_result(*results, status="finished", message=None):
    return {"status": status, "exit_code": 1, "duration_s": 3.2, "headless": False,
            "browser": "chromium 140", "message": message, "output": "1 failed",
            "network": {"blocked": ["https://evil.test/"], "other_hosts": ["cdn.example.net"]},
            "results": list(results) or [{
                "test_name": "test_tc1_email", "nodeid": "test_login.py::test_tc1_email",
                "outcome": "failed", "duration_s": 1.5, "message": "AssertionError: wrong value",
                "line": 14, "screenshot_png": TINY_PNG}]}


@pytest.fixture
def runner(monkeypatch, client):
    fake = FakeRunner()
    monkeypatch.setattr(main.httpx, "post", fake.post)
    return fake


@pytest.fixture
def ready_code(client, approved_plan, fake_model):
    fake_model.replies = [code_reply()]
    code = client.post(f"/api/plans/{approved_plan}/code").json()["code"]
    assert code["ready"] is True
    return code


def start_run(client, plan_id, code, **body):
    return client.post(f"/api/plans/{plan_id}/runs", json={
        "page_object_version": code["page_object_version"], "tests_version": code["tests_version"], **body})


# ---------- G2: only the reviewed, checked, current code runs ----------

def test_a_run_needs_code(client, plan_id, runner):
    r = client.post(f"/api/plans/{plan_id}/runs", json={"page_object_version": 1, "tests_version": 1})
    assert r.status_code == 409 and "Generate it first" in r.json()["detail"]
    assert runner.runs == []


def test_a_run_needs_the_versions_the_tester_reviewed(client, approved_plan, ready_code, runner):
    r = client.post(f"/api/plans/{approved_plan}/runs", json={"page_object_version": 1, "tests_version": 99})
    assert r.status_code == 409 and "changed since you reviewed it" in r.json()["detail"]
    r = start_run(client, approved_plan, ready_code, cases=["TC9"])
    assert r.status_code == 400 and "TC9" in r.json()["detail"]
    assert start_run(client, approved_plan, ready_code, cases=[]).status_code == 400
    assert runner.runs == [] and client.get(f"/api/plans/{approved_plan}/runs").json() == []


def test_code_that_fails_a_check_or_is_stale_never_runs(client, approved_plan, ready_code, runner):
    tests = client.get(f"/api/plans/{approved_plan}").json()["latest"]["tests"]["content"]
    weakened = tests.replace('to_have_value("a@b.c")', 'to_have_value("a@b")')
    saved = client.post(f"/api/plans/{approved_plan}/versions", json={"kind": "tests", "content": weakened}).json()
    r = start_run(client, approved_plan, saved["code"])
    assert r.status_code == 409 and r.json()["detail"]["message"].startswith("Only code that passed")

    client.post(f"/api/plans/{approved_plan}/versions/tests/1/restore")
    plan = json.loads(client.get(f"/api/plans/{approved_plan}").json()["latest"]["plan"]["content"])
    plan["cases"][0]["title"] = "Renamed"
    client.post(f"/api/plans/{approved_plan}/versions", json={"kind": "plan", "content": plan})
    code = client.get(f"/api/plans/{approved_plan}").json()["code"]
    r = start_run(client, approved_plan, code)
    assert r.status_code == 409 and "out of date" in r.json()["detail"]["message"]
    assert runner.runs == []


# ---------- runs and results ----------

def test_an_approved_run_stores_exact_versions_results_and_screenshots(client, approved_plan, ready_code,
                                                                       runner, isolated_data):
    run = start_run(client, approved_plan, ready_code).json()
    sent = runner.runs[0]
    assert sent["module"] == "login_page" and sent["target_url"] == "https://example.com/login"
    assert sent["test_names"] is None and "class LoginPage" in sent["page_object"]
    assert "def test_tc1_email" in sent["tests"]

    assert run["status"] == "finished" and run["plan_version"] == 1
    assert (run["page_object_version"], run["tests_version"]) == (1, 1)
    assert run["counts"] == {"passed": 0, "failed": 1, "error": 0, "skipped": 0}
    assert run["duration_s"] == 3.2 and run["headless"] is False and run["browser"] == "chromium 140"
    assert run["network"]["blocked"] == ["https://evil.test/"] and run["selection"] is None
    result = run["results"][0]
    assert result["case_id"] == "TC1" and result["line"] == 14 and "wrong value" in result["message"]
    shot = client.get(result["screenshot_url"])
    assert shot.status_code == 200 and shot.headers["content-type"] == "image/png"
    assert (isolated_data / "runs" / str(run["id"]) / "test_tc1_email.png").is_file()

    listed = client.get(f"/api/plans/{approved_plan}/runs").json()
    assert [(r["id"], r["failed"], r["total"]) for r in listed] == [(run["id"], 1, 1)]
    assert "output" not in listed[0]
    assert client.get(f"/api/runs/{run['id']}").json()["output"] == "1 failed"
    assert client.get(f"/api/runs/{run['id']}/screenshots/..%2Fassistant.db").status_code == 404
    assert client.get("/api/runs/999").status_code == 404


def test_a_rerun_of_one_case_sends_only_its_test(client, approved_plan, ready_code, runner):
    run = start_run(client, approved_plan, ready_code, cases=["TC1"]).json()
    assert runner.runs[0]["test_names"] == ["test_tc1_email"] and run["selection"] == ["TC1"]


@pytest.mark.parametrize("reply, message", [
    (main.httpx.ConnectError("down"), "not running"),
    (main.httpx.ReadTimeout("slow"), "didn't answer"),
    (FakeResponse(409, {"detail": "Another test run is still going."}), "still going"),
    (FakeResponse(200, runner_result(status="error", message="No tests were collected.")), "No tests"),
])
def test_runs_that_cannot_complete_are_stored_as_errors(client, approved_plan, ready_code, runner, reply, message):
    runner.reply = reply
    run = start_run(client, approved_plan, ready_code).json()
    assert run["status"] == "error" and message in run["message"]
    assert client.get(f"/api/plans/{approved_plan}/runs").json()[0]["status"] == "error"


# ---------- feedback → revision → rerun ----------

def revise_reply(decision="revise", code="", reason="Waited for the field"):
    return json.dumps({"decision": decision, "reason": reason, "code": code})


def revise(client, plan_id, run_id=None, feedback="The field fills slowly"):
    return client.post(f"/api/plans/{plan_id}/revise",
                       json={"case_id": "TC1", "feedback": feedback, "run_id": run_id})


def test_a_revision_is_a_new_checked_version_with_a_diff(client, approved_plan, ready_code, runner,
                                                         fake_model, isolated_data):
    run = start_run(client, approved_plan, ready_code).json()
    revised = GOOD_TEST.replace("Email field is shown", "Email field is shown, revised")
    fake_model.replies = [revise_reply(code=revised)]
    body = revise(client, approved_plan, run["id"]).json()
    assert body["decision"] == "revise" and body["previous_version"] == 1
    assert body["tests"]["version"] == 2 and body["tests"]["source"] == "model"
    assert body["tests"]["note"] == f"Revised TC1 from the tester's feedback after run {run['id']}"
    assert body["code"]["ready"] is True and "+    \"\"\"TC1 · Email field is shown, revised" in body["diff"]
    prompt = fake_model.calls[-1][-1]["content"]
    assert "Decide first" in prompt
    assert "wrong value" in prompt and "The field fills slowly" in prompt and "line 14" in prompt
    log = model_log(isolated_data)[-1]
    assert log["purpose"] == "test_revise" and log["version"] == 2 and log["errors_after"] == 0

    start_run(client, approved_plan, body["code"], cases=["TC1"])
    assert runner.runs[-1]["test_names"] == ["test_tc1_email"] and "revised" in runner.runs[-1]["tests"]


def test_a_revision_that_weakens_an_assertion_cannot_run(client, approved_plan, ready_code, runner, fake_model):
    weakened = GOOD_TEST.replace('to_have_value("a@b.c")', 'to_have_value("a@b")')
    fake_model.replies = [revise_reply(code=weakened)]
    body = revise(client, approved_plan).json()
    assert body["tests"]["version"] == 2 and body["code"]["ready"] is False
    assert any("is not asserted" in p["message"] for p in body["code"]["problems"])
    assert start_run(client, approved_plan, body["code"]).status_code == 409


def test_feedback_that_changes_the_plan_saves_nothing(client, approved_plan, ready_code, fake_model, isolated_data):
    fake_model.replies = [revise_reply("plan_change", reason="Expected value must change")]
    body = revise(client, approved_plan, feedback="The field should be empty after login").json()
    assert body["decision"] == "plan_change" and "tests" not in body
    assert client.get(f"/api/plans/{approved_plan}").json()["latest"]["tests"]["version"] == 1
    assert model_log(isolated_data)[-1]["decision"] == "plan_change"

    fake_model.replies = [revise_reply("no_change", reason="The page clears the field")]
    assert revise(client, approved_plan).json()["decision"] == "no_change"
    fake_model.replies = [revise_reply(code=GOOD_TEST)]
    assert revise(client, approved_plan).json()["decision"] == "unchanged"
    assert client.get(f"/api/plans/{approved_plan}").json()["latest"]["tests"]["version"] == 1


def test_unusable_revisions_are_errors(client, approved_plan, ready_code, fake_model, isolated_data):
    helper = revise_reply(code="def helper(page):\n    pass")
    fake_model.replies = [helper, helper]
    r = revise(client, approved_plan)
    assert r.status_code == 502 and "exactly one function named test_tc1" in r.json()["detail"]
    assert "also after asking again" in r.json()["detail"]
    log = model_log(isolated_data)[-1]
    assert "error" in log and log["fix_attempt"] is True and log["prompt_tokens"] == 200
    fake_model.replies = [revise_reply("maybe"), revise_reply("maybe")]
    assert revise(client, approved_plan).status_code == 502
    fake_model.replies = [revise_reply(code=""), revise_reply(code="")]
    r = revise(client, approved_plan)
    assert r.status_code == 502 and "sent no code" in r.json()["detail"]
    broken = revise_reply(code="def test_tc1_x(page):\n    login.open(\n")
    fake_model.replies = [broken, broken]
    r = revise(client, approved_plan)
    assert r.status_code == 502 and "syntax error on line 2" in r.json()["detail"]
    assert revise(client, approved_plan, feedback="  ").status_code == 400
    r = client.post(f"/api/plans/{approved_plan}/revise", json={"case_id": "TC7", "feedback": "x"})
    assert r.status_code == 409
    assert client.get(f"/api/plans/{approved_plan}").json()["latest"]["tests"]["version"] == 1


def test_an_unusable_revision_gets_one_more_attempt(client, approved_plan, ready_code, fake_model, isolated_data):
    one_line = GOOD_TEST.replace("\n", "    ")  # seen live: the whole function on one line
    revised = GOOD_TEST.replace("Email field is shown", "Email field is shown, revised")
    fake_model.replies = [revise_reply(code=one_line), revise_reply(code=revised)]
    body = revise(client, approved_plan).json()
    assert body["decision"] == "revise" and body["code"]["ready"] is True
    assert "can't be used" in fake_model.calls[-1][-1]["content"]
    assert body["usage"]["fix_attempt"] is True and body["usage"]["prompt_tokens"] == 200


# ---------- earlier inspections ----------

def test_saved_inspections_can_be_listed_and_reopened(client, plan_id, inspection_id):
    listed = client.get("/api/inspections").json()
    assert listed[0]["inspection_id"] == inspection_id and listed[0]["plans"] == 1
    assert listed[0]["url"] == "https://example.com/login" and listed[0]["element_count"] == 1
    opened = client.get(f"/api/inspections/{inspection_id}").json()
    assert opened["inspection_id"] == inspection_id and opened["has_screenshot"] is True
    assert client.get("/api/inspections/nope").status_code == 404


def test_frontend_has_the_run_tab(client):
    page = client.get("/").text
    assert 'data-stage="run"' in page and 'id="stage-run"' in page and "run.js" in page
    assert client.get("/run.js").status_code == 200


def test_a_revision_has_an_output_limit(client, approved_plan, ready_code, monkeypatch):
    seen = {}

    def chat(messages, format=None, options=None):
        seen["options"] = options
        return revise_reply("no_change"), {"model": "m", "prompt_tokens": 1, "output_tokens": 1,
                                           "response_time_s": 0.1}
    monkeypatch.setattr(main.revision.codegen.model_client, "chat", chat)
    assert revise(client, approved_plan).json()["decision"] == "no_change"
    assert seen["options"]["num_predict"] == 800
