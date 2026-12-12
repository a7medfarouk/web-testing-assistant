"""Tests for backend/db.py (plans, versions, diff, restore, runs)."""
import sqlite3

import pytest

from backend import db


def test_tables_are_created():
    with db._connect() as conn:
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"plans", "artifact_versions", "runs", "run_results"} <= names


def test_init_db_can_run_twice():
    db.init_db()
    db.init_db()


def test_create_and_get_plan():
    plan = db.create_plan("site_1", "Check login")
    assert plan["inspection_id"] == "site_1"
    assert plan["goal"] == "Check login"
    assert plan["status"] == "draft"
    assert db.get_plan(plan["id"]) == plan
    assert db.get_plan(999) is None


def test_list_plans_newest_first_and_filtered():
    a = db.create_plan("site_1")
    b = db.create_plan("site_2")
    c = db.create_plan("site_1")
    assert [p["id"] for p in db.list_plans()] == [c["id"], b["id"], a["id"]]
    assert [p["id"] for p in db.list_plans("site_1")] == [c["id"], a["id"]]
    assert db.list_plans("unknown") == []


def test_set_plan_status():
    plan = db.create_plan("site_1")
    assert db.set_plan_status(plan["id"], "approved")["status"] == "approved"
    assert db.set_plan_status(plan["id"], "draft")["status"] == "draft"
    with pytest.raises(ValueError):
        db.set_plan_status(plan["id"], "done")


def test_versions_are_numbered_per_kind():
    plan = db.create_plan("site_1")
    p1 = db.save_version(plan["id"], "plan", '{"cases": []}', source="model", note="first")
    p2 = db.save_version(plan["id"], "plan", '{"cases": [1]}')
    t1 = db.save_version(plan["id"], "tests", "def test_a(): pass")
    assert (p1["version"], p2["version"], t1["version"]) == (1, 2, 1)
    assert p1["source"] == "model" and p1["note"] == "first"
    assert p2["source"] == "tester"
    assert db.latest_version(plan["id"], "plan")["content"] == '{"cases": [1]}'
    assert db.latest_version(plan["id"], "page_object") is None


def test_versions_are_separate_per_plan():
    a = db.create_plan("site_1")
    b = db.create_plan("site_1")
    db.save_version(a["id"], "plan", "a1")
    assert db.save_version(b["id"], "plan", "b1")["version"] == 1


def test_list_versions_has_no_content():
    plan = db.create_plan("site_1")
    db.save_version(plan["id"], "plan", "one", note="n1")
    db.save_version(plan["id"], "plan", "two")
    history = db.list_versions(plan["id"], "plan")
    assert [v["version"] for v in history] == [1, 2]
    assert "content" not in history[0]
    assert history[0]["note"] == "n1"


def test_save_version_rejects_bad_input():
    plan = db.create_plan("site_1")
    with pytest.raises(ValueError):
        db.save_version(plan["id"], "readme", "x")
    with pytest.raises(ValueError):
        db.save_version(plan["id"], "plan", "x", source="someone")
    with pytest.raises(LookupError):
        db.save_version(999, "plan", "x")


def test_restore_adds_a_new_version():
    plan = db.create_plan("site_1")
    db.save_version(plan["id"], "plan", "original")
    db.save_version(plan["id"], "plan", "edited")
    restored = db.restore_version(plan["id"], "plan", 1)
    assert restored["version"] == 3
    assert restored["content"] == "original"
    assert restored["source"] == "restore"
    assert restored["note"] == "Restored from version 1"
    assert db.get_version(plan["id"], "plan", 2)["content"] == "edited"  # nothing lost
    with pytest.raises(LookupError):
        db.restore_version(plan["id"], "plan", 9)


def test_diff_versions():
    plan = db.create_plan("site_1")
    db.save_version(plan["id"], "tests", "line a\nline b\n")
    db.save_version(plan["id"], "tests", "line a\nline c\n")
    diff = db.diff_versions(plan["id"], "tests", 1, 2)
    assert "--- tests v1" in diff and "+++ tests v2" in diff
    assert "-line b" in diff and "+line c" in diff
    assert db.diff_versions(plan["id"], "tests", 1, 1) == ""
    with pytest.raises(LookupError):
        db.diff_versions(plan["id"], "tests", 1, 5)


