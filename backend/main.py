"""Backend: serves the frontend, forwards inspections to the runner and calls the model.

Start it with:  uv run uvicorn backend.main:app --port 8000
Then open http://localhost:8000
"""
import ast
import json

import httpx
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend import codegen, db, plan_design, progress, run_review
from backend.code_check import check_code
from backend.config import FRONTEND_DIR, OLLAMA_MODEL, RUNNER_URL
from backend.model_client import ModelError, ask_model
from backend.storage import (
    list_inspections, load_inspection, log_model_call, run_file_path, save_inspection,
    save_run_file, screenshot_path,
)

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
    acknowledge_changes: bool = False  # the tester saw the intent changes since the last approval


class RunRequest(BaseModel):
    page_object_version: int
    tests_version: int
    tests: list[str] | None = None  # test function names; None = all


class ReviewRequest(BaseModel):
    note: str | None = None


class ReviseRequest(BaseModel):
    feedback: str


RUN_TIMEOUT_S = 120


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


@app.get("/api/inspections")
def inspections():
    """Saved inspections, newest first, each with its newest plan's status (Recent inspections)."""
    found = list_inspections()
    plans = {}
    for plan in db.list_plans():  # newest first
        plans.setdefault(plan["inspection_id"], plan)
    for item in found:
        plan = plans.get(item["inspection_id"])
        item["plan"] = plan and {"id": plan["id"], "status": plan["status"], "goal": plan["goal"],
                                 "approved_version": plan["approved_version"]}
    return found


@app.get("/api/inspections/{inspection_id}")
def get_inspection(inspection_id: str):
    """One saved inspection, as /api/inspect returned it, to reopen it in the UI."""
    inspection = load_inspection(inspection_id)
    if inspection is None:
        raise HTTPException(status_code=404, detail="Inspection not found.")
    return {"inspection_id": inspection_id, **inspection}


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
    """A saved version, plus its validation when it is a plan version, and the intent
    changes since the last approved version (empty when it is that version)."""
    if version["kind"] != "plan":
        return version
    return {**version, **_plan_problems(plan, version), "changes": _changes_since_approval(plan, version)}


