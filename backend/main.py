"""Backend: serves the frontend, forwards inspections to the runner and calls the model.

Start it with:  uv run uvicorn backend.main:app --port 8000
Then open http://localhost:8000
"""
import json

import httpx
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend import codegen, db, plan_design, progress
from backend.code_check import check_code
from backend.config import FRONTEND_DIR, OLLAMA_MODEL, RUNNER_URL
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


class GenerateRequest(BaseModel):
    goal: str | None = None
    requirements: str | None = None
    element_ids: list[int] = []
    base: dict | None = None  # the tester's current plan: given = refine it, none = new design


class ApproveRequest(BaseModel):
    version: int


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


@app.get("/api/progress/{call_id}")
def model_progress(call_id: str):
    """Live progress of the model call the browser tagged with this id (X-Call-Id header)."""
    found = progress.get(call_id)
    if found is None:
        raise HTTPException(status_code=404, detail="No model call with this id (yet).")
    return found


@app.post("/api/summarize")
def summarize(req: SummarizeRequest, x_call_id: str | None = Header(default=None)):
    """Ask the model about the selected elements of a saved inspection."""
    with progress.track(x_call_id):
        return _summarize(req)


def _summarize(req):
    inspection = load_inspection(req.inspection_id)
    if inspection is None:
        raise HTTPException(status_code=404, detail="Inspection not found.")

    elements = inspection["elements"]
    if req.element_ids:
        elements = [e for e in elements if e["id"] in req.element_ids]
        if not elements:
            raise HTTPException(status_code=400, detail="None of the selected elements exist.")

    progress.stage("Answering your question")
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


def _plan_problems(plan, version):
    """Validation of a stored plan version against the plan's saved inspection."""
    if version is None:
        return None
    inspection = load_inspection(plan["inspection_id"])
    if inspection is None:
        problems = [{"level": "error", "case": None, "where": None,
                     "message": "The plan's inspection file is missing."}]
    else:
        content, problems = plan_design.parse_plan_content(version["content"])
        if content is not None:
            problems = plan_design.validate_plan(content, inspection)
    return {"problems": problems, "summary": plan_design.summarize(problems)}


def _version_with_problems(plan, version):
    """A saved version, plus its validation when it is a plan version."""
    if version["kind"] != "plan":
        return version
    return {**version, **_plan_problems(plan, version)}


def _approved_cases(plan, version):
    """The test cases of one plan version, in the stored shape."""
    found = db.get_version(plan["id"], "plan", version)
    content, _ = plan_design.parse_plan_content(found["content"]) if found else (None, None)
    return content


def _code_state(plan):
    """The newest code, checked against the approved plan it came from.

    stale: the plan changed or was approved again since the code was generated.
    ready: both files exist, the checks found no errors and the code isn't stale.
    """
    page_object = db.latest_version(plan["id"], "page_object")
    tests = db.latest_version(plan["id"], "tests")
    if page_object is None and tests is None:
        return None
    plan_version = (tests or page_object)["plan_version"]
    stale = not (plan["status"] == "approved" and plan["approved_version"] == plan_version)
    state = {"plan_version": plan_version, "stale": stale,
             "page_object_version": page_object and page_object["version"],
             "tests_version": tests and tests["version"]}
    inspection = load_inspection(plan["inspection_id"])
    cases = _approved_cases(plan, plan_version) if plan_version else None
    if inspection is None or cases is None or page_object is None or tests is None:
        missing = ("The plan's inspection file is missing." if inspection is None
                   else "This code isn't linked to an approved plan version: generate the code."
                   if cases is None
                   else "Both files are needed: generate the code again.")
        problems = [{"level": "error", "file": None, "line": None, "message": missing, "case": None}]
        return {**state, "problems": problems, "summary": {"errors": 1, "warnings": 0},
                "locators": [], "tests_by_case": {}, "ready": False}
    checked = check_code(page_object["content"], tests["content"], cases, inspection)
    return {**state, **checked, "ready": checked["ready"] and not stale}


