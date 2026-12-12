"""Tests for runner/executor.py.

The first group checks the pieces without a browser. The second runs real, headless
pytest-playwright runs against a tiny local web page (no internet needed); it is skipped
when Playwright's Chromium isn't installed.
"""
import http.server
import os
import threading
from pathlib import Path

import pytest

from runner import executor as tr

# ---------- without a browser ----------


@pytest.mark.parametrize("url, host", [
    ("https://webdriveruniversity.com/Login-Portal/index.html", "webdriveruniversity.com"),
    ("http://127.0.0.1:8123/x", "127.0.0.1"),
    ("http://LOCALHOST:3000", "localhost"),
])
def test_target_host(url, host):
    assert tr.target_host(url) == host


@pytest.mark.parametrize("url", ["file:///etc/passwd", "javascript:alert(1)", "https://", ""])
def test_bad_targets_are_refused(url):
    with pytest.raises(ValueError):
        tr.target_host(url)


def test_environment_keeps_no_secrets(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENAI_API_KEY", "secret")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "secret")
    env = tr.run_environment(tmp_path)
    assert "OPENAI_API_KEY" not in env and "AWS_SECRET_ACCESS_KEY" not in env
    assert env["HOME"] == str(tmp_path) and env["TMPDIR"] == str(tmp_path)
    assert env["PLAYWRIGHT_BROWSERS_PATH"]


@pytest.mark.parametrize("module, selected, text", [
    ("../evil", None, "module name"),
    ("conftest", None, "module name"),
    ("test_page", None, "module name"),
    ("login_page", ["test_a; rm -rf /"], "isn't a test name"),
    ("login_page", ["helper"], "isn't a test name"),
    ("login_page", [], "at least one"),
])
def test_bad_run_input_is_refused(module, selected, text):
    with pytest.raises(ValueError, match=text):
        tr.run_tests("", module, "", "https://example.com", selected=selected)


REPORT = """<?xml version="1.0" encoding="utf-8"?><testsuites><testsuite name="pytest">
<testcase classname="test_generated" name="test_tc1_ok[chromium]" time="1.234"/>
<testcase classname="test_generated" name="test_tc2_bad[chromium]" time="0.5">
<failure message="AssertionError: expected 'a'">E   AssertionError: expected 'a'
E   Actual value: b</failure></testcase>
<testcase classname="test_generated" name="test_tc3_skip[chromium]" time="0"><skipped message="x"/></testcase>
</testsuite></testsuites>"""


def test_parse_report_and_artifacts(tmp_path):
    (tmp_path / "report.xml").write_text(REPORT)
    folder = tmp_path / "out" / "test-generated-py-test-tc2-bad-chromium"
    folder.mkdir(parents=True)
    (folder / "test-failed-1.png").write_bytes(b"png")
    (folder / "video.webm").write_bytes(b"webm")
    results = tr.parse_report(tmp_path / "report.xml", tmp_path / "out")
    assert [(r["test_name"], r["outcome"], r["duration_s"]) for r in results] == [
        ("test_tc1_ok", "passed", 1.23), ("test_tc2_bad", "failed", 0.5), ("test_tc3_skip", "skipped", 0.0)]
    bad = results[1]
    assert bad["message"] == "AssertionError: expected 'a'" and "Actual value: b" in bad["details"]
    assert bad["screenshot"] == "cG5n" and bad["video"] == "d2VibQ=="  # base64 of the files
    assert results[0]["screenshot"] is None


# ---------- real runs (headless Chromium, local page) ----------

def _chromium_installed():
    path = Path(tr._browsers_path())
    return path.is_dir() and any(p.name.startswith("chromium") for p in path.iterdir())


browser = pytest.mark.skipif(not _chromium_installed(), reason="Playwright's Chromium isn't installed")

PAGE = b"""<!doctype html><title>Practice Login</title>
<input placeholder="Username"><button onclick="alert('validation failed')">Login</button>"""

PAGE_OBJECT = '''from playwright.sync_api import Page


class PracticePage:
    URL = "{url}"

    def __init__(self, page: Page):
        self.page = page
        self.alerts = []
        page.on("dialog", self._on_dialog)
        self.username_input = page.get_by_placeholder("Username", exact=True)
        self.login_button = page.get_by_role("button", name="Login", exact=True)
        self.body = page.locator("body")

    def open(self):
        self.page.goto(self.URL)

    def fill_username_input(self, value: str):
        self.username_input.fill(value)

    def click_login_button(self):
        self.login_button.click()

    def wait_for_alert(self, timeout_ms: int = 5000) -> str:
        waited = 0
        while not self.alerts and waited < timeout_ms:
            self.page.wait_for_timeout(100)
            waited += 100
        assert self.alerts, "No browser alert appeared"
        return self.alerts.pop(0)

    def _on_dialog(self, dialog):
        self.alerts.append(dialog.message)
        dialog.accept()
'''

TESTS = '''import re

from playwright.sync_api import expect

from practice_page import PracticePage


def test_tc1_alert(page):
    po = PracticePage(page)
    po.open()
    po.fill_username_input("me")
    po.click_login_button()
    assert "validation failed" in po.wait_for_alert()
    expect(po.username_input).to_have_value("me")


def test_tc2_wrong_title(page):
    po = PracticePage(page)
    po.open()
    expect(po.page).to_have_title(re.compile(re.escape("Nope")))


def test_tc3_leaves_the_target(page):
    po = PracticePage(page)
    po.open()
    po.page.goto("{other}")
'''


@pytest.fixture(scope="module")
def site():
    """A local page on 127.0.0.1; 'localhost' on the same port counts as another host."""
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(PAGE)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    yield {"url": f"http://127.0.0.1:{port}/", "other": f"http://localhost:{port}/"}
    server.shutdown()


def run(site, **kwargs):
    return tr.run_tests(PAGE_OBJECT.format(url=site["url"]), "practice_page",
                        TESTS.format(other=site["other"]), site["url"], **kwargs)


@browser
def test_real_run_pass_fail_and_blocked_navigation(site):
    result = run(site)
    outcomes = {r["test_name"]: r for r in result["results"]}
    assert result["error"] is None and result["target"] == "127.0.0.1"
    assert outcomes["test_tc1_alert"]["outcome"] == "passed"
    wrong = outcomes["test_tc2_wrong_title"]
    assert wrong["outcome"] == "failed" and "Practice Login" in wrong["details"]
    left = outcomes["test_tc3_leaves_the_target"]
    assert left["outcome"] == "failed" and "ERR_BLOCKED_BY_CLIENT" in left["message"]
    assert result["blocked"] == [site["other"]]
    for r in result["results"]:  # every test leaves a screenshot and a video
        assert r["screenshot"] and r["video"]
    assert not list(Path(os.environ.get("TMPDIR", "/tmp")).glob("wta-run-*"))  # folder removed


@browser
def test_real_run_selected_tests_only(site):
    result = run(site, selected=["test_tc1_alert"])
    assert [(r["test_name"], r["outcome"]) for r in result["results"]] == [("test_tc1_alert", "passed")]


@browser
def test_a_run_that_takes_too_long_is_stopped(site):
    slow = "import time\n\ndef test_slow(page):\n    time.sleep(60)\n"
    result = tr.run_tests("class P:\n    pass\n", "p_page", slow, site["url"], timeout_s=5)
    assert "longer than 5 s" in result["error"] and result["duration_s"] < 30


@browser
def test_broken_test_file_is_a_run_error(site):
    result = tr.run_tests("class P:\n    pass\n", "p_page", "def test_x(:\n", site["url"])
    assert result["error"] and "couldn't load" in result["error"]
