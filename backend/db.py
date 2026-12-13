"""SQLite storage for test plans, versions of the test cases and code, and test runs.

Inspections stay as JSON files (see storage.py). Everything created from them in
Phase 2 is stored here. Versions are never overwritten: saving or restoring always
adds a new version, so any two versions can be compared later.
"""
import difflib
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from backend.config import DB_PATH

KINDS = ("plan", "page_object", "tests")
SOURCES = ("model", "tester", "restore", "repair", "generator")
PLAN_STATUSES = ("draft", "approved")
RUN_STATUSES = ("approved", "running", "finished", "error")
# plan_version on a code version = the approved plan version the code was generated from.
OUTCOMES = ("passed", "failed", "error", "skipped")

# Kept apart so the Step 3 migration can rebuild the table with exactly these columns.
ARTIFACT_VERSIONS_COLUMNS = """
    id           INTEGER PRIMARY KEY,
    plan_id      INTEGER NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
    kind         TEXT NOT NULL CHECK (kind IN ('plan', 'page_object', 'tests')),
    version      INTEGER NOT NULL,
    content      TEXT NOT NULL,
    note         TEXT,
    source       TEXT NOT NULL CHECK (source IN ('model', 'tester', 'restore', 'repair', 'generator')),
    plan_version INTEGER,
    created_at   TEXT NOT NULL,
    UNIQUE (plan_id, kind, version)
""".strip("\n")

SCHEMA = """
CREATE TABLE IF NOT EXISTS plans (
    id            INTEGER PRIMARY KEY,
    inspection_id TEXT NOT NULL,
    goal          TEXT,
    status        TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'approved')),
    approved_version INTEGER,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS artifact_versions (
ARTIFACT_VERSIONS_COLUMNS
);

CREATE TABLE IF NOT EXISTS runs (
    id                  INTEGER PRIMARY KEY,
    plan_id             INTEGER NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
    page_object_version INTEGER NOT NULL,
    tests_version       INTEGER NOT NULL,
    status              TEXT NOT NULL CHECK (status IN ('approved', 'running', 'finished', 'error')),
    approved_at         TEXT NOT NULL,
    started_at          TEXT,
    finished_at         TEXT,
    duration_s          REAL,
    target              TEXT,
    selected            TEXT,
    error               TEXT,
    blocked             TEXT
);

CREATE TABLE IF NOT EXISTS run_results (
    id         INTEGER PRIMARY KEY,
    run_id     INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    test_name  TEXT NOT NULL,
    outcome    TEXT NOT NULL CHECK (outcome IN ('passed', 'failed', 'error', 'skipped')),
    duration_s REAL,
    message    TEXT,
    screenshot TEXT,
    case_id    TEXT,
    details    TEXT,
    video      TEXT,
    review     TEXT,
    feedback   TEXT,
    reviewed_at TEXT
);

CREATE TABLE IF NOT EXISTS model_cache (
    key         TEXT PRIMARY KEY,
    model       TEXT,
    answer      TEXT NOT NULL,
    usage       TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    hits        INTEGER NOT NULL DEFAULT 0,
    last_hit_at TEXT
);

CREATE TABLE IF NOT EXISTS rescans (
    id                  INTEGER PRIMARY KEY,
    plan_id             INTEGER NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
    base_inspection_id  TEXT NOT NULL,
    new_inspection_id   TEXT NOT NULL,
    comparison          TEXT NOT NULL,
    status              TEXT NOT NULL CHECK (status IN ('open', 'applied', 'superseded')),
    created_at          TEXT NOT NULL,
    choices             TEXT,
    id_map              TEXT,
    repairs             TEXT,
    page_object_version INTEGER,
    applied_at          TEXT
);
""".replace("ARTIFACT_VERSIONS_COLUMNS", ARTIFACT_VERSIONS_COLUMNS)


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def _connect():
    """Open the database, commit on success, always close."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def _check(value, allowed, name):
    if value not in allowed:
        raise ValueError(f"{name} must be one of {', '.join(allowed)}")


# Columns added after Step 1. init_db adds them to databases created before.
MIGRATIONS = (
    ("plans", "approved_version", "INTEGER"),
    # Step 4: what a run was limited to, and the tester's review of each result.
    ("runs", "target", "TEXT"),        # the only host the tests may navigate to
    ("runs", "selected", "TEXT"),      # JSON list of test names, or NULL for all
    ("runs", "error", "TEXT"),         # why the run itself failed (timeout, ...)
    ("runs", "blocked", "TEXT"),       # JSON list of navigations the runner blocked
    ("run_results", "case_id", "TEXT"),
    ("run_results", "details", "TEXT"),       # full failure output
    ("run_results", "video", "TEXT"),
    ("run_results", "review", "TEXT"),        # 'real_failure' or 'revised'
    ("run_results", "feedback", "TEXT"),
    ("run_results", "reviewed_at", "TEXT"),
)
REVIEWS = ("real_failure", "revised")


def init_db():
    """Create the tables if they don't exist yet, and bring older databases up to date."""
    with _connect() as conn:
        conn.executescript(SCHEMA)
        for table, column, sql_type in MIGRATIONS:
            columns = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
            if column not in columns:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {sql_type}")
        _upgrade_artifact_versions(conn)