@app.get("/api/plans/{plan_id}")
def get_plan(plan_id: int):
    """A plan with the latest version of each artifact (None where there is none yet).

    The latest plan version also carries its validation problems, and "code" has the
    checks of the newest code (None before any code was generated).
    """
    plan = _plan_or_404(plan_id)
    latest = {kind: db.latest_version(plan_id, kind) for kind in db.KINDS}
    if latest["plan"] is not None:
        latest["plan"] = _version_with_problems(plan, latest["plan"])
    return {**plan, "latest": latest, "code": _code_state(plan)}


@app.post("/api/plans/{plan_id}/versions")
def save_version(plan_id: int, req: VersionRequest):
    """Save a new version of the test cases or the code, written by the tester.

    Plan versions are validated and come back with their problems. A new plan version
    sends the plan back to draft. Code versions keep the plan version the code came from
    and come back with the checks of the newest code.
    """
    plan = _plan_or_404(plan_id)
    _check_kind(req.kind)
    content = req.content
    if req.kind == "plan" and isinstance(content, dict):
        content = plan_design.normalize_plan(content)
    if not isinstance(content, str):
        content = json.dumps(content, indent=2, ensure_ascii=False)
    if req.kind == "plan":
        saved = db.save_version(plan_id, "plan", content, source="tester", note=req.note)
        return _version_with_problems(plan, saved)
    current = _code_state(plan)
    saved = db.save_version(plan_id, req.kind, content, source="tester", note=req.note,
                            plan_version=current["plan_version"] if current else None)
    return {**saved, "code": _code_state(db.get_plan(plan_id))}


@app.post("/api/plans/{plan_id}/generate")
def generate_plan(plan_id: int, req: GenerateRequest, x_call_id: str | None = Header(default=None)):
    """Ask the model to design test cases, or to refine the tester's current plan.

    The result is always saved as a new plan version (source 'model') with its problems,
    even if it has errors, so the history shows exactly what the model suggested.
    """
    with progress.track(x_call_id):
        return _generate_plan(plan_id, req)


def _generate_plan(plan_id, req):
    plan = _plan_or_404(plan_id)
    inspection = load_inspection(plan["inspection_id"])
    if inspection is None:
        raise HTTPException(status_code=404, detail="Inspection not found.")

    elements = inspection["elements"]
    if req.element_ids:
        elements = [e for e in elements if e["id"] in req.element_ids]
        if not elements:
            raise HTTPException(status_code=400, detail="None of the selected elements exist.")

    base = plan_design.normalize_plan(req.base) if req.base else None
    goal, requirements = (req.goal or "").strip(), (req.requirements or "").strip()
    log = {"purpose": "plan_refine" if base else "plan_design", "plan_id": plan_id,
           "inspection_id": plan["inspection_id"], "goal": goal, "elements_used": len(elements)}
    try:
        designed, usage = plan_design.generate(inspection, elements, goal, requirements, base)
    except ModelError as err:
        if getattr(err, "usage", None):
            log_model_call({**log, **err.usage, "error": str(err)})
        raise HTTPException(status_code=err.status_code, detail=str(err))

    note = "Refined by the model" if base else "Designed by the model"
    saved = db.save_version(plan_id, "plan", json.dumps(designed, indent=2, ensure_ascii=False),
                            source="model", note=note)
    if goal and goal != plan["goal"]:
        db.set_plan_goal(plan_id, goal)
    log_model_call({**log, "version": saved["version"], "cases": len(designed["cases"]),
                    "questions": len(designed["clarifications"]), **usage})
    return {**_version_with_problems(plan, saved), "usage": usage, "elements_used": len(elements)}