def test_runs_and_results():
    plan = db.create_plan("site_1")
    db.save_version(plan["id"], "page_object", "class LoginPage: ...")
    db.save_version(plan["id"], "tests", "def test_login(): ...")
    run = db.create_run(plan["id"], 1, 1)
    assert run["status"] == "approved" and run["approved_at"] and run["results"] == []
    db.add_run_result(run["id"], "test_login", "failed", 1.5, "AssertionError", "shot.png")
    db.add_run_result(run["id"], "test_logout", "passed", 0.8)
    results = db.get_run(run["id"])["results"]
    assert [r["test_name"] for r in results] == ["test_login", "test_logout"]
    assert {k: results[0][k] for k in ("test_name", "outcome", "duration_s", "message", "screenshot")} == {
        "test_name": "test_login", "outcome": "failed", "duration_s": 1.5,
        "message": "AssertionError", "screenshot": "shot.png",
    }  # Step 4 added more columns (case_id, details, video, review, ...)
    assert db.get_run(999) is None


def test_runs_reject_bad_input():
    plan = db.create_plan("site_1")
    with pytest.raises(LookupError):
        db.create_run(plan["id"], 1, 1)  # no code versions yet
    with pytest.raises(LookupError):
        db.create_run(999, 1, 1)
    db.save_version(plan["id"], "page_object", "po")
    db.save_version(plan["id"], "tests", "t")
    run = db.create_run(plan["id"], 1, 1)
    with pytest.raises(ValueError):
        db.add_run_result(run["id"], "t", "maybe")
    with pytest.raises(LookupError):
        db.add_run_result(999, "t", "passed")


def test_database_constraints_block_bad_rows():
    """Even direct SQL can't store an unknown kind or a duplicate version."""
    plan = db.create_plan("site_1")
    db.save_version(plan["id"], "plan", "x")
    with db._connect() as conn:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO artifact_versions (plan_id, kind, version, content, source, created_at) "
                "VALUES (?, 'readme', 1, 'x', 'tester', 'now')", (plan["id"],))
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO artifact_versions (plan_id, kind, version, content, source, created_at) "
                "VALUES (?, 'plan', 1, 'x', 'tester', 'now')", (plan["id"],))


# ---------- Step 2: approval (G1) and migration ----------

def test_approve_plan_records_the_version():
    plan = db.create_plan("insp")
    with pytest.raises(LookupError):
        db.approve_plan(plan["id"], 1)
    db.save_version(plan["id"], "plan", "v1")
    db.save_version(plan["id"], "plan", "v2")
    with pytest.raises(LookupError):
        db.approve_plan(plan["id"], 1)  # only the newest version
    approved = db.approve_plan(plan["id"], 2)
    assert approved["status"] == "approved" and approved["approved_version"] == 2


def test_new_plan_version_resets_to_draft_but_code_versions_dont():
    plan = db.create_plan("insp")
    db.save_version(plan["id"], "plan", "v1")
    db.approve_plan(plan["id"], 1)
    db.save_version(plan["id"], "tests", "code")
    assert db.get_plan(plan["id"])["status"] == "approved"
    db.save_version(plan["id"], "plan", "v2")
    after = db.get_plan(plan["id"])
    assert after["status"] == "draft" and after["approved_version"] == 1


def test_set_plan_goal():
    plan = db.create_plan("insp", "old")
    assert db.set_plan_goal(plan["id"], "new")["goal"] == "new"


def test_init_db_adds_missing_columns_to_an_old_database(tmp_path, monkeypatch):
    """A database made by Step 1 (no approved_version column) is upgraded on startup."""
    path = tmp_path / "old.db"
    monkeypatch.setattr(db, "DB_PATH", path)
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE plans (id INTEGER PRIMARY KEY, inspection_id TEXT NOT NULL, goal TEXT, "
                 "status TEXT NOT NULL DEFAULT 'draft', created_at TEXT NOT NULL, updated_at TEXT NOT NULL)")
    conn.execute("INSERT INTO plans VALUES (1, 'insp', 'g', 'draft', 'now', 'now')")
    conn.commit()
    conn.close()

    db.init_db()
    db.init_db()  # running twice is fine
    plan = db.get_plan(1)
    assert plan["goal"] == "g" and plan["approved_version"] is None


# ---------- Step 3: code versions ----------

def test_code_versions_remember_their_plan_version():
    plan = db.create_plan("insp")
    db.save_version(plan["id"], "page_object", "po", source="generator", plan_version=3)
    restored = db.restore_version(plan["id"], "page_object", 1)
    assert restored["plan_version"] == 3 and restored["source"] == "restore"
    assert db.list_versions(plan["id"], "page_object")[0]["plan_version"] == 3


