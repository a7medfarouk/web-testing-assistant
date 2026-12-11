# Phase 2 · Step 1: Storage and workflow skeleton

**Goal:** give Phase 2 a place to keep test plans, every version of the test cases and code, and test runs. Later steps (test design, code generation, execution, maintenance, version diff/restore) all build on this.

**Status:** done and tested (28 automated tests pass, plus an HTTP check of every endpoint against the running backend).

---

## 1. Summary of changes

| File | Change | Lines |
|---|---|---|
| `backend/db.py` | **New.** SQLite storage: schema, plans, versions, diff, restore, runs | +264 |
| `backend/config.py` | Added `DB_PATH` | +1 |
| `backend/main.py` | Creates the database on startup; 8 new `/api/plans…` endpoints | +102 |
| `frontend/index.html` | Stage bar in the header | +7 |
| `frontend/style.css` | Header layout and stage bar styles | +18 / −1 |
| `tests/conftest.py` | **New.** Gives every test its own temporary data folder and database | +26 |
| `tests/test_db.py` | **New.** 14 tests for `backend/db.py` | +155 |
| `tests/test_api.py` | **New.** 14 tests for the API (new endpoints and the existing ones) | +172 |
| `pyproject.toml` | `pytest` added as a dev-only dependency | +5 |
| `uv.lock` | Lock file updated for pytest and its dependencies | +69 |
| `.gitignore` | `data/assistant.db*` is not tracked | +3 |
| `README.md` | Storage row, `DATA_DIR`/`DB_PATH` settings, saved data, how to run the tests, status, layout | +16 / −3 |
| `architecture.md` | Storage row and storage paragraph | 2 lines changed |
| `docs/phase2-step1-storage.md` | **New.** This document | — |

Not changed: the runner, `backend/storage.py`, `backend/model_client.py`, `frontend/app.js`, Docker files. The existing endpoints (`/api/inspect`, `/api/summarize`, screenshot) behave exactly as before.

No new runtime dependency: SQLite and `difflib` are part of Python. `pytest` is dev-only, so the Docker image (`uv sync --no-dev`) does not include it.

---

## 2. Database (`backend/db.py`)

**File:** `data/assistant.db` by default (setting `DB_PATH`). Created automatically when the backend starts (`db.init_db()` in `main.py`). Running it again is safe: tables are only created if missing.

Inspections are **not** moved into the database. They stay as JSON + PNG files in `data/inspections/`, and plans refer to them by `inspection_id`.

### Tables

**`plans`**: one test plan for one inspection and goal.

| Column | Type | Meaning |
|---|---|---|
| `id` | integer, primary key | Plan id |
| `inspection_id` | text, required | The saved inspection the plan is based on |
| `goal` | text | The tester's testing goal |
| `status` | `draft` / `approved` | Approval state (gate G1 uses this in Step 2) |
| `created_at`, `updated_at` | text (UTC, ISO 8601) | Timestamps; `updated_at` also changes when a version is saved |

**`artifact_versions`**: every saved version of a plan's artifacts.

| Column | Type | Meaning |
|---|---|---|
| `id` | integer, primary key | Row id |
| `plan_id` | integer → `plans.id` | Owning plan (deleted with the plan) |
| `kind` | `plan` / `page_object` / `tests` | Which artifact: the test cases, the POM class, or the test file |
| `version` | integer | 1, 2, 3 … counted separately per plan and kind |
| `content` | text | The full content of that version |
| `note` | text | Optional note, e.g. "clearer expected result" |
| `source` | `model` / `tester` / `restore` / `repair` | Who produced it |
| `created_at` | text | Timestamp |

The pair (`plan_id`, `kind`, `version`) is unique. `kind` and `source` are checked by the database itself, so bad values are refused even by direct SQL.

**`runs`**: one approved run of specific code versions (used from Step 4).

| Column | Meaning |
|---|---|
| `id`, `plan_id` | Run id and plan |
| `page_object_version`, `tests_version` | Exactly which code versions were approved and run |
| `status` | `approved` / `running` / `finished` / `error` |
| `approved_at`, `started_at`, `finished_at`, `duration_s` | Timing (test time, kept apart from model time) |