def _upgrade_artifact_versions(conn):
    """Step 3: add the 'generator' source and the plan_version column.

    SQLite can't change a CHECK constraint in place, so a table made before Step 3 is
    rebuilt: renamed, created again with the new columns, every row copied, old one dropped.
    """
    sql = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'artifact_versions'"
    ).fetchone()["sql"]
    columns = [row["name"] for row in conn.execute("PRAGMA table_info(artifact_versions)")]
    if "'generator'" in sql and "plan_version" in columns:
        return
    copied = ", ".join(columns)  # every old column; plan_version stays empty for old rows
    conn.commit()
    conn.executescript(f"""
        BEGIN;
        ALTER TABLE artifact_versions RENAME TO artifact_versions_old;
        CREATE TABLE artifact_versions (
{ARTIFACT_VERSIONS_COLUMNS}
        );
        INSERT INTO artifact_versions ({copied}) SELECT {copied} FROM artifact_versions_old;
        DROP TABLE artifact_versions_old;
        COMMIT;
    """)


# ---------- plans ----------

def create_plan(inspection_id, goal=None):
    """Create a draft plan and return it."""
    now = _now()
    with _connect() as conn:
        cur = conn.execute(
            "INSERT INTO plans (inspection_id, goal, status, created_at, updated_at) "
            "VALUES (?, ?, 'draft', ?, ?)",
            (inspection_id, goal, now, now),
        )
        plan_id = cur.lastrowid
    return get_plan(plan_id)


def get_plan(plan_id):
    """Return the plan as a dict, or None if it doesn't exist."""
    with _connect() as conn:
        row = conn.execute("SELECT * FROM plans WHERE id = ?", (plan_id,)).fetchone()
    return dict(row) if row else None


def list_plans(inspection_id=None):
    """All plans, newest first, optionally only those for one inspection."""
    query, args = "SELECT * FROM plans", ()
    if inspection_id is not None:
        query, args = query + " WHERE inspection_id = ?", (inspection_id,)
    with _connect() as conn:
        rows = conn.execute(query + " ORDER BY id DESC", args).fetchall()
    return [dict(r) for r in rows]


def set_plan_status(plan_id, status):
    """Set the plan to 'draft' or 'approved'. Returns the plan, or None if unknown."""
    _check(status, PLAN_STATUSES, "status")
    with _connect() as conn:
        conn.execute(
            "UPDATE plans SET status = ?, updated_at = ? WHERE id = ?",
            (status, _now(), plan_id),
        )
    return get_plan(plan_id)


def set_plan_goal(plan_id, goal):
    """Update the plan's goal (shown in plan lists). Returns the plan."""
    with _connect() as conn:
        conn.execute("UPDATE plans SET goal = ?, updated_at = ? WHERE id = ?", (goal, _now(), plan_id))
    return get_plan(plan_id)


