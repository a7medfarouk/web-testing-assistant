"""pytest setup the runner writes into every run folder as conftest.py (Phase 2, Step 4).

The generated tests never see this file and can't change it. It owns the browser:

- the `page` fixture (same name as pytest-playwright's, so the tests also run by hand
  with `pytest --headed`), visible or headless as the runner is configured;
- the network rule: a page navigation to another host than the approved target is
  blocked; other hosts the page loads scripts, styles or images from are only recorded;
- a full-page screenshot when a test fails;
- results.json: per test outcome, time, error message and failing line, plus the
  network evidence.

Settings come from run_settings.json, written by the runner next to this file.
"""
import json
import time
from pathlib import Path
from urllib.parse import urlparse

import pytest
from playwright.sync_api import expect, sync_playwright

HERE = Path(__file__).resolve().parent
SETTINGS = json.loads((HERE / "run_settings.json").read_text(encoding="utf-8"))
TARGET_HOST = (urlparse(SETTINGS["target_url"]).hostname or "").lower()
SHOTS = HERE / "screenshots"

results = {}  # nodeid -> result
network = {"blocked": [], "other_hosts": set()}
_browser_version = None


def _host(url):
    return (urlparse(url).hostname or "").lower()


@pytest.fixture(scope="session")
def browser():
    global _browser_version
    with sync_playwright() as playwright:
        launched = playwright.chromium.launch(headless=SETTINGS["headless"],
                                              slow_mo=SETTINGS.get("slow_mo_ms") or 0)
        _browser_version = launched.version
        yield launched
        launched.close()


def _route(route):
    """Block navigations away from the target host; let the page load its own resources."""
    request = route.request
    host = _host(request.url)
    if not host or host == TARGET_HOST:
        route.continue_()
        return
    if request.is_navigation_request():
        if len(network["blocked"]) < 50:
            network["blocked"].append(request.url[:300])
        route.abort("blockedbyclient")
        return
    network["other_hosts"].add(host)
    route.continue_()


@pytest.fixture
def page(browser):
    context = browser.new_context(viewport={"width": 1280, "height": 800})
    context.route("**/*", _route)
    context.set_default_timeout(SETTINGS["action_timeout_ms"])
    expect.set_options(timeout=SETTINGS["expect_timeout_ms"])
    opened = context.new_page()
    yield opened
    context.close()


def _failing_line(excinfo, test_file):
    """Line in the test file where the failure happened (the deepest frame in that file)."""
    line = None
    for entry in excinfo.traceback:
        if Path(str(entry.path)).name == test_file:
            line = entry.lineno + 1
    return line


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    report = (yield).get_result()
    name = item.name
    found = results.setdefault(item.nodeid, {
        "test_name": name, "nodeid": item.nodeid, "outcome": "passed", "duration_s": 0.0,
        "message": None, "line": None, "screenshot": None,
    })
    found["duration_s"] = round(found["duration_s"] + report.duration, 3)
    if report.skipped:
        found["outcome"] = "skipped"
    elif report.failed:
        # A failure in the test body is "failed"; in setup or teardown it is "error".
        if found["outcome"] == "passed":
            found["outcome"] = "failed" if report.when == "call" else "error"
        if found["message"] is None and call.excinfo is not None:
            found["message"] = call.excinfo.exconly()[:4000]
            found["line"] = _failing_line(call.excinfo, Path(str(item.path)).name)
        opened = item.funcargs.get("page") if hasattr(item, "funcargs") else None
        if opened is not None and found["screenshot"] is None and report.when == "call":
            SHOTS.mkdir(exist_ok=True)
            path = SHOTS / f"{name}.png"
            try:
                opened.screenshot(path=str(path), full_page=True, timeout=10000)
                found["screenshot"] = path.name
            except Exception as err:  # the page may be gone; the result still counts
                found["message"] = (found["message"] or "") + f"\n(No screenshot: {err})"


def pytest_sessionstart(session):
    session.config._run_started = time.monotonic()


def pytest_sessionfinish(session, exitstatus):
    out = {
        "results": list(results.values()),
        "network": {"blocked": network["blocked"], "other_hosts": sorted(network["other_hosts"])},
        "browser": f"chromium {_browser_version}" if _browser_version else None,
        "duration_s": round(time.monotonic() - session.config._run_started, 2),
    }
    (HERE / "results.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