**`run_results`**: one row per test in a run: `test_name`, `outcome` (`passed` / `failed` / `error` / `skipped`), `duration_s`, `message` (failure details), `screenshot` (file name).

### Design decisions

- **Test cases live inside the `plan` version as JSON**, not in a table of their own. A whole plan is then one text that can be diffed, restored and approved as a unit. Step 2 defines the case format.
- **Versions are never overwritten or deleted.** Saving always adds the next number.
- **Restore = copy.** Restoring version 1 saves its content as a new version (e.g. v3) with `source = restore` and the note "Restored from version 1". Versions 1 and 2 both stay.
- **Diff** uses Python's `difflib` and returns a standard unified diff (`--- plan v1` / `+++ plan v2`, lines starting with `-` and `+`).
- **One connection per call**, opened and closed by `_connect()`, with foreign keys switched on. This is simple and safe with FastAPI's thread pool.

### Functions

| Function | What it does | Errors |
|---|---|---|
| `init_db()` | Creates the tables if missing | — |
| `create_plan(inspection_id, goal=None)` | New `draft` plan, returned as a dict | — |
| `get_plan(plan_id)` | The plan, or `None` | — |
| `list_plans(inspection_id=None)` | All plans newest first, optionally for one inspection | — |
| `set_plan_status(plan_id, status)` | `draft` or `approved` | `ValueError` for other values |
| `save_version(plan_id, kind, content, source="tester", note=None)` | Adds the next version; returns it | `ValueError` bad kind/source, `LookupError` unknown plan |
| `get_version(plan_id, kind, version)` | One version with content, or `None` | — |
| `latest_version(plan_id, kind)` | Newest version, or `None` | — |
| `list_versions(plan_id, kind)` | History (version, note, source, time), no content | `ValueError` bad kind |
| `restore_version(plan_id, kind, version)` | Saves the old content as a new version | `LookupError` unknown version |
| `diff_versions(plan_id, kind, a, b)` | Unified diff text from a to b (empty if equal) | `LookupError` unknown version |
| `create_run(plan_id, page_object_version, tests_version)` | New run with status `approved` | `LookupError` unknown plan or version |
| `add_run_result(run_id, test_name, outcome, duration_s=None, message=None, screenshot=None)` | Stores one test result | `ValueError` bad outcome, `LookupError` unknown run |
| `get_run(run_id)` | The run with its `results` list, or `None` | — |

Constants: `KINDS`, `SOURCES`, `PLAN_STATUSES`, `RUN_STATUSES`, `OUTCOMES`.

---

## 3. API (`backend/main.py`)

All return JSON. Errors: `404` unknown plan/inspection/version, `400` unknown `kind`, `422` missing fields.

| Method and path | Body / query | Returns |
|---|---|---|
| `POST /api/plans` | `{"inspection_id": "...", "goal": "..."}` | The new draft plan. `404` if the inspection doesn't exist |
| `GET /api/plans` | `?inspection_id=...` (optional) | List of plans, newest first |
| `GET /api/plans/{id}` | — | The plan plus `latest: {plan, page_object, tests}` (each a version or `null`) |
| `POST /api/plans/{id}/versions` | `{"kind": "plan", "content": ..., "note": "..."}` | The new version (`source` = `tester`) |
| `GET /api/plans/{id}/versions` | `?kind=plan` | Version history |
| `GET /api/plans/{id}/versions/{kind}/{n}` | — | One version with content |
| `GET /api/plans/{id}/diff` | `?kind=plan&a=1&b=2` | `{"kind", "a", "b", "diff"}` |
| `POST /api/plans/{id}/versions/{kind}/{n}/restore` | — | The new version created from version n |

`content` may be text (code) or a JSON object/list (a test plan). Objects are stored as indented JSON, so diffs show one change per line.

**Example** (from the real backend, plan based on the Login Portal inspection):

