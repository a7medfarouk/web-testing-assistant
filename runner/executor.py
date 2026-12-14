"""Runs approved, generated tests (Phase 2, Step 4). Only the runner does this.

Each run is isolated:

- a fresh temporary folder, deleted afterwards; the code is written only there;
- pytest runs in a separate process (`python -I`), headless, with a minimal environment
  (no inherited secrets; HOME and the temp folders point at the run folder);
- a runner-owned conftest.py blocks page loads to any host except the approved target
  and sets default timeouts;
- the whole process group is killed after `timeout_s`.

The backend has already checked the code (backend/code_check.py): only allowed imports,
no exec/eval/open, tests use only the page object. This module limits what the run can
reach even so.
"""
import base64
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from time import perf_counter
from urllib.parse import urlsplit

TESTS_FILE = "test_generated.py"
MAX_TIMEOUT_S = 300
MESSAGE_LIMIT = 600
DETAILS_LIMIT = 8000
OUTPUT_LIMIT = 4000

NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,80}")

# Files an upload step can send, written into every run folder (the tests run there, so
# set_input_files("sample.txt") finds them). The only files a test can upload: the code
# checks allow no other name. Keep in step with backend/plan_design.py UPLOAD_FILES.
SAMPLE_FILES = {
    "sample.txt": b"Sample upload from the Web Testing Assistant.\n",
    # 1x1 transparent PNG
    "sample.png": base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNgYGD4DwABBAEAwS2OUAAAAABJRU5ErkJggg=="),
    # smallest valid one-page PDF
    "sample.pdf": (b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
                   b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
                   b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>endobj\n"
                   b"trailer<</Root 1 0 R>>\n%%EOF\n"),
}
HOST = re.compile(r"[a-z0-9.-]{1,253}|\[[0-9a-f:.]+\]")

# The conftest.py written into every run folder. {host} is the approved target's host.
CONFTEST = '''"""Written by the runner for this run only. Not part of the generated code."""
import json
import os
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect

ALLOWED_HOST = {host!r}
BLOCKED_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "blocked.jsonl")


def _allowed(url):
    parts = urlsplit(url)
    if parts.scheme in ("about", "data", "blob"):
        return True
    host = (parts.hostname or "").lower()
    return host == ALLOWED_HOST or host.endswith("." + ALLOWED_HOST)


def pytest_configure(config):
    # an expected result without its own wait (timeout_s) waits this long:
    # backend/plan_design.py DEFAULT_TIMEOUT_S
    expect.set_options(timeout=5_000)


@pytest.fixture(autouse=True)
def _limit_to_target(context):
    """Page loads (top level and frames) may only go to the approved target host."""
    def handle(route):
        request = route.request
        if request.is_navigation_request() and not _allowed(request.url):
            with open(BLOCKED_LOG, "a", encoding="utf-8") as log:
                log.write(json.dumps(request.url) + "\\n")
            route.abort("blockedbyclient")
        else:
            route.continue_()
    context.route("**/*", handle)
    context.set_default_timeout(10_000)
    yield
'''


def target_host(url):
    """The host a run is limited to, from the page object's URL."""
    parts = urlsplit(url or "")
    host = (parts.hostname or "").lower()
    if parts.scheme not in ("http", "https") or not host or not HOST.fullmatch(host):
        raise ValueError("The target URL must be an http(s) address with a host.")
    return host


def _browsers_path():
    """Where Playwright's browsers are, worked out before HOME is changed for the run."""
    if os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
        return os.environ["PLAYWRIGHT_BROWSERS_PATH"]
    home = Path.home()
    if sys.platform == "darwin":
        return str(home / "Library" / "Caches" / "ms-playwright")
    if sys.platform.startswith("win"):
        return str(Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local")) / "ms-playwright")
    return str(home / ".cache" / "ms-playwright")


def run_environment(folder):
    """A minimal environment: nothing secret is inherited, home and temp are the run folder."""
    env = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT", "WINDIR", "PATHEXT", "LANG")
           if key in os.environ}
    for key in ("HOME", "USERPROFILE", "TMPDIR", "TEMP", "TMP"):
        env[key] = str(folder)
    env["PLAYWRIGHT_BROWSERS_PATH"] = _browsers_path()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONUTF8"] = "1"
    return env


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _artifacts(output, test_name):
    """(screenshot, video) for one test, base64, or None. pytest-playwright names the folder
    after the test's node id, e.g. test-generated-py-test-tc1-login-chromium."""
    folder = output / f"{_slug(TESTS_FILE)}-{_slug(test_name)}-chromium"
    shots = sorted(folder.glob("test-*.png")) if folder.is_dir() else []
    videos = sorted(folder.glob("*.webm")) if folder.is_dir() else []
    encode = lambda path: base64.b64encode(path.read_bytes()).decode() if path else None
    return encode(shots[-1] if shots else None), encode(videos[-1] if videos else None)


