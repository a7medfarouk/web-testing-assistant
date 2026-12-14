"""Tests for the root Dashboard API and UI shell."""

from fastapi.testclient import TestClient

from backend import db, main
from backend.storage import save_inspection


def _make_inspection(url, title, element_count=3):
    return save_inspection({
        "url": url,
        "title": title,
        "scanned_at": "2026-12-14T18:00:00Z",
        "element_count": element_count,
        "elements": [],
        "warnings": [],
    })


def test_dashboard_empty():
    client = TestClient(main.app)
    r = client.get("/api/dashboard")
    assert r.status_code == 200
    body = r.json()
    assert body["summary"] == {
        "pages_tested": 0,
        "approved_plans": 0,
        "latest_passed": 0,
        "latest_total": 0,
        "repairs_applied": 0,
    }
    assert body["items"] == []
    assert body["page"] == 1
    assert body["total_pages"] == 1


def test_dashboard_ui_served():
    client = TestClient(main.app)
    html = client.get("/").text
    assert 'data-stage="dashboard"' in html
    assert 'id="stage-dashboard"' in html
    assert "dashboard.js" in html


def test_dashboard_summary_filters_pagination_and_rescan_exclusion():
    client = TestClient(main.app)

    # 1. Inspected-only page
    _make_inspection("https://example.com/signup", "Signup Page", 5)

    # 2. Approved plan with a passing run and an applied rescan
    id_login = _make_inspection("https://example.com/login", "Login Portal", 8)
    plan_login = db.create_plan(id_login, "Check valid and invalid login")
    db.save_version(plan_login["id"], "plan", '{"cases": [{"id": "TC1"}]}', source="model")
    db.approve_plan(plan_login["id"], 1)
    po = db.save_version(plan_login["id"], "page_object", "# po", source="generator", plan_version=1)
    ts = db.save_version(plan_login["id"], "tests", "# tests", source="model", plan_version=1)
    run_ok = db.create_run(plan_login["id"], po["version"], ts["version"])
    db.add_run_result(run_ok["id"], "test_tc1", "passed", duration_s=1.2)
    db.finish_run(run_ok["id"], "finished", duration_s=1.2)

    # Rescan for Login Portal (applied): should NOT show up as its own card
    id_rescan = _make_inspection("https://example.com/login", "Login Portal v2", 9)
    rescan = db.create_rescan(plan_login["id"], id_login, id_rescan, {"items": []})
    db.apply_rescan(rescan["id"], {}, {}, {"changes": [], "kept": []}, po["version"])

    # 3. Draft plan with a failing run and an open rescan
    id_checkout = _make_inspection("https://example.com/checkout", "Checkout Form", 12)
    plan_co = db.create_plan(id_checkout, "Verify promo code")
    db.save_version(plan_co["id"], "plan", '{"cases": [{"id": "TC1"}]}', source="model")
    po2 = db.save_version(plan_co["id"], "page_object", "# po2", source="generator", plan_version=1)
    ts2 = db.save_version(plan_co["id"], "tests", "# tests2", source="model", plan_version=1)
    run_fail = db.create_run(plan_co["id"], po2["version"], ts2["version"])
    db.add_run_result(run_fail["id"], "test_tc1", "failed", duration_s=0.9, message="boom")
    db.finish_run(run_fail["id"], "finished", duration_s=0.9)
    id_rescan2 = _make_inspection("https://example.com/checkout", "Checkout Form v2", 12)
    db.create_rescan(plan_co["id"], id_checkout, id_rescan2, {"items": []})

    # Full dashboard (page_size=2 -> 2 pages for 3 non-rescan inspections)
    r = client.get("/api/dashboard?page=1&page_size=2")
    assert r.status_code == 200
    body = r.json()
    assert body["summary"] == {
        "pages_tested": 3,
        "approved_plans": 1,
        "latest_passed": 1,
        "latest_total": 2,
        "repairs_applied": 1,
    }
    assert body["total"] == 3
    assert body["total_pages"] == 2
    assert len(body["items"]) == 2
    assert body["counts"] == {"all": 3, "approved": 1, "failing": 1, "needs_repair": 2}

    # Page 2 has the remaining 1 item
    r2 = client.get("/api/dashboard?page=2&page_size=2")
    assert len(r2.json()["items"]) == 1

    # Search by goal
    rs = client.get("/api/dashboard?q=promo")
    assert rs.json()["total"] == 1
    assert rs.json()["items"][0]["inspection_id"] == id_checkout

    # Status filters
    assert client.get("/api/dashboard?status=approved").json()["total"] == 1
    login_item = client.get("/api/dashboard?status=approved").json()["items"][0]
    assert login_item["inspection_id"] == id_login
    assert login_item["screenshot_id"] == id_rescan
    assert login_item["maintenance"]["repairs_applied"] == 1

    assert client.get("/api/dashboard?status=failing").json()["total"] == 1
    assert client.get("/api/dashboard?status=bad").status_code == 400
