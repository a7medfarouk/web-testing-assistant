"""Shared test setup: every test gets its own empty data folder and database."""
import os
import sys
import tempfile
from pathlib import Path

# Make `backend` importable, and keep the import-time database out of the real data folder.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
_tmp = tempfile.mkdtemp(prefix="wta-tests-")
os.environ["DATA_DIR"] = _tmp
os.environ["DB_PATH"] = os.path.join(_tmp, "assistant.db")

import pytest  # noqa: E402

from backend import db, storage  # noqa: E402


@pytest.fixture(autouse=True)
def isolated_data(tmp_path, monkeypatch):
    """Point the database and the inspection files at a fresh temporary folder."""
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "assistant.db")
    monkeypatch.setattr(storage, "DATA_DIR", tmp_path)
    monkeypatch.setattr(storage, "INSPECTIONS_DIR", tmp_path / "inspections")
    monkeypatch.setattr(storage, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(storage, "MODEL_LOG", tmp_path / "model_calls.jsonl")
    db.init_db()
    return tmp_path
