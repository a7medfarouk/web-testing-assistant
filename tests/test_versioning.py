"""Phase 2, Step 6: model-call cache, usage averages, version history (diff, restore)."""
import json

import pytest
from fastapi.testclient import TestClient

from backend import db, main, model_client, plan_design, storage, usage

from test_api import MODEL_USAGE, FakeResponse, case, fake_inspection, model_reply


# ---------- cache of identical model requests ----------

@pytest.fixture
def counted_chat(monkeypatch):
    """A fake Ollama chat that counts its calls and answers with a numbered JSON object."""
    class Fake:
        calls = 0
        answer = None  # fixed answer instead of the numbered one

    def chat(messages, format=None, options=None):
        Fake.calls += 1
        answer = Fake.answer if Fake.answer is not None else json.dumps({"n": Fake.calls})
        return answer, {**MODEL_USAGE, "response_time_s": 3.5}
    monkeypatch.setattr(model_client, "chat", chat)
    return Fake


MESSAGES = [{"role": "user", "content": "hello"}]


def test_an_identical_request_is_answered_from_the_cache(counted_chat):
    first, u1 = model_client.cached_chat(MESSAGES, options={"num_ctx": 1})
    second, u2 = model_client.cached_chat(MESSAGES, options={"num_ctx": 1})
    assert counted_chat.calls == 1 and first == second == '{"n": 1}'
    assert u1["reused"] is False and u1["response_time_s"] == 3.5
    assert u2["reused"] is True and u2["original_response_time_s"] == 3.5
    assert u2["response_time_s"] < 1 and u2["reused_from"]
    assert u2["prompt_tokens"] == 100  # Ollama's counts of the original call
    assert db.cache_stats() == {"entries": 1, "hits": 1}


@pytest.mark.parametrize("change", [
    {"messages": [{"role": "user", "content": "hello!"}]},
    {"options": {"num_ctx": 2}},
    {"format": {"type": "object"}},
])
def test_a_different_request_is_not_reused(counted_chat, change):
    model_client.cached_chat(MESSAGES, options={"num_ctx": 1})
    request = {"messages": MESSAGES, "options": {"num_ctx": 1}, **change}
    _, u = model_client.cached_chat(**request)
    assert counted_chat.calls == 2 and u["reused"] is False


def test_another_model_build_is_not_reused(counted_chat, monkeypatch):
    model_client.cached_chat(MESSAGES)
    monkeypatch.setattr(model_client, "_digest", {"value": "other-build", "at": 1e18})
    _, u = model_client.cached_chat(MESSAGES)
    assert counted_chat.calls == 2 and u["reused"] is False


def test_fresh_calls_skip_the_cache_and_replace_the_answer(counted_chat):
    model_client.cached_chat(MESSAGES)
    with model_client.fresh_calls():
        answer, u = model_client.cached_chat(MESSAGES)
    assert counted_chat.calls == 2 and answer == '{"n": 2}' and u["reused"] is False
    again, u = model_client.cached_chat(MESSAGES)  # the fresh answer is the one stored now
    assert again == '{"n": 2}' and u["reused"] is True and counted_chat.calls == 2
    with model_client.fresh_calls(False):
        model_client.cached_chat(MESSAGES)
    assert counted_chat.calls == 2


def test_unusable_answers_are_never_stored(counted_chat):
    counted_chat.answer = "not json"
    model_client.cached_chat(MESSAGES, valid=model_client.is_json_object)
    model_client.cached_chat(MESSAGES, valid=model_client.is_json_object)
    assert counted_chat.calls == 2 and db.cache_stats()["entries"] == 0


def test_chat_json_retries_past_a_bad_answer_and_caches_the_good_one(counted_chat, monkeypatch):
    replies = iter(["not json", '{"ok": 1}'])
    monkeypatch.setattr(model_client, "chat", lambda *a, **k: (next(replies), dict(MODEL_USAGE)))
    reply, _, total = model_client.chat_json(MESSAGES, {"type": "object"})
    assert reply == {"ok": 1} and total["attempts"] == 2 and total["reused"] is False
    # The retry is the identical request, so its good answer is what the cache holds:
    # asking again reuses it at once, and the bad first answer is never reused.
    monkeypatch.setattr(model_client, "chat", lambda *a, **k: pytest.fail("the model was called"))
    reply, _, total = model_client.chat_json(MESSAGES, {"type": "object"})
    assert reply == {"ok": 1} and total["reused"] is True and total["attempts"] == 1


def test_the_model_digest_is_asked_at_most_once_a_minute(monkeypatch):
    asked = []
    monkeypatch.setattr(model_client, "_ask_digest", lambda: asked.append(1) or "abc")
    assert model_client.model_digest() == "abc" and model_client.model_digest() == "abc"
    assert len(asked) == 1


# ---------- the cache through the API ----------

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


@pytest.fixture
def design_model(monkeypatch):
    class Fake:
        calls = 0

    def chat(messages, format=None, options=None):
        Fake.calls += 1
        return model_reply([case()]), dict(MODEL_USAGE)
    monkeypatch.setattr(plan_design.model_client, "chat", chat)
    return Fake