def approve_plan(plan_id, version):
    """Gate G1: mark one plan version as approved. Returns the plan.

    Only the newest plan version can be approved; the caller checks the plan is valid.
    """
    latest = latest_version(plan_id, "plan")
    if latest is None or latest["version"] != version:
        raise LookupError("Only the newest plan version can be approved.")
    with _connect() as conn:
        conn.execute(
            "UPDATE plans SET status = 'approved', approved_version = ?, updated_at = ? WHERE id = ?",
            (version, _now(), plan_id),
        )
    return get_plan(plan_id)


# ---------- versions ----------

def save_version(plan_id, kind, content, source="tester", note=None, plan_version=None):
    """Add a new version of one artifact of a plan and return it.

    A new version of the test cases sends the plan back to draft: the tester has to
    approve again. approved_version keeps the last approved version for reference.
    plan_version (code only): the approved plan version the code was generated from.
    """
    _check(kind, KINDS, "kind")
    _check(source, SOURCES, "source")
    if get_plan(plan_id) is None:
        raise LookupError("Plan not found.")
    now = _now()
    with _connect() as conn:
        latest = conn.execute(
            "SELECT MAX(version) FROM artifact_versions WHERE plan_id = ? AND kind = ?",
            (plan_id, kind),
        ).fetchone()[0]
        version = (latest or 0) + 1
        conn.execute(
            "INSERT INTO artifact_versions "
            "(plan_id, kind, version, content, note, source, plan_version, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (plan_id, kind, version, content, note, source, plan_version, now),
        )
        if kind == "plan":
            conn.execute("UPDATE plans SET status = 'draft', updated_at = ? WHERE id = ?", (now, plan_id))
        else:
            conn.execute("UPDATE plans SET updated_at = ? WHERE id = ?", (now, plan_id))
    return get_version(plan_id, kind, version)


def get_version(plan_id, kind, version):
    """One version with its content, or None if it doesn't exist."""
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM artifact_versions WHERE plan_id = ? AND kind = ? AND version = ?",
            (plan_id, kind, version),
        ).fetchone()
    return dict(row) if row else None


def latest_version(plan_id, kind):
    """The newest version of one artifact, or None if there is none yet."""
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM artifact_versions WHERE plan_id = ? AND kind = ? "
            "ORDER BY version DESC LIMIT 1",
            (plan_id, kind),
        ).fetchone()
    return dict(row) if row else None


def list_versions(plan_id, kind):
    """Version history of one artifact, oldest first, without the content."""
    _check(kind, KINDS, "kind")
    with _connect() as conn:
        rows = conn.execute(
            "SELECT version, note, source, plan_version, created_at FROM artifact_versions "
            "WHERE plan_id = ? AND kind = ? ORDER BY version",
            (plan_id, kind),
        ).fetchall()
    return [dict(r) for r in rows]


def restore_version(plan_id, kind, version):
    """Save an old version again as the newest version. Returns the new version."""
    old = get_version(plan_id, kind, version)
    if old is None:
        raise LookupError("Version not found.")
    return save_version(
        plan_id, kind, old["content"], source="restore", note=f"Restored from version {version}",
        plan_version=old["plan_version"],
    )


def diff_versions(plan_id, kind, a, b):
    """Unified text diff from version a to version b."""
    old, new = get_version(plan_id, kind, a), get_version(plan_id, kind, b)
    if old is None or new is None:
        raise LookupError("Version not found.")
    lines = difflib.unified_diff(
        old["content"].splitlines(),
        new["content"].splitlines(),
        fromfile=f"{kind} v{a}",
        tofile=f"{kind} v{b}",
        lineterm="",
    )
    return "\n".join(lines)


# ---------- runs ----------