```
POST /api/plans/1/versions   {"kind":"plan","content":{"cases":[...,"expected":"error shown"]},"note":"first draft"}       → version 1
POST /api/plans/1/versions   {"kind":"plan","content":{"cases":[...,"expected":"alert says validation failed"]}}        → version 2
GET  /api/plans/1/diff?kind=plan&a=1&b=2
--- plan v1
+++ plan v2
@@ -7,7 +7,7 @@
-      "expected": "error shown"
+      "expected": "alert says validation failed"
POST /api/plans/1/versions/plan/1/restore   → version 3, source "restore", note "Restored from version 1"
```

The approve endpoints, the model-generated plans and the run endpoints come in Steps 2 to 4 and will use these functions.

---

## 4. UI

A stage bar next to the title: **Inspect · Plan · Code · Run · Maintain**.

- **Inspect** is active and shows the existing screen, unchanged.
- **Plan, Code, Run, Maintain** are greyed out with the tooltip "Coming next". Each one is switched on in the step that builds it.

Only HTML and CSS changed. `app.js` is unchanged, because the bar has no behaviour yet.

---

## 5. Tests

Run with:

```bash
uv sync          # once, installs pytest
uv run pytest
```

`tests/conftest.py` points `DATA_DIR`, `DB_PATH` and the inspection folder at a fresh temporary folder for **every** test, so tests never touch the real `data/` folder or each other. The runner and Ollama are replaced by fakes, so the tests need no browser, no network and no model.

**`tests/test_db.py`** (14 tests)
- the four tables are created; `init_db` can run twice
- create/get/list plans (newest first, filter by inspection); unknown plan → `None`
- plan status draft ↔ approved; invalid status refused
- version numbers count per kind and per plan; `source` and `note` stored; `latest_version`
- version history without content
- bad kind, bad source and unknown plan refused
- restore creates a new version and keeps the old ones; unknown version refused
- diff shows removed/added lines; equal versions give an empty diff; unknown version refused
- runs store results in order with all fields; unknown run → `None`
- runs refuse unknown plans, missing code versions, bad outcomes, unknown runs
- the database itself blocks an unknown kind and a duplicate version number

**`tests/test_api.py`** (14 tests)
- existing endpoints still work: inspect saves JSON + PNG and serves the screenshot; runner errors passed on; runner down → `502`; unknown or unsafe screenshot id → `404`; summarize uses only the selected elements, logs the call, refuses unknown elements/inspections; the UI page is served with the stage bar
- new endpoints: create plan (and `404` without a real inspection); list and filter; get with latest versions; save text and JSON content; bad kind `400`, unknown plan `404`, missing content `422`; history and single version; diff; restore; `404`/`400` cases for both

**Results**
- `uv run pytest` → **28 passed** (Python 3.14.6, the project's locked dependencies).
- Real-server check: started `uvicorn backend.main:app`, then over HTTP: served the UI with the stage bar, served a saved screenshot, created a plan for a real saved inspection, saved two plan versions, listed the history, diffed them, restored version 1 (→ version 3), read the plan's latest versions, filtered plans by inspection, and got `404` for an unknown inspection.
- Live check on your machine: see the section below.

---

## 6. Notes and limits

- **OneDrive:** SQLite in a folder that OneDrive syncs can sometimes be locked during a sync. If you see "database is locked", set `DB_PATH` to a folder outside OneDrive.
- **Not in git:** `data/assistant.db` is ignored. To hand in approved plans, generated code and runs, Step 8 will export them to files.
- **No UI for plans yet:** Step 1 only adds storage and the API. The Plan, Code, Run and Maintain screens come in Steps 2 to 6.
- **Docker:** the database lands in `./data`, which is already mounted into the backend container, so it survives restarts.

---

## 7. How the next steps use this

| Step | Uses |
|---|---|
| 2. Test design | `create_plan`, `save_version(kind="plan", source="model"/"tester")`, `set_plan_status("approved")` (G1) |
| 3. Code generation | `save_version(kind="page_object"/"tests")`, `diff_versions` for code review |
| 4. Execution | `create_run` (G2), `add_run_result`, `get_run` |
| 5. Maintenance | `save_version(kind="page_object", source="repair")` (G3) |
| 6. Versioning UI | `list_versions`, `diff_versions`, `restore_version` |
