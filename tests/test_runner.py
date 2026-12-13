"""Step 4 runner tests: real pytest subprocesses, but tests that don't open a browser."""
import importlib.util
import json
import shutil

import pytest
from fastapi.testclient import TestClient

from runner import executor, server
from runner.executor import RunRequestError, run_tests

PAGE_OBJECT = "class DemoPage:\n    URL = 'https://example.com/'\n"
TESTS = '''from demo_page import DemoPage


def test_tc1_passes():
    assert DemoPage.URL.startswith("https")


def test_tc2_fails():
    value = 1
    assert value == 2, "value should be 2"
'''


def run(tests=TESTS, names=None, **options):
    return run_tests("demo_page", PAGE_OBJECT, tests, "https://example.com/", names, **options)


def test_results_per_test_with_message_and_line():
    result = run()
    assert result["status"] == "finished" and result["exit_code"] == 1 and result["message"] is None
    by_name = {r["test_name"]: r for r in result["results"]}
    assert by_name["test_tc1_passes"]["outcome"] == "passed"
    failed = by_name["test_tc2_fails"]
    assert failed["outcome"] == "failed" and failed["line"] == 10
    assert "value should be 2" in failed["message"] and failed["screenshot_png"] is None
    assert failed["nodeid"] == "test_demo.py::test_tc2_fails"
    assert result["network"] == {"blocked": [], "other_hosts": []}
    assert result["duration_s"] > 0


def test_only_the_chosen_tests_run():
    result = run(names=["test_tc1_passes"])
    assert [(r["test_name"], r["outcome"]) for r in result["results"]] == [("test_tc1_passes", "passed")]
    assert result["exit_code"] == 0


def test_a_missing_test_or_broken_file_is_a_run_error():
    missing = run(names=["test_nope"])
    assert missing["status"] == "error" and "may not exist" in missing["message"]
    broken = run(tests="import not_a_module_here\n")
    assert broken["status"] == "error" and "not_a_module_here" in broken["message"]


def test_a_run_that_takes_too_long_is_stopped():
    slow = "import time\n\n\ndef test_tc1_slow():\n    time.sleep(30)\n"
    result = run(tests=slow, timeout_s=3)
    assert result["status"] == "error" and "longer than 3 s" in result["message"]


def test_the_test_process_gets_only_allowed_environment(monkeypatch):
    monkeypatch.setenv("SECRET_TOKEN", "do-not-leak")
    monkeypatch.setenv("PYTHONPATH", "/somewhere/else")
    tests = ('import os, sys\n\n\ndef test_tc1_env():\n'
             '    assert "SECRET_TOKEN" not in os.environ\n'
             '    assert os.environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] == "1"\n'
             '    assert "/somewhere/else" not in sys.path\n')
    result = run(tests=tests)
    assert [r["outcome"] for r in result["results"]] == ["passed"], result["output"]


def test_the_run_folder_is_deleted(monkeypatch, tmp_path):
    folder = tmp_path / "run"
    monkeypatch.setattr(executor.tempfile, "mkdtemp", lambda prefix: (folder.mkdir(), str(folder))[1])
    run()
    assert not folder.exists()


@pytest.mark.parametrize("module, names", [
    ("Demo-Page", None), ("conftest", None), ("test_demo", None), ("../evil", None),
    ("demo_page", ["test_x; rm -rf /"]), ("demo_page", ["not_a_test"]),
])
def test_bad_names_are_refused(module, names):
    with pytest.raises(RunRequestError):
        run_tests(module, PAGE_OBJECT, TESTS, "https://example.com/", names)


def test_bad_target_and_empty_code_are_refused():
    with pytest.raises(RunRequestError):
        run_tests("demo_page", PAGE_OBJECT, TESTS, "file:///etc/passwd")
    with pytest.raises(RunRequestError):
        run_tests("demo_page", "", TESTS, "https://example.com/")


def test_command_has_fixed_arguments_and_no_shell(tmp_path):
    cmd = executor.command(tmp_path, "test_demo.py", ["test_tc1_passes"])
    assert cmd[1:4] == ["-I", "-B", "-X"] and "-p" in cmd and "no:cacheprovider" in cmd
    assert cmd[-1] == "test_demo.py::test_tc1_passes"
    assert executor.tests_file_name("login_portal_page") == "test_login_portal.py"


# ---------- the network rule in the runner's conftest ----------

class FakeRequest:
    def __init__(self, url, navigation):
        self.url = url
        self._navigation = navigation

    def is_navigation_request(self):
        return self._navigation


class FakeRoute:
    def __init__(self, url, navigation=False):
        self.request = FakeRequest(url, navigation)
        self.done = None

    def continue_(self):
        self.done = "continue"

    def abort(self, reason):
        self.done = "abort:" + reason


@pytest.fixture
def run_conftest(tmp_path):
    shutil.copyfile(executor.CONFTEST, tmp_path / "conftest.py")
    (tmp_path / "run_settings.json").write_text(json.dumps({
        "target_url": "https://Example.com/login", "headless": True, "slow_mo_ms": 0,
        "action_timeout_ms": 1000, "expect_timeout_ms": 1000}))
    spec = importlib.util.spec_from_file_location("wta_run_conftest", tmp_path / "conftest.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_navigations_to_other_hosts_are_blocked(run_conftest):
    routes = {
        "same page": FakeRoute("https://example.com/next", navigation=True),
        "other site": FakeRoute("https://evil.test/steal", navigation=True),
        "cdn script": FakeRoute("https://cdn.example.net/app.js"),
        "own image": FakeRoute("https://example.com/logo.png"),
    }
    for route in routes.values():
        run_conftest._route(route)
    assert routes["same page"].done == "continue" and routes["own image"].done == "continue"
    assert routes["other site"].done == "abort:blockedbyclient"
    assert routes["cdn script"].done == "continue"
    assert run_conftest.network["blocked"] == ["https://evil.test/steal"]
    assert run_conftest.network["other_hosts"] == {"cdn.example.net"}


# ---------- runner API ----------

def test_run_endpoint_checks_names_and_runs_one_at_a_time(monkeypatch):
    client = TestClient(server.app)
    bad = client.post("/run", json={"module": "Bad Name", "page_object": PAGE_OBJECT, "tests": TESTS,
                                    "target_url": "https://example.com/"})
    assert bad.status_code == 400

    monkeypatch.setattr(server, "run_tests", lambda *a, **k: {"status": "finished", "results": []})
    good = {"module": "demo_page", "page_object": PAGE_OBJECT, "tests": TESTS,
            "target_url": "https://example.com/"}
    body = client.post("/run", json=good).json()
    assert body["status"] == "finished" and body["headless"] == server.HEADLESS

    assert server._run_lock.acquire(blocking=False)
    try:
        busy = client.post("/run", json=good)
        assert busy.status_code == 409 and "still going" in busy.json()["detail"]
    finally:
        server._run_lock.release()