def create_run(plan_id, page_object_version, tests_version, target=None, selected=None):
    """Gate G2: record an approved run of specific code versions. Returns the run.

    selected: the test names to run, or None for all of them.
    """
    if get_plan(plan_id) is None:
        raise LookupError("Plan not found.")
    for kind, version in (("page_object", page_object_version), ("tests", tests_version)):
        if get_version(plan_id, kind, version) is None:
            raise LookupError(f"{kind} version {version} not found.")
    with _connect() as conn:
        cur = conn.execute(
            "INSERT INTO runs (plan_id, page_object_version, tests_version, status, approved_at, "
            "target, selected) VALUES (?, ?, ?, 'approved', ?, ?, ?)",
            (plan_id, page_object_version, tests_version, _now(), target,
             json.dumps(selected) if selected is not None else None),
        )
        run_id = cur.lastrowid
    return get_run(run_id)


def start_run(run_id):
    with _connect() as conn:
        conn.execute("UPDATE runs SET status = 'running', started_at = ? WHERE id = ?", (_now(), run_id))
    return get_run(run_id)


def finish_run(run_id, status, duration_s=None, error=None, blocked=None):
    """Close a run: status 'finished' (tests ran, whatever their outcome) or 'error'."""
    _check(status, ("finished", "error"), "status")
    with _connect() as conn:
        conn.execute(
            "UPDATE runs SET status = ?, finished_at = ?, duration_s = ?, error = ?, blocked = ? "
            "WHERE id = ?",
            (status, _now(), duration_s, error, json.dumps(blocked or []), run_id),
        )
    return get_run(run_id)


def add_run_result(run_id, test_name, outcome, duration_s=None, message=None, screenshot=None,
                   case_id=None, details=None, video=None):
    """Store the result of one test in a run."""
    _check(outcome, OUTCOMES, "outcome")
    if get_run(run_id) is None:
        raise LookupError("Run not found.")
    with _connect() as conn:
        conn.execute(
            "INSERT INTO run_results (run_id, test_name, outcome, duration_s, message, screenshot, "
            "case_id, details, video) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (run_id, test_name, outcome, duration_s, message, screenshot, case_id, details, video),
        )


def review_result(run_id, test_name, review, feedback=None):
    """The tester's verdict on one result: a real failure of the page, or revised."""
    _check(review, REVIEWS, "review")
    with _connect() as conn:
        cur = conn.execute(
            "UPDATE run_results SET review = ?, feedback = ?, reviewed_at = ? "
            "WHERE run_id = ? AND test_name = ?",
            (review, feedback, _now(), run_id, test_name),
        )
    if cur.rowcount == 0:
        raise LookupError("Result not found.")
    return get_result(run_id, test_name)


def _run_row(row):
    run = dict(row)
    for key in ("selected", "blocked"):
        run[key] = json.loads(run[key]) if run.get(key) else ([] if key == "blocked" else None)
    return run


def get_result(run_id, test_name):
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM run_results WHERE run_id = ? AND test_name = ?", (run_id, test_name)
        ).fetchone()
    return dict(row) if row else None


def get_run(run_id):
    """The run with its results, or None if it doesn't exist."""
    with _connect() as conn:
        row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            return None
        results = conn.execute(
            "SELECT * FROM run_results WHERE run_id = ? ORDER BY id", (run_id,)
        ).fetchall()
    return {**_run_row(row), "results": [dict(r) for r in results]}


def list_runs(plan_id):
    """The plan's runs, newest first, with how many tests passed and failed."""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT r.*, "
            "SUM(x.outcome = 'passed') AS passed, "
            "SUM(x.outcome IN ('failed', 'error')) AS failed, "
            "COUNT(x.id) AS total "
            "FROM runs r LEFT JOIN run_results x ON x.run_id = r.id "
            "WHERE r.plan_id = ? GROUP BY r.id ORDER BY r.id DESC",
            (plan_id,),
        ).fetchall()
    return [{**_run_row(r), "passed": r["passed"] or 0, "failed": r["failed"] or 0} for r in rows]


# ---------- Step 5: rescans and repairs (gate G3) ----------

