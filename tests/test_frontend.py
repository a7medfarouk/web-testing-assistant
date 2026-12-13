"""Checks on the frontend scripts (no browser needed).

The scripts in frontend/ are plain <script> files that share one global scope. Two
top-level declarations with the same name don't raise an error: the script loaded last
silently replaces the other. That broke the Run tab once (Step 6: history.js declared
renderHistory, which run.js already had), so every top-level name must be unique.
"""
import re
from collections import defaultdict
from pathlib import Path

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
DECLARATION = re.compile(r"^(?:async\s+)?function\s+([A-Za-z_$][\w$]*)|^(?:const|let|var|class)\s+([A-Za-z_$][\w$]*)",
                         re.MULTILINE)


def scripts():
    """The scripts index.html loads, in order."""
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    return [FRONTEND / name for name in re.findall(r'<script src="([\w.-]+\.js)"></script>', html)]


def test_index_loads_every_script():
    loaded = {p.name for p in scripts()}
    assert loaded == {p.name for p in FRONTEND.glob("*.js")}
    assert "history.js" in loaded and "run.js" in loaded


def test_top_level_names_are_declared_once_across_all_scripts():
    where = defaultdict(list)
    for path in scripts():
        for match in DECLARATION.finditer(path.read_text(encoding="utf-8")):
            where[match.group(1) or match.group(2)].append(path.name)
    clashes = {name: files for name, files in where.items() if len(files) > 1}
    assert clashes == {}, f"declared in more than one script (the last one wins silently): {clashes}"


def test_frontend_files_are_revalidated_on_every_load():
    from fastapi.testclient import TestClient

    from backend import main

    client = TestClient(main.app)
    for path in ("/", "/history.js", "/style.css"):
        response = client.get(path)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-cache"
    etag = client.get("/run.js").headers["etag"]
    assert client.get("/run.js", headers={"If-None-Match": etag}).status_code == 304
