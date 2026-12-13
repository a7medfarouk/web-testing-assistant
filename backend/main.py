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

from backend import codegen, db, plan_design, progress, revision
from backend.code_check import check_code
from backend.config import FRONTEND_DIR, OLLAMA_MODEL, RUN_TIMEOUT_S, RUNNER_URL
from backend.model_client import ModelError, ask_model
from backend.storage import (list_inspections, load_inspection, log_model_call, run_screenshot_path,
                             save_inspection, save_run_screenshot, screenshot_path)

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


class RunRequest(BaseModel):
    # The versions the tester reviewed; the run is refused if newer code exists.
    page_object_version: int
    tests_version: int
    cases: list[str] | None = None  # case ids to run; None = every test


class ReviseRequest(BaseModel):
    case_id: str
    feedback: str
    run_id: int | None = None  # the run whose result the feedback is about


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
    """Saved inspections, newest first, with how many plans each one has."""
    counts = {}
    for plan in db.list_plans():
        counts[plan["inspection_id"]] = counts.get(plan["inspection_id"], 0) + 1
    return [{**i, "plans": counts.get(i["inspection_id"], 0)} for i in list_inspections()]


@app.get("/api/inspections/{inspection_id}")
def inspection(inspection_id: str):
    """One saved inspection, as /api/inspect returned it (without the screenshot data)."""
    found = load_inspection(inspection_id)
    if found is None:
        raise HTTPException(status_code=404, detail="Inspection not found.")
    return {"inspection_id": inspection_id, **found}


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


# ---------- Step 4: approved runs (G2), results, revisions ----------

def _run_view(run):
    """A stored run with screenshot URLs and outcome counts, as the UI shows it."""
    counts = {"passed": 0, "failed": 0, "error": 0, "skipped": 0}
    for result in run["results"]:
        counts[result["outcome"]] += 1
        name = result.pop("screenshot", None)
        result["screenshot_url"] = f"/api/runs/{run['id']}/screenshots/{name}" if name else None
    return {**run, "counts": counts}


def _finish_with_error(run_id, message, output=None):
    db.finish_run(run_id, "error", message=message, output=output)
    return _run_view(db.get_run(run_id))


@app.post("/api/plans/{plan_id}/runs")
def run_tests(plan_id: int, req: RunRequest):
    """Gate G2: run the code the tester reviewed and approved, in the runner.

    Refused (409) unless the given versions are the newest code, the code passed every
    check on the server just now, and it comes from the plan version approved now.
    The run is stored with its exact code versions, even when it ends in an error.
    """
    plan = _plan_or_404(plan_id)
    code = _code_state(plan)
    if code is None:
        raise HTTPException(status_code=409, detail="There is no code to run yet. Generate it first.")
    newest = (code["page_object_version"], code["tests_version"])
    if newest != (req.page_object_version, req.tests_version):
        raise HTTPException(status_code=409, detail=(
            f"The code changed since you reviewed it: the newest versions are page object "
            f"v{newest[0]} and tests v{newest[1]}. Review them, then approve the run again."))
    if not code["ready"]:
        raise HTTPException(status_code=409, detail={
            "message": ("This code is out of date: the plan changed after it was generated."
                        if code["stale"] else "Only code that passed every check can run."),
            "problems": code["problems"], "summary": code["summary"]})

    by_case = code["tests_by_case"]
    names = None
    if req.cases is not None:
        unknown = [c for c in req.cases if c not in by_case]
        if not req.cases or unknown:
            raise HTTPException(status_code=400, detail=(
                f"Unknown test case(s): {', '.join(unknown)}." if unknown else "Choose at least one test."))
        names = [by_case[c] for c in req.cases]
    case_of = {name: case_id for case_id, name in by_case.items()}

    inspection = load_inspection(plan["inspection_id"])
    page_object = db.get_version(plan_id, "page_object", req.page_object_version)
    tests = db.get_version(plan_id, "tests", req.tests_version)
    run = db.create_run(plan_id, req.page_object_version, req.tests_version,
                        plan_version=code["plan_version"], selection=req.cases)
    db.start_run(run["id"])
    try:
        response = httpx.post(f"{RUNNER_URL}/run", timeout=RUN_TIMEOUT_S, json={
            "module": code["module"], "page_object": page_object["content"], "tests": tests["content"],
            "target_url": inspection["url"], "test_names": names})
    except httpx.ConnectError:
        return _finish_with_error(run["id"], "The runner is not running (port 8001).")
    except httpx.TimeoutException:
        return _finish_with_error(run["id"], f"The runner didn't answer within {RUN_TIMEOUT_S} s.")
    if response.status_code != 200:
        try:
            detail = response.json().get("detail", "Runner error")
        except ValueError:
            detail = f"Runner error (HTTP {response.status_code})"
        return _finish_with_error(run["id"], str(detail))

    result = response.json()
    for item in result.get("results", []):
        outcome = item.get("outcome") if item.get("outcome") in db.OUTCOMES else "error"
        shot = None
        if item.get("screenshot_png"):
            try:
                shot = save_run_screenshot(run["id"], item["test_name"], item["screenshot_png"])
            except ValueError:
                shot = None
        db.add_run_result(run["id"], item["test_name"], outcome, item.get("duration_s"),
                          item.get("message"), shot, case_id=case_of.get(item["test_name"]),
                          line=item.get("line"))
    db.finish_run(run["id"], "finished" if result.get("status") == "finished" else "error",
                  duration_s=result.get("duration_s"), headless=result.get("headless"),
                  browser=result.get("browser"), message=result.get("message"),
                  network=result.get("network"), output=result.get("output"))
    return _run_view(db.get_run(run["id"]))