def _rescan_row(row):
    rescan = dict(row)
    for key in ("comparison", "choices", "repairs"):
        rescan[key] = json.loads(rescan[key]) if rescan.get(key) else None
    # JSON object keys are strings; element ids are ints
    rescan["id_map"] = ({int(k): v for k, v in json.loads(rescan["id_map"]).items()}
                        if rescan.get("id_map") else None)
    return rescan


def create_rescan(plan_id, base_inspection_id, new_inspection_id, comparison):
    """Record a rescan and its comparison. Older open rescans of the plan are superseded."""
    if get_plan(plan_id) is None:
        raise LookupError("Plan not found.")
    with _connect() as conn:
        conn.execute("UPDATE rescans SET status = 'superseded' WHERE plan_id = ? AND status = 'open'",
                     (plan_id,))
        cur = conn.execute(
            "INSERT INTO rescans (plan_id, base_inspection_id, new_inspection_id, comparison, status, "
            "created_at) VALUES (?, ?, ?, ?, 'open', ?)",
            (plan_id, base_inspection_id, new_inspection_id, json.dumps(comparison), _now()),
        )
        rescan_id = cur.lastrowid
    return get_rescan(rescan_id)


def get_rescan(rescan_id):
    with _connect() as conn:
        row = conn.execute("SELECT * FROM rescans WHERE id = ?", (rescan_id,)).fetchone()
    return _rescan_row(row) if row else None


def list_rescans(plan_id):
    """The plan's rescans, newest first, without their comparisons."""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT id, plan_id, base_inspection_id, new_inspection_id, status, created_at, "
            "page_object_version, applied_at FROM rescans WHERE plan_id = ? ORDER BY id DESC",
            (plan_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def latest_applied_rescan(plan_id):
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM rescans WHERE plan_id = ? AND status = 'applied' ORDER BY id DESC LIMIT 1",
            (plan_id,),
        ).fetchone()
    return _rescan_row(row) if row else None


def rescan_of_inspection(inspection_id):
    """The rescan that made this inspection, or None (to label it in Recent inspections)."""
    with _connect() as conn:
        row = conn.execute(
            "SELECT id, plan_id, base_inspection_id, status FROM rescans WHERE new_inspection_id = ?",
            (inspection_id,),
        ).fetchone()
    return dict(row) if row else None


def apply_rescan(rescan_id, choices, id_map, repairs, page_object_version=None):
    """Gate G3: record the tester's answers, the element mapping and the repairs."""
    with _connect() as conn:
        cur = conn.execute(
            "UPDATE rescans SET status = 'applied', choices = ?, id_map = ?, repairs = ?, "
            "page_object_version = ?, applied_at = ? WHERE id = ? AND status = 'open'",
            (json.dumps(choices), json.dumps(id_map), json.dumps(repairs), page_object_version,
             _now(), rescan_id),
        )
        if cur.rowcount == 0:
            raise LookupError("No open rescan with this id.")
    return get_rescan(rescan_id)


# ---------- Step 6: model-call cache ----------

def get_cached_call(key):
    """The stored answer for an identical earlier model request, or None. Counts the hit."""
    with _connect() as conn:
        row = conn.execute("SELECT * FROM model_cache WHERE key = ?", (key,)).fetchone()
        if row is None:
            return None
        conn.execute("UPDATE model_cache SET hits = hits + 1, last_hit_at = ? WHERE key = ?", (_now(), key))
    return {**dict(row), "usage": json.loads(row["usage"])}


def put_cached_call(key, model, answer, usage):
    """Store (or replace, after a fresh call) the answer to one model request."""
    with _connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO model_cache (key, model, answer, usage, created_at, hits) "
            "VALUES (?, ?, ?, ?, ?, 0)",
            (key, model, answer, json.dumps(usage), _now()),
        )


def cache_stats():
    with _connect() as conn:
        row = conn.execute("SELECT COUNT(*) AS entries, COALESCE(SUM(hits), 0) AS hits FROM model_cache").fetchone()
    return dict(row)
