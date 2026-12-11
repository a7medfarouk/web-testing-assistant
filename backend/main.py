"""Backend: serves the frontend, forwards inspections to the runner and calls the model.

Start it with:  uv run uvicorn backend.main:app --port 8000
Then open http://localhost:8000
"""
import json

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend import db
from backend.config import FRONTEND_DIR, RUNNER_URL
from backend.model_client import ModelError, ask_model
from backend.storage import load_inspection, log_model_call, save_inspection, screenshot_path

app = FastAPI(title="Web Testing Assistant")
db.init_db()


class InspectRequest(BaseModel):
    url: str


class SummarizeRequest(BaseModel):
    inspection_id: str
    goal: str | None = None
    element_ids: list[int] = []


class PlanRequest(BaseModel):
    inspection_id: str
    goal: str | None = None


class VersionRequest(BaseModel):
    kind: str
    content: str | dict | list
    note: str | None = None


@app.post("/api/inspect")
def inspect(req: InspectRequest):
    """Ask the runner to inspect the page, save the result and return it."""
    try:
        response = httpx.post(
            f"{RUNNER_URL}/inspect",
            json={"url": req.url},
            timeout=120,
        )
    except httpx.ConnectError:
        raise HTTPException(status_code=502, detail="Runner is not running (port 8001).")
    except httpx.TimeoutException:
        raise HTTPException(status_code=504, detail="The runner took too long to respond.")

    if response.status_code != 200:
        detail = response.json().get("detail", "Runner error")
        raise HTTPException(status_code=response.status_code, detail=detail)

    result = response.json()
    return {"inspection_id": save_inspection(result), **result}


@app.get("/api/inspections/{inspection_id}/screenshot")
def screenshot(inspection_id: str):
    """The page screenshot taken during the inspection."""
    path = screenshot_path(inspection_id)
    if path is None:
        raise HTTPException(status_code=404, detail="Screenshot not found.")
    return FileResponse(path, media_type="image/png")


@app.post("/api/summarize")
def summarize(req: SummarizeRequest):
    """Ask the model about the selected elements of a saved inspection."""
    inspection = load_inspection(req.inspection_id)
    if inspection is None:
        raise HTTPException(status_code=404, detail="Inspection not found.")

    elements = inspection["elements"]
    if req.element_ids:
        elements = [e for e in elements if e["id"] in req.element_ids]
        if not elements:
            raise HTTPException(status_code=400, detail="None of the selected elements exist.")

    try:
        answer, usage = ask_model(req.goal, inspection, elements)
    except ModelError as err:
        raise HTTPException(status_code=err.status_code, detail=str(err))

    log_model_call(
        {
            "inspection_id": req.inspection_id,
            "goal": req.goal,
            "elements_used": len(elements),
            **usage,
        }
    )
    return {"answer": answer, "usage": usage, "elements_used": len(elements)}


# ---------- plans and versions (Phase 2 storage) ----------

def _plan_or_404(plan_id):
    plan = db.get_plan(plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="Plan not found.")
    return plan


def _check_kind(kind):
    if kind not in db.KINDS:
        raise HTTPException(status_code=400, detail=f"kind must be one of {', '.join(db.KINDS)}")


@app.post("/api/plans")
def create_plan(req: PlanRequest):
    """Create an empty draft plan for a saved inspection."""
    if load_inspection(req.inspection_id) is None:
        raise HTTPException(status_code=404, detail="Inspection not found.")
    return db.create_plan(req.inspection_id, req.goal)


@app.get("/api/plans")
def list_plans(inspection_id: str | None = None):
    """All plans, newest first, optionally only for one inspection."""
    return db.list_plans(inspection_id)


@app.get("/api/plans/{plan_id}")
def get_plan(plan_id: int):
    """A plan with the latest version of each artifact (None where there is none yet)."""
    plan = _plan_or_404(plan_id)
    return {**plan, "latest": {kind: db.latest_version(plan_id, kind) for kind in db.KINDS}}


@app.post("/api/plans/{plan_id}/versions")
def save_version(plan_id: int, req: VersionRequest):
    """Save a new version of the test cases or the code, written by the tester."""
    _plan_or_404(plan_id)
    _check_kind(req.kind)
    content = req.content
    if not isinstance(content, str):
        content = json.dumps(content, indent=2, ensure_ascii=False)
    return db.save_version(plan_id, req.kind, content, source="tester", note=req.note)


@app.get("/api/plans/{plan_id}/versions")
def list_versions(plan_id: int, kind: str):
    """Version history of one artifact, oldest first."""
    _plan_or_404(plan_id)
    _check_kind(kind)
    return db.list_versions(plan_id, kind)


@app.get("/api/plans/{plan_id}/versions/{kind}/{version}")
def get_version(plan_id: int, kind: str, version: int):
    """One version with its content."""
    _plan_or_404(plan_id)
    _check_kind(kind)
    found = db.get_version(plan_id, kind, version)
    if found is None:
        raise HTTPException(status_code=404, detail="Version not found.")
    return found


@app.get("/api/plans/{plan_id}/diff")
def diff(plan_id: int, kind: str, a: int, b: int):
    """Text difference from version a to version b."""
    _plan_or_404(plan_id)
    _check_kind(kind)
    try:
        return {"kind": kind, "a": a, "b": b, "diff": db.diff_versions(plan_id, kind, a, b)}
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err))


@app.post("/api/plans/{plan_id}/versions/{kind}/{version}/restore")
def restore(plan_id: int, kind: str, version: int):
    """Save an earlier version again as the newest version."""
    _plan_or_404(plan_id)
    _check_kind(kind)
    try:
        return db.restore_version(plan_id, kind, version)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err))


# Must come after the API routes, so it only serves files for other paths.
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
