"""Running approved tests (Phase 2, Step 4). Only the runner process calls this.

The backend sends code that already passed its checks (backend/code_check.py), and only
after the tester approved the run (gate G2). Here the code runs as it was approved:

- every run gets a new temporary folder with exactly four files: the page object as
  <module>.py, the tests, the runner's own conftest.py (browser, network rule,
  screenshots, results) and pytest.ini. The folder is deleted afterwards;
- pytest runs in a subprocess with fixed arguments, never through a shell, with a small
  allowlist of environment variables, plugin autoloading off, and an overall timeout;
- a selection of tests is passed as pytest node ids, checked against a strict pattern.
"""
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlparse

CONFTEST = Path(__file__).with_name("run_conftest.py")
MODULE_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,60}$")
TEST_NAME_PATTERN = re.compile(r"^test_[A-Za-z0-9_]{1,100}$")
MAX_SOURCE_BYTES = 200_000
OUTPUT_TAIL = 6000

# Only what Python, Playwright and Chromium need to start. Everything else (tokens, keys,
# the backend's settings) stays out of the test process.
ENV_ALLOWLIST = (
    "PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE",
    "LOCALAPPDATA", "APPDATA", "PLAYWRIGHT_BROWSERS_PATH", "DISPLAY", "WAYLAND_DISPLAY",
    "XAUTHORITY", "XDG_RUNTIME_DIR", "LANG", "LC_ALL",
)


class RunRequestError(ValueError):
    """The run request itself is wrong (bad names, too large, bad URL)."""


def tests_file_name(module):
    """'login_portal_page' -> 'test_login_portal.py' (the name the Code tab shows too)."""
    return "test_" + (module.removesuffix("_page") or "page") + ".py"


def _validate(module, page_object, tests, target_url, test_names):
    if not MODULE_PATTERN.match(module or "") or module == "conftest" or module.startswith("test_"):
        raise RunRequestError(f"Not a valid page object module name: {module!r}.")
    for label, source in (("page object", page_object), ("tests", tests)):
        if not source or len(source.encode("utf-8")) > MAX_SOURCE_BYTES:
            raise RunRequestError(f"The {label} is empty or larger than {MAX_SOURCE_BYTES} bytes.")
    parsed = urlparse(target_url or "")
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise RunRequestError("The target URL must be an http(s) URL.")
    for name in test_names or []:
        if not TEST_NAME_PATTERN.match(name):
            raise RunRequestError(f"Not a valid test name: {name!r}.")


def _environment():
    env = {key: os.environ[key] for key in ENV_ALLOWLIST if key in os.environ}
    env.update({
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",  # only our conftest, no installed plugins
    })
    return env


def command(folder, tests_file, test_names):
    """The pytest command: fixed arguments plus node ids. No shell is involved."""
    targets = [f"{tests_file}::{name}" for name in test_names] if test_names else [tests_file]
    return [
        # -I: ignore PYTHON* variables and the user's site folder; -B: no .pyc files.
        sys.executable, "-I", "-B", "-X", "utf8", "-m", "pytest",
        "-c", str(folder / "pytest.ini"), "--rootdir", str(folder),
        "-p", "no:cacheprovider", "-q", "--color=no",
        *targets,
    ]


def run_tests(module, page_object, tests, target_url, test_names=None, *, headless=False,
              slow_mo_ms=0, timeout_s=180, action_timeout_ms=10_000, expect_timeout_ms=5_000):
    """Run the approved code once. Returns a dict the backend stores:

    status: "finished" (pytest ran; tests may have failed) or "error" (nothing usable ran),
    results: [{test_name, nodeid, outcome, duration_s, message, line, screenshot_png}],
    network: {blocked: [urls], other_hosts: [hosts]}, duration_s, browser, exit_code,
    output (end of pytest's output), message (why the run is an error).
    """
    _validate(module, page_object, tests, target_url, test_names)
    tests_file = tests_file_name(module)
    folder = Path(tempfile.mkdtemp(prefix="wta-run-"))
    started = time.monotonic()
    try:
        (folder / f"{module}.py").write_text(page_object, encoding="utf-8")
        (folder / tests_file).write_text(tests, encoding="utf-8")
        shutil.copyfile(CONFTEST, folder / "conftest.py")
        (folder / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
        (folder / "run_settings.json").write_text(json.dumps({
            "target_url": target_url, "headless": headless, "slow_mo_ms": slow_mo_ms,
            "action_timeout_ms": action_timeout_ms, "expect_timeout_ms": expect_timeout_ms,
        }), encoding="utf-8")

        try:
            done = subprocess.run(
                command(folder, tests_file, test_names), cwd=folder, env=_environment(),
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=timeout_s, shell=False,
            )
        except subprocess.TimeoutExpired as err:
            output = err.stdout or ""
            if isinstance(output, bytes):
                output = output.decode("utf-8", errors="replace")
            return _error(f"The run took longer than {timeout_s} s and was stopped.",
                          started, output, collected=_read_results(folder))
        output = (done.stdout or "") + (done.stderr or "")
        collected = _read_results(folder)
        if collected is None or (not collected["results"] and done.returncode != 0):
            return _error(_explain(done.returncode, output), started, output,
                          exit_code=done.returncode, collected=collected)
        return {
            "status": "finished",
            "exit_code": done.returncode,
            "duration_s": round(time.monotonic() - started, 2),
            "results": collected["results"],
            "network": collected["network"],
            "browser": collected["browser"],
            "output": output[-OUTPUT_TAIL:],
            "message": None,
        }
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _read_results(folder):
    """results.json from the conftest, with screenshots inlined as base64, or None."""
    path = folder / "results.json"
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    for result in data["results"]:
        name = result.pop("screenshot", None)
        shot = folder / "screenshots" / name if name else None
        result["screenshot_png"] = (base64.b64encode(shot.read_bytes()).decode()
                                    if shot and shot.is_file() else None)
    return data


def _explain(exit_code, output):
    """A short reason when pytest ran no test (exit codes from pytest's ExitCode)."""
    reasons = {
        2: "pytest was interrupted or could not load the tests (for example an import error).",
        3: "pytest hit an internal error.",
        4: "pytest was called wrongly (a selected test may not exist).",
        5: "No tests were collected.",
    }
    lines = [l.strip() for l in output.strip().splitlines() if l.strip()]
    # pytest marks the error itself with "E   ..."; otherwise its last line says what happened.
    detail = next((l[1:].strip() for l in lines if l.startswith("E ")), lines[-1] if lines else "")
    return reasons.get(exit_code, f"pytest stopped with exit code {exit_code}.") + (f" {detail}" if detail else "")


def _error(message, started, output, exit_code=None, collected=None):
    return {
        "status": "error",
        "exit_code": exit_code,
        "duration_s": round(time.monotonic() - started, 2),
        "results": (collected or {}).get("results", []),
        "network": (collected or {}).get("network", {"blocked": [], "other_hosts": []}),
        "browser": (collected or {}).get("browser"),
        "output": (output or "")[-OUTPUT_TAIL:],
        "message": message,
    }
