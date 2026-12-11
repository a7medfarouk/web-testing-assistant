"""Tests for the backend API. The runner and Ollama are replaced by fakes."""
import base64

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
    assert r.json()["content"].startswith("{\n  \"cases\"")  # stored as readable JSON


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