def test_init_db_upgrades_an_old_versions_table(tmp_path, monkeypatch):
    """A Step 2 database (no 'generator' source, no plan_version) is rebuilt with every row kept."""
    path = tmp_path / "old.db"
    monkeypatch.setattr(db, "DB_PATH", path)
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE plans (id INTEGER PRIMARY KEY, inspection_id TEXT NOT NULL, goal TEXT,
            status TEXT NOT NULL DEFAULT 'draft', approved_version INTEGER,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
        CREATE TABLE artifact_versions (
            id INTEGER PRIMARY KEY,
            plan_id INTEGER NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
            kind TEXT NOT NULL CHECK (kind IN ('plan', 'page_object', 'tests')),
            version INTEGER NOT NULL, content TEXT NOT NULL, note TEXT,
            source TEXT NOT NULL CHECK (source IN ('model', 'tester', 'restore', 'repair')),
            created_at TEXT NOT NULL, UNIQUE (plan_id, kind, version));
        INSERT INTO plans VALUES (1, 'insp', 'g', 'approved', 1, 'now', 'now');
        INSERT INTO artifact_versions VALUES (1, 1, 'plan', 1, '{}', 'n', 'model', 'now');
        INSERT INTO artifact_versions VALUES (2, 1, 'tests', 1, 'code', NULL, 'tester', 'now');
    """)
    conn.close()

    db.init_db()
    db.init_db()  # running twice is fine
    assert db.get_version(1, "plan", 1)["note"] == "n"
    assert db.get_version(1, "tests", 1)["plan_version"] is None
    saved = db.save_version(1, "page_object", "po", source="generator", plan_version=1)
    assert saved["source"] == "generator" and saved["plan_version"] == 1
    with pytest.raises(ValueError):
        db.save_version(1, "tests", "x", source="robot")


# ---------- Step 4: runs ----------

def test_run_lifecycle_and_review():
    plan = db.create_plan("insp")
    db.save_version(plan["id"], "page_object", "po")
    db.save_version(plan["id"], "tests", "t")
    run = db.create_run(plan["id"], 1, 1, target="https://x.test/", selected=["test_a"])
    assert run["status"] == "approved" and run["selected"] == ["test_a"] and run["blocked"] == []
    assert db.start_run(run["id"])["status"] == "running"
    db.add_run_result(run["id"], "test_a", "failed", 1.0, "boom", "test_a.png", case_id="TC1",
                      details="trace", video="test_a.webm")
    done = db.finish_run(run["id"], "finished", 2.5, blocked=["https://evil.test/"])
    assert done["status"] == "finished" and done["blocked"] == ["https://evil.test/"] and done["duration_s"] == 2.5
    result = done["results"][0]
    assert (result["case_id"], result["details"], result["video"]) == ("TC1", "trace", "test_a.webm")

    reviewed = db.review_result(run["id"], "test_a", "real_failure", "known bug")
    assert reviewed["review"] == "real_failure" and reviewed["reviewed_at"]
    with pytest.raises(ValueError):
        db.review_result(run["id"], "test_a", "ignore")
    with pytest.raises(LookupError):
        db.review_result(run["id"], "test_b", "revised")
    with pytest.raises(ValueError):
        db.finish_run(run["id"], "running")
    assert db.list_runs(plan["id"])[0]["failed"] == 1


def test_init_db_adds_run_columns_to_an_old_database(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    monkeypatch.setattr(db, "DB_PATH", path)
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE runs (id INTEGER PRIMARY KEY, plan_id INTEGER NOT NULL, page_object_version INTEGER NOT NULL,
            tests_version INTEGER NOT NULL, status TEXT NOT NULL, approved_at TEXT NOT NULL,
            started_at TEXT, finished_at TEXT, duration_s REAL);
        CREATE TABLE run_results (id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL, test_name TEXT NOT NULL,
            outcome TEXT NOT NULL, duration_s REAL, message TEXT, screenshot TEXT);
        INSERT INTO runs VALUES (1, 1, 1, 1, 'finished', 'now', NULL, NULL, 1.0);
        INSERT INTO run_results VALUES (1, 1, 'test_a', 'passed', 1.0, NULL, NULL);
    """)
    conn.close()
    db.init_db()
    run = db.get_run(1)
    assert run["target"] is None and run["results"][0]["review"] is None