def _changes_since_approval(plan, version):
    approved = plan.get("approved_version")
    if not approved or approved == version["version"]:
        return []
    old = _approved_cases(plan, approved)
    new, _ = plan_design.parse_plan_content(version["content"])
    if old is None or new is None:
        return []
    return run_review.intent_changes(old, new)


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
    changes = _changes_since_approval(plan, latest)
    if changes and not req.acknowledge_changes:
        raise HTTPException(status_code=409, detail={
            "message": f"This version changes what the tests do or check ({len(changes)} change(s) "
                       f"since version {plan['approved_version']} was approved). Review and confirm them.",
            "changes": changes,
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


# ---------- runs (Phase 2, Step 4) ----------

def _test_names(source):
    """Test function names in a tests file (top level, test_*)."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    return [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test")]


def _run_or_404(run_id):
    run = db.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found.")
    return run


def _result_or_404(run, test_name):
    result = next((r for r in run["results"] if r["test_name"] == test_name), None)
    if result is None:
        raise HTTPException(status_code=404, detail="Result not found.")
    return result


@app.post("/api/plans/{plan_id}/runs")
def run_plan(plan_id: int, req: RunRequest):
    """Gate G2: approve and run exactly these code versions in the runner (headless).

    Only the newest code, ready (no errors) and belonging to the approved plan, can run.
    The run is recorded before it starts; results, screenshots and videos are saved after.
    """
    plan = _plan_or_404(plan_id)
    code = _code_state(plan)
    if code is None:
        raise HTTPException(status_code=409, detail="Generate the code first.")
    if (req.page_object_version, req.tests_version) != (code["page_object_version"], code["tests_version"]):
        raise HTTPException(status_code=409, detail=(
            f"Only the newest code can run: page object v{code['page_object_version']}, "
            f"tests v{code['tests_version']}."))
    if code["stale"]:
        raise HTTPException(status_code=409, detail="The code is out of date: approve the plan and generate it again.")
    if not code["ready"]:
        raise HTTPException(status_code=409, detail={
            "message": "The code has errors: fix them in the Code tab first.",
            "problems": code["problems"], "summary": code["summary"]})

    page_object = db.get_version(plan_id, "page_object", req.page_object_version)["content"]
    tests = db.get_version(plan_id, "tests", req.tests_version)["content"]
    names = _test_names(tests)
    if req.tests is not None:
        unknown = [t for t in req.tests if t not in names]
        if unknown or not req.tests:
            raise HTTPException(status_code=400, detail=(
                f"Unknown tests: {', '.join(unknown)}." if unknown else "Select at least one test."))
    inspection = load_inspection(plan["inspection_id"])
    if inspection is None:
        raise HTTPException(status_code=404, detail="Inspection not found.")
    cls = next(n.name for n in ast.parse(page_object).body if isinstance(n, ast.ClassDef))
    case_of = {name: case_id for case_id, name in code["tests_by_case"].items()}

    run = db.create_run(plan_id, req.page_object_version, req.tests_version,
                        target=inspection["url"], selected=req.tests)
    db.start_run(run["id"])
    try:
        response = httpx.post(f"{RUNNER_URL}/run", json={
            "page_object": page_object, "module": codegen.module_name(cls), "tests": tests,
            "target_url": inspection["url"], "selected": req.tests, "timeout_s": RUN_TIMEOUT_S,
        }, timeout=RUN_TIMEOUT_S + 60)
    except httpx.ConnectError:
        db.finish_run(run["id"], "error", error="Runner is not running (port 8001).")
        raise HTTPException(status_code=502, detail="Runner is not running (port 8001).")
    except httpx.TimeoutException:
        db.finish_run(run["id"], "error", error="The runner took too long to respond.")
        raise HTTPException(status_code=504, detail="The runner took too long to respond.")
    if response.status_code != 200:
        detail = response.json().get("detail", "Runner error")
        db.finish_run(run["id"], "error", error=str(detail))
        raise HTTPException(status_code=response.status_code, detail=detail)

    body = response.json()
    for r in body["results"]:
        name = r["test_name"]
        db.add_run_result(
            run["id"], name, r["outcome"], r.get("duration_s"), r.get("message"),
            screenshot=save_run_file(run["id"], name, "png", r["screenshot"]) if r.get("screenshot") else None,
            case_id=case_of.get(name), details=r.get("details"),
            video=save_run_file(run["id"], name, "webm", r["video"]) if r.get("video") else None,
        )
    error = body.get("error")
    if error and body.get("output"):
        error += "\n\n" + body["output"]
    return db.finish_run(run["id"], "error" if body.get("error") else "finished",
                         body.get("duration_s"), error, body.get("blocked"))


@app.get("/api/plans/{plan_id}/runs")
def list_runs(plan_id: int):
    """The plan's runs, newest first, with pass/fail counts."""
    _plan_or_404(plan_id)
    return db.list_runs(plan_id)


@app.get("/api/runs/{run_id}")
def get_run(run_id: int):
    return _run_or_404(run_id)


@app.get("/api/runs/{run_id}/files/{name}")
def run_file(run_id: int, name: str):
    """A screenshot (.png) or video (.webm) of one test in a run."""
    path = run_file_path(run_id, name)
    if path is None:
        raise HTTPException(status_code=404, detail="File not found.")
    return FileResponse(path, media_type="video/webm" if name.endswith(".webm") else "image/png")


@app.post("/api/runs/{run_id}/results/{test_name}/review")
def review_result(run_id: int, test_name: str, req: ReviewRequest):
    """The tester confirms a failure is a real bug in the page: the test stays as it is."""
    run = _run_or_404(run_id)
    result = _result_or_404(run, test_name)
    if result["outcome"] not in ("failed", "error"):
        raise HTTPException(status_code=409, detail="Only a failed test can be marked as a real failure.")
    return db.review_result(run_id, test_name, "real_failure", (req.note or "").strip() or None)


@app.post("/api/runs/{run_id}/results/{test_name}/revise")
def revise_from_feedback(run_id: int, test_name: str, req: ReviseRequest,
                         x_call_id: str | None = Header(default=None)):
    """The tester says the test is wrong: the model revises its case into a new plan draft.

    Nothing changes until the tester confirms the intent changes and approves the plan (G1),
    the code is generated again (Step 3) and the rerun is approved (G2).
    """
    with progress.track(x_call_id):
        return _revise_from_feedback(run_id, test_name, req)


def _revise_from_feedback(run_id, test_name, req):
    feedback = req.feedback.strip()
    if not feedback:
        raise HTTPException(status_code=400, detail="Write what should change.")
    run = _run_or_404(run_id)
    result = _result_or_404(run, test_name)
    if not result["case_id"]:
        raise HTTPException(status_code=409, detail="This test doesn't belong to a test case.")
    plan = _plan_or_404(run["plan_id"])
    latest = db.latest_version(plan["id"], "plan")
    content, _ = plan_design.parse_plan_content(latest["content"]) if latest else (None, None)
    inspection = load_inspection(plan["inspection_id"])
    if content is None or inspection is None:
        raise HTTPException(status_code=409, detail="The plan or its inspection can't be read.")

    log = {"purpose": "run_revise", "plan_id": plan["id"], "run_id": run_id, "case_id": result["case_id"],
           "inspection_id": plan["inspection_id"]}
    try:
        revised, reasons, usage = run_review.revise_case(content, result["case_id"], result, feedback,
                                                         inspection, run_id)
    except LookupError as err:
        raise HTTPException(status_code=409, detail=str(err))
    except ModelError as err:
        if getattr(err, "usage", None):
            log_model_call({**log, **err.usage, "error": str(err)})
        raise HTTPException(status_code=err.status_code, detail=str(err))

    saved = db.save_version(plan["id"], "plan", json.dumps(revised, indent=2, ensure_ascii=False),
                            source="model", note=f"Revised from feedback on run #{run_id} ({result['case_id']})")
    db.review_result(run_id, test_name, "revised", feedback)
    log_model_call({**log, "version": saved["version"], **usage})
    return {**_version_with_problems(db.get_plan(plan["id"]), saved), "reasons": reasons, "usage": usage}


# Must come after the API routes, so it only serves files for other paths.
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
