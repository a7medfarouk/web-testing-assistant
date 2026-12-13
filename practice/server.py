"""Practice site: a login page in two versions, to demo rescans and locator repairs.

Run it locally:

    uv run uvicorn practice.server:app --port 8002

Then inspect http://127.0.0.1:8002/ and switch versions at http://127.0.0.1:8002/admin
(or start it with PRACTICE_VERSION=2). The page URL stays the same, so a rescan sees
the changed page, as it would on a real site after a release.

What v2 changes on the login page (see docs/phase2-step5-maintenance.md):
- the username field's label is "User name" instead of "Username" and its id changed
  (name, placeholder and position kept): a locator change with clear evidence;
- the form button now says "Continue", and a new header button says "Sign in": the old
  "Sign in" locator still finds one button, but the wrong one. An ambiguous change;
- the "Remember me" checkbox is gone: a missing element;
- a "Create an account" link is new.
Both versions log in with demo / secret123 and show the same error otherwise.
"""
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, Response

PAGES = Path(__file__).parent / "pages"
VERSIONS = ("1", "2")
NO_CACHE = {"Cache-Control": "no-store"}

app = FastAPI(title="Practice site", docs_url=None, redoc_url=None, openapi_url=None)
state = {"version": os.environ.get("PRACTICE_VERSION", "1") if os.environ.get("PRACTICE_VERSION") in VERSIONS else "1"}


def _page(name):
    return HTMLResponse((PAGES / name).read_text(encoding="utf-8"), headers=NO_CACHE)


@app.get("/")
def login():
    return _page(f"login_v{state['version']}.html")


@app.get("/login.js")
def login_script():
    return Response((PAGES / "login.js").read_text(encoding="utf-8"), media_type="text/javascript", headers=NO_CACHE)


@app.get("/account")
def account():
    return _page("account.html")


@app.get("/admin")
def admin():
    html = (PAGES / "admin.html").read_text(encoding="utf-8").replace("{{version}}", state["version"])
    return HTMLResponse(html, headers=NO_CACHE)


@app.post("/admin/version/{version}")
def set_version(version: str):
    if version not in VERSIONS:
        raise HTTPException(status_code=404, detail="Unknown version.")
    state["version"] = version
    return RedirectResponse("/admin", status_code=303)


@app.get("/admin/version")
def get_version():
    return {"version": state["version"]}
