import base64
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from backend.config import DATA_DIR

INSPECTIONS_DIR = DATA_DIR / "inspections"
RUNS_DIR = DATA_DIR / "runs"  # failure screenshots: runs/<run id>/<test name>.png
MODEL_LOG = DATA_DIR / "model_calls.jsonl"


def save_inspection(result):
    """Save an inspection as a JSON file (and its screenshot as PNG). Returns its id."""
    INSPECTIONS_DIR.mkdir(parents=True, exist_ok=True)
    host = re.sub(r"[^A-Za-z0-9.-]+", "_", urlparse(result["url"]).netloc) or "page"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    inspection_id = f"{host}_{stamp}"

    png = result.pop("screenshot_png", None)
    result["has_screenshot"] = png is not None
    if png:
        (INSPECTIONS_DIR / f"{inspection_id}.png").write_bytes(base64.b64decode(png))

    path = INSPECTIONS_DIR / f"{inspection_id}.json"
    path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    return inspection_id


def _file(inspection_id, extension):
    """Path of a saved inspection file, or None if the id is unsafe or unknown."""
    if Path(inspection_id).name != inspection_id or inspection_id.startswith("."):
        return None
    path = INSPECTIONS_DIR / f"{inspection_id}.{extension}"
    return path if path.is_file() else None


def load_inspection(inspection_id):
    """Return the saved inspection, or None if the id is unknown."""
    path = _file(inspection_id, "json")
    if path is None:
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def screenshot_path(inspection_id):
    """Path of the inspection's screenshot, or None if there is none."""
    return _file(inspection_id, "png")


def list_inspections():
    """Saved inspections, newest first: id, url, title, time and element count."""
    if not INSPECTIONS_DIR.is_dir():
        return []
    found = []
    for path in INSPECTIONS_DIR.glob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        found.append({"inspection_id": path.stem, "url": data.get("url"), "title": data.get("title"),
                      "scanned_at": data.get("scanned_at"),
                      "element_count": data.get("element_count", len(data.get("elements", [])))})
    return sorted(found, key=lambda i: (i["scanned_at"] or "", i["inspection_id"]), reverse=True)


SCREENSHOT_NAME = re.compile(r"^test_[A-Za-z0-9_]{1,100}\.png$")


def save_run_screenshot(run_id, test_name, png_base64):
    """Save a failure screenshot of one test in a run. Returns its file name."""
    name = f"{test_name}.png"
    if not SCREENSHOT_NAME.match(name):
        raise ValueError(f"Not a valid test name: {test_name!r}")
    folder = RUNS_DIR / str(int(run_id))
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(base64.b64decode(png_base64))
    return name


def run_screenshot_path(run_id, name):
    """Path of a run's screenshot, or None if the name is unsafe or unknown."""
    if not SCREENSHOT_NAME.match(name or ""):
        return None
    path = RUNS_DIR / str(int(run_id)) / name
    return path if path.is_file() else None


def log_model_call(record):
    """Append one model call (tokens, timing, ...) to the usage log."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    record = {"time": datetime.now(timezone.utc).isoformat(timespec="seconds"), **record}
    with MODEL_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