def _tail(text, limit):
    text = (text or "").strip()
    return text if len(text) <= limit else "...\n" + text[-limit:]


def _cut(text, limit):
    text = (text or "").strip()
    return text if len(text) <= limit else text[:limit] + f"\n... ({len(text) - limit} more characters)"


def parse_report(report, output):
    """Per-test results from pytest's JUnit XML report."""
    results = []
    for case in ET.parse(report).getroot().iter("testcase"):
        name = re.sub(r"\[chromium\]$", "", case.get("name", ""))
        outcome, message, details = "passed", None, None
        for tag, value in (("failure", "failed"), ("error", "error"), ("skipped", "skipped")):
            node = case.find(tag)
            if node is not None:
                outcome = value
                message = _cut(node.get("message"), MESSAGE_LIMIT)
                details = _cut(node.text, DETAILS_LIMIT)
                break
        screenshot, video = _artifacts(output, name)
        results.append({
            "test_name": name, "outcome": outcome, "duration_s": round(float(case.get("time") or 0), 2),
            "message": message, "details": details, "screenshot": screenshot, "video": video,
        })
    return results


def _kill(process):
    try:
        if sys.platform.startswith("win"):
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True)
        else:
            os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        process.kill()


def run_tests(page_object, module, tests, target_url, selected=None, timeout_s=120):
    """Run the tests headless in an isolated folder. Returns results and run details.

    selected: names of the test functions to run, or None for all.
    """
    if not NAME.fullmatch(module or "") or module.startswith("test") or module == "conftest":
        raise ValueError("The page object module name isn't a plain Python name.")
    for name in selected or []:
        if not NAME.fullmatch(name) or not name.startswith("test"):
            raise ValueError(f"'{name}' isn't a test name.")
    if selected is not None and not selected:
        raise ValueError("Select at least one test.")
    host = target_host(target_url)
    timeout_s = max(5, min(int(timeout_s), MAX_TIMEOUT_S))

    folder = Path(tempfile.mkdtemp(prefix="wta-run-"))
    try:
        (folder / f"{module}.py").write_text(page_object, encoding="utf-8")
        (folder / TESTS_FILE).write_text(tests, encoding="utf-8")
        (folder / "conftest.py").write_text(CONFTEST.format(host=host), encoding="utf-8")
        (folder / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")  # rootdir = this folder
        for name, data in SAMPLE_FILES.items():
            (folder / name).write_bytes(data)

        targets = [f"{TESTS_FILE}::{name}" for name in selected] if selected else [TESTS_FILE]
        command = [sys.executable, "-I", "-m", "pytest", "-p", "no:cacheprovider", "-q",
                   "--browser", "chromium", "--screenshot", "on", "--video", "on",
                   "--output", "out", "--junitxml", "report.xml", *targets]
        started = perf_counter()
        process = subprocess.Popen(
            command, cwd=folder, env=run_environment(folder), stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            start_new_session=not sys.platform.startswith("win"),
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )
        error = None
        try:
            output, _ = process.communicate(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            _kill(process)
            output, _ = process.communicate()
            error = f"The run took longer than {timeout_s} s and was stopped."
        duration = round(perf_counter() - started, 2)

        report = folder / "report.xml"
        results = parse_report(report, folder / "out") if report.is_file() else []
        if error is None and not results:
            error = ("No test results: pytest couldn't collect or run the tests "
                     f"(exit code {process.returncode}).")
        elif error is None and any(r["message"] == "collection failure" for r in results):
            error = "pytest couldn't load the test files; see the details of the failed entry."
        blocked_log = folder / "blocked.jsonl"
        blocked = [json.loads(line) for line in blocked_log.read_text(encoding="utf-8").splitlines()
                   ] if blocked_log.is_file() else []
        return {
            "results": results,
            "duration_s": duration,
            "error": error,
            "blocked": blocked,
            "exit_code": process.returncode,
            "output": _tail(output, OUTPUT_LIMIT) if error else None,
            "target": host,
        }
    finally:
        shutil.rmtree(folder, ignore_errors=True)
