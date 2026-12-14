"""Phase 2, Step 6: model usage and timing, from the usage log and the stored runs.

Averages count only fresh model calls: a reused (cached) answer took no model time, so it
is counted apart, with the model time it saved. Token counts are Ollama's own; a call
whose counts Ollama didn't report is counted as "not reported", never estimated.
Browser time (inspections, test runs) is reported apart from model time.
"""
import json
from statistics import mean

from backend import db, storage

PURPOSES = {None: "summarize", "plan_design": "plan_design", "plan_refine": "plan_refine",
            "code_generate": "code_generate", "code_fix": "code_fix", "run_revise": "run_revise"}
CALL_FIELDS = ("time", "session", "purpose", "plan_id", "inspection_id", "version", "plan_version", "tests_version",
               "model", "prompt_tokens", "output_tokens", "response_time_s", "attempts", "errors_after",
               "error", "reused", "reused_from", "original_response_time_s")


def read_log():
    """Every line of data/model_calls.jsonl as a dict (unreadable lines are skipped)."""
    if not storage.MODEL_LOG.exists():
        return []
    records = []
    for line in storage.MODEL_LOG.read_text(encoding="utf-8").splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict):
            record["purpose"] = PURPOSES.get(record.get("purpose"), record.get("purpose"))
            records.append(record)
    return records


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _avg(values, digits=2):
    values = [v for v in values if v is not None]
    return round(mean(values), digits) if values else None


def _tokens(fresh):
    """Token totals and averages of fresh calls; calls Ollama gave no counts for are left out."""
    prompt = [_number(r.get("prompt_tokens")) for r in fresh]
    output = [_number(r.get("output_tokens")) for r in fresh]
    return {
        "avg_prompt_tokens": _avg(prompt, 0),
        "avg_output_tokens": _avg(output, 0),
        "total_prompt_tokens": sum(v for v in prompt if v is not None),
        "total_output_tokens": sum(v for v in output if v is not None),
    }


def stats(records):
    """Counts and averages for a set of logged calls."""
    fresh = [r for r in records if not r.get("reused")]
    reused = [r for r in records if r.get("reused")]
    times = [_number(r.get("response_time_s")) for r in fresh]
    result = {
        "calls": len(fresh),
        "reused": len(reused),
        "errors": sum(1 for r in fresh if r.get("error")),
        "avg_response_time_s": _avg(times),
        "total_response_time_s": round(sum(t for t in times if t is not None), 2),
        **_tokens(fresh),
        "tokens_not_reported": sum(1 for r in fresh if _number(r.get("prompt_tokens")) is None),
        "saved_time_s": round(sum(_number(r.get("original_response_time_s")) or 0 for r in reused), 2),
    }
    by_purpose = {}
    for r in records:
        by_purpose.setdefault(r["purpose"], []).append(r)
    result["by_purpose"] = {p: {k: v for k, v in stats_flat(rs).items()} for p, rs in by_purpose.items()}
    return result


def stats_flat(records):
    fresh = [r for r in records if not r.get("reused")]
    return {"calls": len(fresh), "reused": len(records) - len(fresh),
            "avg_response_time_s": _avg([_number(r.get("response_time_s")) for r in fresh]), **_tokens(fresh)}


def page_scope(inspection_id):
    """(inspection ids, plan ids) that belong to the page: its plans and their rescans.

    A rescan opened on its own counts as the page it rescanned.
    """
    rescan = db.rescan_of_inspection(inspection_id)
    if rescan is not None:
        inspection_id = rescan["base_inspection_id"]
    plans = db.list_plans(inspection_id)
    inspections = {inspection_id}
    for plan in plans:
        inspections.update(r["new_inspection_id"] for r in db.list_rescans(plan["id"]))
    return inspections, {p["id"] for p in plans}


def browser_time(inspection_ids, plan_ids):
    """Inspection (scan) times and test-run times: browser time, apart from model time."""
    scans = []
    for inspection_id in inspection_ids:
        found = storage.load_inspection(inspection_id)
        if found is not None:
            scans.append(_number(found.get("scan_seconds")))
    runs, tests = [], []
    for plan_id in plan_ids:
        for run in db.list_runs(plan_id):
            if run["status"] in ("finished", "error"):
                runs.append(_number(run.get("duration_s")))
                tests += [_number(r.get("duration_s")) for r in db.get_run(run["id"])["results"]]
    return {
        "inspections": {"count": len([s for s in scans if s is not None]), "avg_scan_s": _avg(scans)},
        "runs": {"count": len([r for r in runs if r is not None]), "avg_run_s": _avg(runs),
                 "tests": len([t for t in tests if t is not None]), "avg_test_s": _avg(tests)},
    }


POINT_FIELDS = ("time", "purpose", "prompt_tokens", "output_tokens", "response_time_s")


def report(inspection_id=None, limit=200, points=False):
    """Usage for one page (if given) and for this backend session, plus the page's calls.
    points=True adds every fresh, error-free call with its tokens and time, for the dashboard's charts."""
    records = read_log()
    session = [r for r in records if r.get("session") == storage.SESSION_ID]
    out = {"session_id": storage.SESSION_ID, "session": stats(session), "all": stats(records),
           "cache": db.cache_stats(), "page": None, "browser": None, "calls": []}
    if inspection_id:
        inspections, plans = page_scope(inspection_id)
        page = [r for r in records if r.get("inspection_id") in inspections or r.get("plan_id") in plans]
        out["page"] = stats(page)
        out["browser"] = browser_time(inspections, plans)
        out["calls"] = [{k: r.get(k) for k in CALL_FIELDS} for r in reversed(page)][:limit]
    if points:
        out["points"] = [{k: r.get(k) for k in POINT_FIELDS} for r in records
                         if not r.get("reused") and not r.get("error")
                         and _number(r.get("output_tokens")) is not None
                         and _number(r.get("response_time_s")) is not None]
    return out
