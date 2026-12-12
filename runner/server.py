"""Runner API. This is the only process that controls the browser.

Start it with:  uv run uvicorn runner.server:app --port 8001
(Do not use --reload on Windows: Playwright needs to start its own browser process.)
"""
import os

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from runner.inspector import inspect_page
from runner.executor import run_tests

app = FastAPI(title="Runner")

# Containers have no display, so Docker sets RUNNER_HEADLESS=true. Locally the
# default stays a visible browser window.
HEADLESS = os.environ.get("RUNNER_HEADLESS", "").lower() in ("1", "true", "yes")


class InspectRequest(BaseModel):
    url: str


class RunRequest(BaseModel):
    page_object: str
    module: str
    tests: str
    target_url: str
    selected: list[str] | None = None
    timeout_s: int = 120


# Plain `def` on purpose: Playwright's sync API cannot run inside `async def`.
@app.post("/inspect")
def inspect(req: InspectRequest):
    try:
        return inspect_page(req.url, headless=HEADLESS)
    except ValueError as err:  # bad URL
        raise HTTPException(status_code=400, detail=str(err))
    except Exception as err:  # browser/navigation problems
        raise HTTPException(status_code=500, detail=f"Inspection failed: {err}")


# Generated tests always run headless (decided in Step 4): the tester sees a screenshot
# and a video of every test instead of a browser window.
@app.post("/run")
def run(req: RunRequest):
    try:
        return run_tests(req.page_object, req.module, req.tests, req.target_url,
                         selected=req.selected, timeout_s=req.timeout_s)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))
