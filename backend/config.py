import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

RUNNER_URL = os.environ.get("RUNNER_URL", "http://localhost:8001")
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen2.5-coder:7b")

DATA_DIR = Path(os.environ.get("DATA_DIR", ROOT / "data"))
DB_PATH = Path(os.environ.get("DB_PATH", DATA_DIR / "assistant.db"))
FRONTEND_DIR = ROOT / "frontend"
