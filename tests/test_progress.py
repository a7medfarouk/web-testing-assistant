"""Live model progress: the registry, the streamed Ollama call and the API."""
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import main, model_client, plan_design, progress


# ---------- the registry ----------

def test_nothing_is_recorded_without_an_id():
    progress.stage("Designing tests")
    progress.call_started()
    progress.chunk_received(5)
    with progress.track(None):
        progress.stage("still nothing")
    assert progress.get("none") is None


def test_track_records_stage_calls_and_chunks():
    with progress.track("abc"):
        assert progress.get("abc")["state"] == "waiting"
        progress.stage("Writing the tests")
        progress.call_started()
        assert progress.get("abc")["state"] == "reading_prompt"
        progress.chunk_received(12)
        p = progress.get("abc")
        assert (p["state"], p["stage"], p["calls"], p["chunks"]) == ("generating", "Writing the tests", 1, 12)
        progress.call_started()  # a retry or fix starts counting again
        assert (progress.get("abc")["calls"], progress.get("abc")["chunks"]) == (2, 0)
    assert progress.get("abc")["state"] == "done"


def test_done_even_when_the_call_fails():
    with pytest.raises(RuntimeError):
        with progress.track("fails"):
            raise RuntimeError("boom")
    assert progress.get("fails")["state"] == "done"


def test_overlong_ids_are_ignored():
    with progress.track("x" * 100):
        progress.stage("ignored")
    assert progress.get("x" * 100) is None


# ---------- the streamed Ollama call ----------

class FakeStream:
    def __init__(self, lines, status=200, text=""):
        self.lines, self.status_code, self.text = lines, status, text

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.text

    def iter_lines(self):
        yield from self.lines


@pytest.fixture
def ollama(monkeypatch):
    """Fake Ollama stream. Set ollama.response to a FakeStream; ollama.seen collects progress."""
    class Fake:
        response = None
        seen = []
        body = None

    def stream(method, url, json=None, timeout=None):
        Fake.body = json
        return Fake.response
    monkeypatch.setattr(model_client.httpx, "stream", stream)
    monkeypatch.setattr(model_client, "model_digest", lambda: "digest")
    monkeypatch.setattr(model_client.progress, "chunk_received",
                        lambda n: Fake.seen.append(n))
    Fake.seen = []
    return Fake


def chunk(text, done=False, **extra):
    return json.dumps({"message": {"role": "assistant", "content": text}, "done": done, **extra})


def test_streamed_reply_is_joined_with_ollamas_counts(ollama):
    ollama.response = FakeStream([chunk("{\"a\""), "", chunk(": 1}"),
                                  chunk("", done=True, prompt_eval_count=40, eval_count=2)])
    answer, usage = model_client.chat([{"role": "user", "content": "hi"}], format={"type": "object"})
    assert answer == '{"a": 1}'
    assert (usage["prompt_tokens"], usage["output_tokens"], usage["model_digest"]) == (40, 2, "digest")
    assert ollama.body["stream"] is True and ollama.body["format"] == {"type": "object"}
    assert ollama.seen == [1, 2]


def test_missing_prompt_count_stays_none(ollama):
    """Ollama leaves prompt_eval_count out when the prompt was cached: never invent a number."""
    ollama.response = FakeStream([chunk("x"), chunk("", done=True, eval_count=1)])
    _, usage = model_client.chat([])
    assert usage["prompt_tokens"] is None


@pytest.mark.parametrize("response, message", [
    (FakeStream([], status=500, text="model not found"), "Ollama error: model not found"),
    (FakeStream([json.dumps({"error": "out of memory"})]), "Ollama error: out of memory"),
    (FakeStream(["not json"]), "isn't JSON"),
    (FakeStream([chunk("half")]), "stopped before the reply was complete"),
])
def test_stream_errors_become_model_errors(ollama, response, message):
    ollama.response = response
    with pytest.raises(model_client.ModelError, match=message):
        model_client.chat([])


def test_unreachable_ollama(monkeypatch):
    def stream(*args, **kwargs):
        raise httpx.ConnectError("refused")
    monkeypatch.setattr(model_client.httpx, "stream", stream)
    with pytest.raises(model_client.ModelError, match="not reachable"):
        model_client.chat([])


# ---------- the API ----------

INSPECTION = {"url": "https://example.com/", "title": "Example", "elements": [
    {"id": 1, "tag": "button", "text": "Go", "label": "", "attributes": {}, "visible": True,
     "enabled": True, "locators": [{"code": 'get_by_role("button", name="Go", exact=True)',
                                    "strategy": "role", "unique": True, "stable": True}]}]}
USAGE = {"model": "m", "model_digest": "d", "prompt_tokens": 1, "output_tokens": 1, "response_time_s": 0.1}


@pytest.fixture
def client():
    return TestClient(main.app)


def test_unknown_progress_id_is_404(client):
    assert client.get("/api/progress/nothing-here").status_code == 404


def test_plan_generation_reports_its_stage_while_the_model_runs(client, monkeypatch):
    inspection_id = main.save_inspection(dict(INSPECTION))
    plan_id = client.post("/api/plans", json={"inspection_id": inspection_id}).json()["id"]
    seen = {}

    def chat(messages, format=None, options=None):
        seen["during"] = client.get("/api/progress/call-1").json()
        return json.dumps({"questions": [], "cases": []}), dict(USAGE)
    monkeypatch.setattr(plan_design.model_client, "chat", chat)

    r = client.post(f"/api/plans/{plan_id}/generate", json={"goal": "g"}, headers={"X-Call-Id": "call-1"})
    assert r.status_code == 200
    assert seen["during"]["stage"] == "Designing tests"
    assert seen["during"]["state"] in ("waiting", "reading_prompt", "generating")
    assert client.get("/api/progress/call-1").json()["state"] == "done"


def test_requests_without_an_id_still_work(client, monkeypatch):
    inspection_id = main.save_inspection(dict(INSPECTION))
    monkeypatch.setattr(main, "ask_model", lambda goal, page, elements: ("answer", dict(USAGE)))
    r = client.post("/api/summarize", json={"inspection_id": inspection_id})
    assert r.status_code == 200 and r.json()["answer"] == "answer"