@app.get("/api/plans/{plan_id}/runs")
def list_runs(plan_id: int):
    """A plan's runs, newest first, with outcome counts."""
    _plan_or_404(plan_id)
    return db.list_runs(plan_id)


@app.get("/api/runs/{run_id}")
def get_run(run_id: int):
    """One run with every test result."""
    run = db.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found.")
    return _run_view(run)


@app.get("/api/runs/{run_id}/screenshots/{name}")
def run_screenshot(run_id: int, name: str):
    """The screenshot taken when a test failed."""
    path = run_screenshot_path(run_id, name)
    if path is None:
        raise HTTPException(status_code=404, detail="Screenshot not found.")
    return FileResponse(path, media_type="image/png")


@app.post("/api/plans/{plan_id}/revise")
def revise_test(plan_id: int, req: ReviseRequest, x_call_id: str | None = Header(default=None)):
    """Ask the model to revise one test from the tester's feedback (after a run).

    A revision is saved as a new tests version and checked like any code, so it can't
    weaken an approved assertion. If the feedback changes what the case expects, the
    answer is "plan_change" and nothing is saved: the plan has to change (G1).
    """
    with progress.track(x_call_id):
        return _revise_test(plan_id, req)


def _revise_test(plan_id, req):
    plan = _plan_or_404(plan_id)
    feedback = (req.feedback or "").strip()
    if not feedback:
        raise HTTPException(status_code=400, detail="Write your feedback first.")
    code = _code_state(plan)
    if code is None or code["stale"]:
        raise HTTPException(status_code=409, detail="The code is missing or out of date. Generate it again first.")
    func_name = code["tests_by_case"].get(req.case_id)
    cases = _approved_cases(plan, code["plan_version"])
    case = next((c for c in (cases or {}).get("cases", []) if c["id"] == req.case_id), None)
    if func_name is None or case is None:
        raise HTTPException(status_code=409, detail=f"There is no checked test for {req.case_id} to revise.")
    result = None
    if req.run_id is not None:
        run = db.get_run(req.run_id)
        if run is None or run["plan_id"] != plan_id:
            raise HTTPException(status_code=404, detail="Run not found.")
        result = next((r for r in run["results"] if r["case_id"] == req.case_id), None)

    page_object = db.latest_version(plan_id, "page_object")
    tests = db.latest_version(plan_id, "tests")
    names = {l["element_id"]: l["property"] for l in code["locators"]}
    log = {"purpose": "test_revise", "plan_id": plan_id, "case_id": req.case_id, "run_id": req.run_id,
           "tests_version": tests["version"], "feedback": feedback[:500]}
    try:
        outcome, usage = revision.revise(case, names, code["page_object_class"], page_object["content"],
                                         tests["content"], func_name, result, feedback)
    except (ModelError, ValueError) as err:
        if getattr(err, "usage", None):
            log_model_call({**log, **err.usage, "error": str(err)})
        status = err.status_code if isinstance(err, ModelError) else 502
        raise HTTPException(status_code=status, detail=str(err))

    answer = {"decision": outcome["decision"], "reason": outcome["reason"], "usage": usage}
    if outcome["tests"] is None:
        log_model_call({**log, "decision": outcome["decision"], **usage})
        return answer
    where = f" after run {req.run_id}" if req.run_id is not None else ""
    saved = db.save_version(plan_id, "tests", outcome["tests"], source="model",
                            plan_version=code["plan_version"],
                            note=f"Revised {req.case_id} from the tester's feedback{where}")
    state = _code_state(db.get_plan(plan_id))
    log_model_call({**log, "decision": "revise", "version": saved["version"],
                    "errors_after": state["summary"]["errors"], **usage})
    return {**answer, "tests": saved, "previous_version": tests["version"],
            "diff": db.diff_versions(plan_id, "tests", tests["version"], saved["version"]),
            "code": state}


# Must come after the API routes, so it only serves files for other paths.
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