def log_lines(folder):
    return [json.loads(line) for line in (folder / "model_calls.jsonl").read_text().splitlines()]


def test_repeating_a_design_request_reuses_the_answer_and_says_so(client, plan_id, design_model, isolated_data):
    body = {"goal": "Check login"}
    first = client.post(f"/api/plans/{plan_id}/generate", json=body).json()
    second = client.post(f"/api/plans/{plan_id}/generate", json=body).json()
    assert design_model.calls == 1
    assert first["usage"]["reused"] is False and second["usage"]["reused"] is True
    assert second["version"] == 2 and second["content"] == first["content"]  # still a new version
    log = log_lines(isolated_data)
    assert [r["reused"] for r in log] == [False, True]
    assert all(r["session"] == storage.SESSION_ID for r in log)

    fresh = client.post(f"/api/plans/{plan_id}/generate?fresh=true", json=body).json()
    assert design_model.calls == 2 and fresh["usage"]["reused"] is False and fresh["version"] == 3


# ---------- usage averages ----------

def record(**fields):
    return {"model": "m", "prompt_tokens": 100, "output_tokens": 10, **fields}


def write_log(folder, records):
    (folder / "model_calls.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))


def test_stats_count_fresh_calls_and_reused_apart():
    s = usage.stats([
        record(purpose="plan_design", response_time_s=10.0),
        record(purpose="code_generate", response_time_s=4.0, prompt_tokens=None),
        record(purpose="plan_design", response_time_s=0.01, reused=True, original_response_time_s=10.0),
        record(purpose="code_fix", response_time_s=6.0, error="bad JSON"),
    ])
    assert s["calls"] == 3 and s["reused"] == 1 and s["errors"] == 1
    assert s["avg_response_time_s"] == round((10 + 4 + 6) / 3, 2)
    assert s["total_response_time_s"] == 20.0 and s["saved_time_s"] == 10.0
    assert s["tokens_not_reported"] == 1 and s["avg_prompt_tokens"] == 100
    assert s["total_prompt_tokens"] == 200 and s["total_output_tokens"] == 30  # the unreported call adds none
    assert s["by_purpose"]["plan_design"] == {
        "calls": 1, "reused": 1, "avg_response_time_s": 10.0, "avg_prompt_tokens": 100,
        "avg_output_tokens": 10, "total_prompt_tokens": 100, "total_output_tokens": 10}


def test_stats_of_nothing():
    s = usage.stats([])
    assert s["calls"] == 0 and s["avg_response_time_s"] is None and s["avg_prompt_tokens"] is None


def test_report_splits_page_session_and_all(client, inspection_id, plan_id, isolated_data):
    other = client.post("/api/inspect", json={"url": "https://example.com/other"}).json()["inspection_id"]
    write_log(isolated_data, [
        record(session="old", inspection_id=inspection_id, response_time_s=8.0),  # earlier session, this page
        record(session=storage.SESSION_ID, plan_id=plan_id, purpose="code_generate", response_time_s=4.0),
        record(session=storage.SESSION_ID, inspection_id=other, response_time_s=2.0),
        {"broken": True},
        "not a dict",
    ])
    (isolated_data / "model_calls.jsonl").open("a").write("not json\n")
    r = client.get("/api/usage", params={"inspection_id": inspection_id}).json()
    assert r["page"]["calls"] == 2 and r["page"]["avg_response_time_s"] == 6.0
    assert r["session"]["calls"] == 2 and r["session"]["avg_response_time_s"] == 3.0
    assert r["all"]["calls"] == 4  # {"broken": True} is a record with no time
    assert [c["purpose"] for c in r["calls"]] == ["code_generate", "summarize"]  # newest first
    assert r["browser"]["inspections"] == {"count": 1, "avg_scan_s": 1.0}
    assert r["session_id"] == storage.SESSION_ID

    assert client.get("/api/usage").json()["page"] is None
    assert "points" not in client.get("/api/usage").json()
    points = client.get("/api/usage", params={"points": "true"}).json()["points"]
    assert [p["response_time_s"] for p in points] == [8.0, 4.0, 2.0]  # the broken record has no time
    assert set(points[0]) == {"time", "purpose", "prompt_tokens", "output_tokens", "response_time_s"}
    assert client.get("/api/usage", params={"inspection_id": "nope"}).status_code == 404


def test_page_includes_rescans_and_runs(client, inspection_id, plan_id, isolated_data):
    rescan_id = client.post("/api/inspect", json={"url": "https://example.com/login"}).json()["inspection_id"]
    rescan = db.create_rescan(plan_id, inspection_id, rescan_id, {"elements": []})
    save(client, plan_id, "page_object", "class P: pass")
    save(client, plan_id, "tests", "def test_a(): pass")
    run = db.create_run(plan_id, 1, 1)["id"]
    db.add_run_result(run, "test_a", "passed", duration_s=2.0)
    db.add_run_result(run, "test_b", "failed", duration_s=4.0)
    db.finish_run(run, "finished", duration_s=9.0)
    write_log(isolated_data, [record(inspection_id=rescan_id, response_time_s=1.0)])

    r = usage.report(inspection_id)
    assert r["page"]["calls"] == 1
    assert r["browser"]["inspections"]["count"] == 2
    assert r["browser"]["runs"] == {"count": 1, "avg_run_s": 9.0, "tests": 2, "avg_test_s": 3.0}
    # a rescan opened on its own counts as the page it rescanned
    assert usage.page_scope(rescan_id) == usage.page_scope(inspection_id)
    assert rescan


# ---------- version history: diff and restore ----------

def save(client, plan_id, kind, content):
    return client.post(f"/api/plans/{plan_id}/versions", json={"kind": kind, "content": content}).json()


def plan_content(*cases):
    return json.dumps({"goal": "g", "requirements": "", "clarifications": [], "cases": list(cases)}, indent=2)


def stored_case(check="visible", value=""):
    c = case(check=check)
    c["id"] = "TC1"
    c["expected"][0]["value"] = value
    return c


def test_plan_diff_says_what_changes_for_the_tests(client, plan_id):
    save(client, plan_id, "plan", plan_content(stored_case()))
    save(client, plan_id, "plan", plan_content(stored_case(check="element_value", value="x")))
    r = client.get(f"/api/plans/{plan_id}/diff", params={"kind": "plan", "a": 1, "b": 2}).json()
    assert '-          "check": "visible"' in r["diff"]
    assert r["changes"] and r["changes"][0]["case"] == "TC1"
    same = client.get(f"/api/plans/{plan_id}/diff", params={"kind": "plan", "a": 2, "b": 2}).json()
    assert same["diff"] == "" and same["changes"] == []
    code = client.get(f"/api/plans/{plan_id}/diff", params={"kind": "tests", "a": 1, "b": 1})
    assert code.status_code == 404  # no tests versions yet


def test_restoring_a_plan_makes_a_draft_that_needs_approval(client, plan_id):
    save(client, plan_id, "plan", plan_content(stored_case()))
    assert client.post(f"/api/plans/{plan_id}/approve", json={"version": 1}).status_code == 200
    save(client, plan_id, "plan", plan_content(stored_case(), {**stored_case(), "id": "TC2"}))
    restored = client.post(f"/api/plans/{plan_id}/versions/plan/1/restore").json()
    assert restored["version"] == 3 and restored["source"] == "restore"
    assert restored["note"] == "Restored from version 1" and "summary" in restored
    plan = client.get(f"/api/plans/{plan_id}").json()
    assert plan["status"] == "draft" and plan["approved_version"] == 1
    versions = client.get(f"/api/plans/{plan_id}/versions", params={"kind": "plan"}).json()
    assert [v["source"] for v in versions] == ["tester", "tester", "restore"]
    assert "runs" not in versions[0]


def test_code_versions_list_the_runs_that_used_them(client, plan_id):
    save(client, plan_id, "page_object", "class P: pass")
    save(client, plan_id, "tests", "def test_a(): pass")
    save(client, plan_id, "tests", "def test_b(): pass")
    first, second = db.create_run(plan_id, 1, 1)["id"], db.create_run(plan_id, 1, 2)["id"]
    tests = client.get(f"/api/plans/{plan_id}/versions", params={"kind": "tests"}).json()
    assert [v["runs"] for v in tests] == [[first], [second]]
    page = client.get(f"/api/plans/{plan_id}/versions", params={"kind": "page_object"}).json()
    assert page[0]["runs"] == [first, second]

    restored = client.post(f"/api/plans/{plan_id}/versions/tests/1/restore").json()
    assert restored["version"] == 3 and restored["content"] == "def test_a(): pass"
    assert "ready" in restored["code"]  # restored code is checked again


def test_code_stays_fresh_when_a_restored_plan_with_the_same_cases_is_approved(client, plan_id):
    save(client, plan_id, "plan", plan_content(stored_case()))
    client.post(f"/api/plans/{plan_id}/approve", json={"version": 1})
    db.save_version(plan_id, "page_object", "class P: pass", source="generator", plan_version=1)
    db.save_version(plan_id, "tests", "def test_a(): pass", source="model", plan_version=1)

    save(client, plan_id, "plan", plan_content(stored_case(check="element_value", value="x")))  # v2
    client.post(f"/api/plans/{plan_id}/versions/plan/1/restore")  # v3 = v1's cases
    assert client.get(f"/api/plans/{plan_id}").json()["code"]["stale"] is True  # a draft
    r = client.post(f"/api/plans/{plan_id}/approve", json={"version": 3, "acknowledge_changes": True})
    assert r.status_code == 200
    assert client.get(f"/api/plans/{plan_id}").json()["code"]["stale"] is False

    client.post(f"/api/plans/{plan_id}/versions/plan/2/restore")  # v4 = v2's cases, which differ
    client.post(f"/api/plans/{plan_id}/approve", json={"version": 4, "acknowledge_changes": True})
    assert client.get(f"/api/plans/{plan_id}").json()["code"]["stale"] is True
