"""Runner API. This is the only process that controls the browser.

Start it with:  uv run uvicorn runner.server:app --port 8001
(Do not use --reload on Windows: Playwright needs to start its own browser process.)
"""
import os
import threading

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from runner.executor import RunRequestError, run_tests
from runner.inspector import inspect_page

app = FastAPI(title="Runner")

# Containers have no display, so Docker sets RUNNER_HEADLESS=true. Locally the
# default stays a visible browser window.
HEADLESS = os.environ.get("RUNNER_HEADLESS", "").lower() in ("1", "true", "yes")
# Slows every browser action down (ms), so a visible run is easy to follow in a demo.
SLOW_MO_MS = int(os.environ.get("RUNNER_SLOW_MO_MS", "0") or 0)
RUN_TIMEOUT_S = int(os.environ.get("RUNNER_RUN_TIMEOUT_S", "180") or 180)

# One test run at a time: runs share the machine's browser and screen.
_run_lock = threading.Lock()


class InspectRequest(BaseModel):
    url: str


class RunRequest(BaseModel):
    module: str  # page object module name, e.g. login_portal_page
    page_object: str
    tests: str
    target_url: str  # the page object's URL; navigations to other hosts are blocked
    test_names: list[str] | None = None  # None = every test in the file


# Plain `def` on purpose: Playwright's sync API cannot run inside `async def`.
@app.post("/inspect")
def inspect(req: InspectRequest):
    try:
        return inspect_page(req.url, headless=HEADLESS)
    except ValueError as err:  # bad URL
        raise HTTPException(status_code=400, detail=str(err))
    except Exception as err:  # browser/navigation problems
        raise HTTPException(status_code=500, detail=f"Inspection failed: {err}")


@app.post("/run")
def run(req: RunRequest):
    """Run approved tests (the backend checked them and the tester approved the run, G2)."""
    if not _run_lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="Another test run is still going. Try again when it ends.")
    try:
        result = run_tests(req.module, req.page_object, req.tests, req.target_url, req.test_names,
                           headless=HEADLESS, slow_mo_ms=SLOW_MO_MS, timeout_s=RUN_TIMEOUT_S)
        return {**result, "headless": HEADLESS}
    except RunRequestError as err:
        raise HTTPException(status_code=400, detail=str(err))
    finally:
        _run_lock.release()