@app.post("/api/plans/{plan_id}/approve")
def approve_plan(plan_id: int, req: ApproveRequest):
    """Gate G1: approve the newest plan version, only if it has no errors and nothing to confirm."""
    plan = _plan_or_404(plan_id)
    latest = db.latest_version(plan_id, "plan")
    if latest is None:
        raise HTTPException(status_code=409, detail="There is no plan version to approve yet.")
    if latest["version"] != req.version:
        raise HTTPException(status_code=409,
                            detail=f"Version {req.version} is not the newest plan version ({latest['version']}).")
    checked = _plan_problems(plan, latest)
    if not checked["summary"]["can_approve"]:
        raise HTTPException(status_code=409, detail={
            "message": "The plan can't be approved yet: fix the errors and confirm or answer what is open.",
            **checked,
        })
    return db.approve_plan(plan_id, req.version)


@app.post("/api/plans/{plan_id}/code")
def generate_code(plan_id: int, x_call_id: str | None = Header(default=None)):
    """Step 3: generate the page object (plain code) and the tests (model) from the approved plan.

    Only the newest plan version, once approved, can be turned into code. If the model's
    tests fail the checks, the model gets one attempt to fix them. Both files are saved as
    new versions either way, so the history shows exactly what was generated.
    """
    with progress.track(x_call_id):
        return _generate_code(plan_id)


def _generate_code(plan_id):
    plan = _plan_or_404(plan_id)
    if plan["status"] != "approved" or plan["approved_version"] is None:
        raise HTTPException(status_code=409, detail="Approve the test plan before generating code.")
    inspection = load_inspection(plan["inspection_id"])
    if inspection is None:
        raise HTTPException(status_code=404, detail="Inspection not found.")
    version = plan["approved_version"]
    cases = _approved_cases(plan, version)
    if cases is None:
        raise HTTPException(status_code=409, detail="The approved plan version can't be read.")

    try:
        page_object, meta = codegen.build_page_object(cases, inspection, plan["inspection_id"],
                                                      plan_id, version)
    except ValueError as err:
        raise HTTPException(status_code=409, detail=str(err))
    header = codegen.tests_header(cases, plan_id, version, meta, OLLAMA_MODEL)

    def check(tests):
        return [p for p in check_code(page_object, tests, cases, inspection)["problems"]
                if p["file"] == "tests"]

    log = {"plan_id": plan_id, "inspection_id": plan["inspection_id"], "plan_version": version,
           "cases": len(cases["cases"])}
    try:
        tests, calls = codegen.generate_tests(cases, meta, header, check)
    except ModelError as err:
        if getattr(err, "usage", None):
            log_model_call({**log, "purpose": "code_generate", **err.usage, "error": str(err)})
        raise HTTPException(status_code=err.status_code, detail=str(err))
    for call in calls:
        log_model_call({**log, **call})

    fixed = len(calls) > 1
    saved_po = db.save_version(plan_id, "page_object", page_object, source="generator",
                               note=f"Generated from plan version {version}", plan_version=version)
    saved_tests = db.save_version(
        plan_id, "tests", tests, source="model", plan_version=version,
        note=f"Written by the model from plan version {version}"
             + (" (after one fix attempt)" if fixed else ""))
    return {"page_object": saved_po, "tests": saved_tests, "calls": calls,
            "code": _code_state(db.get_plan(plan_id))}


@app.get("/api/plans/{plan_id}/versions")
def list_versions(plan_id: int, kind: str):
    """Version history of one artifact, oldest first."""
    _plan_or_404(plan_id)
    _check_kind(kind)
    return db.list_versions(plan_id, kind)


@app.get("/api/plans/{plan_id}/versions/{kind}/{version}")
def get_version(plan_id: int, kind: str, version: int):
    """One version with its content (and its problems, for plan versions)."""
    plan = _plan_or_404(plan_id)
    _check_kind(kind)
    found = db.get_version(plan_id, kind, version)
    if found is None:
        raise HTTPException(status_code=404, detail="Version not found.")
    return _version_with_problems(plan, found)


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
    plan = _plan_or_404(plan_id)
    _check_kind(kind)
    try:
        restored = db.restore_version(plan_id, kind, version)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err))
    if kind == "plan":
        return _version_with_problems(plan, restored)
    return {**restored, "code": _code_state(db.get_plan(plan_id))}


# Must come after the API routes, so it only serves files for other paths.
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
