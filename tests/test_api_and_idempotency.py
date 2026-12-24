import json

import httpx
from fastapi.testclient import TestClient

from conftest import FIX, PARENT, make_settings
from mock_crm import MockCRM
from bellhaven_sync import db
from bellhaven_sync.app import create_app
from bellhaven_sync.crm_client import CRMClient
from bellhaven_sync.sync_service import run_sync


def _app(tmp_path, mode, mock):
    s = make_settings(tmp_path, mode)
    app = create_app(s, crm_transport=mock.transport(), fixtures_dir=str(FIX))
    c = TestClient(app)
    r = c.post("/api/sync", json={"source": "fixtures"})
    assert r.status_code == 200, r.text
    return s, c, r.json()


def _find(client, category, target=None, slug=None):
    for p in client.get("/api/proposals").json():
        if p["category"] == category and (target is None or target in p["target_account_ids"]) \
                and (slug is None or p["website_slug"] == slug):
            return p
    raise AssertionError(f"proposal not found: {category} {target} {slug}")


def test_sync_endpoint_counts(tmp_path):
    mock = MockCRM()
    _, c, summary = _app(tmp_path, "dry_run", mock)
    assert summary["website_locations"] == 35 and summary["crm_accounts"] == 121
    assert summary["proposals_total"] == 27 and summary["confident_matches_noop"] == 16
    st = c.get("/api/status").json()
    assert st["mode"] == "dry_run" and st["dry_run"] is True
    assert st["by_status"] == {"pending": 27}
    assert st["pending_by_category"] == {"field_fix": 9, "duplicate": 5, "kettering": 1, "chow_split": 2,
                                        "reparent": 3, "create": 4, "missing_from_website": 3}
    assert mock.writes == []
    assert c.get("/").status_code == 200
    assert c.get("/static/app.js").status_code == 200


def test_dry_run_approve_sends_no_writes(tmp_path):
    mock = MockCRM()
    _, c, _ = _app(tmp_path, "dry_run", mock)
    for cat, target in [("chow_split", "001A34WFSUYHCRBLFT"), ("kettering", None), ("field_fix", "001CF3LDWVRGL09P4F"),
                        ("missing_from_website", "001SXSF4ELF0Z2LGDM")]:
        p = _find(c, cat, target)
        r = c.post(f"/api/proposals/{p['id']}/approve", json={"note": "ok"})
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "simulated"
        assert body["execution"]["mode"] == "dry_run"
        assert all(s["simulated"] for s in body["execution"]["steps"])
    chow = _find(c, "chow_split", "001A34WFSUYHCRBLFT")
    step2 = chow["execution"]["steps"][1]["request_body"]
    assert step2["chow_current_account"].startswith("DRYRUN-NEW-")
    assert mock.writes == []


def test_crm_client_dry_run_blocks_writes_directly():
    mock = MockCRM()
    cl = CRMClient("https://mock-crm.test/api/v1", "t", dry_run=True, transport=mock.transport())
    assert cl.create_account({"name": "x"})["simulated"] is True
    assert cl.update_account("001A34WFSUYHCRBLFT", {"note": "x"})["simulated"] is True
    assert mock.writes == []


def test_live_approve_chow_two_steps(tmp_path):
    mock = MockCRM()
    _, c, _ = _app(tmp_path, "live", mock)
    before_old = dict(mock.accounts["001U6RW32TY0WSXZZB"])
    p = _find(c, "chow_split", "001U6RW32TY0WSXZZB")
    res = c.post(f"/api/proposals/{p['id']}/approve", json={}).json()
    assert res["status"] == "approved"
    assert [(m, path) for m, path, _ in mock.writes] == [("POST", "/api/v1/accounts"),
                                                        ("PATCH", "/api/v1/accounts/001U6RW32TY0WSXZZB")]
    new_id = res["execution"]["captured"]["created_account_id"]
    post_body = mock.writes[0][2]
    assert post_body["parent_id"] == PARENT and post_body["name"] == "Bellhaven of Tiffin"
    patch_body = mock.writes[1][2]
    assert set(patch_body) == {"chow_current_account", "note"}
    assert patch_body["chow_current_account"] == new_id
    old = mock.accounts["001U6RW32TY0WSXZZB"]
    assert old["parent_id"] == before_old["parent_id"] and old["status"] == before_old["status"]
    assert old["chow_current_account"] == new_id
    assert mock.accounts[new_id]["parent_id"] == PARENT


def test_live_approve_kettering_create_then_three_links(tmp_path):
    mock = MockCRM()
    _, c, _ = _app(tmp_path, "live", mock)
    p = _find(c, "kettering")
    res = c.post(f"/api/proposals/{p['id']}/approve", json={}).json()
    assert res["status"] == "approved"
    assert [m for m, _, _ in mock.writes] == ["POST", "PATCH", "PATCH", "PATCH"]
    new_id = res["execution"]["captured"]["created_account_id"]
    patched = {path.rsplit("/", 1)[-1] for _, path, _ in mock.writes[1:]}
    assert patched == {"0016KTS1UAWBRXS09J", "001WR41PYNWXCAE2X4", "001B7XZAA3AFALS9GP"}
    for aid in patched:
        assert mock.accounts[aid]["duplicate_of_account"] == new_id
        assert mock.accounts[aid]["status"] == "Inactive"


def test_live_approve_duplicate_and_reparent(tmp_path):
    mock = MockCRM()
    _, c, _ = _app(tmp_path, "live", mock)
    d = _find(c, "duplicate", "0011AB44D05WLA9HTX")
    assert c.post(f"/api/proposals/{d['id']}/approve", json={}).json()["status"] == "approved"
    assert mock.writes[-1][2]["duplicate_of_account"] == "001U1750VLVJAGG1S5"
    assert mock.accounts["0011AB44D05WLA9HTX"]["status"] == "Inactive"
    z = _find(c, "reparent", "001H1JMVZWP46D5VUF")
    assert c.post(f"/api/proposals/{z['id']}/approve", json={}).json()["status"] == "approved"
    assert mock.accounts["001H1JMVZWP46D5VUF"]["parent_id"] == PARENT
    assert mock.accounts["001H1JMVZWP46D5VUF"]["name"] == "Bellhaven of Zanesville"


def test_sandusky_needs_review_success(tmp_path):
    mock = MockCRM()
    _, c, _ = _app(tmp_path, "live", mock)
    p = _find(c, "missing_from_website", "001SXSF4ELF0Z2LGDM")
    res = c.post(f"/api/proposals/{p['id']}/approve", json={}).json()
    assert res["status"] == "approved"
    assert mock.accounts["001SXSF4ELF0Z2LGDM"]["status"] == "Needs Review"
    assert "Millstone" in mock.accounts["001SXSF4ELF0Z2LGDM"]["note"]


def test_sandusky_422_surfaces_error_then_note_only_fallback(tmp_path):
    mock = MockCRM(reject_needs_review=True)
    _, c, _ = _app(tmp_path, "live", mock)
    p = _find(c, "missing_from_website", "001SXSF4ELF0Z2LGDM")
    res = c.post(f"/api/proposals/{p['id']}/approve", json={}).json()
    assert res["status"] == "failed"
    step = res["execution"]["steps"][-1]
    assert step["status_code"] == 422
    assert "Active" in json.dumps(step["response"])
    assert "status" not in step["fallback_available"]
    assert mock.accounts["001SXSF4ELF0Z2LGDM"]["status"] == "Active"
    res2 = c.post(f"/api/proposals/{p['id']}/approve", json={"fallback": True}).json()
    assert res2["status"] == "approved"
    last = res2["execution"]["steps"][-1]
    assert last["used_fallback"] is True and "status" not in last["request_body"]
    assert mock.accounts["001SXSF4ELF0Z2LGDM"]["status"] == "Active"
    assert "Millstone" in mock.accounts["001SXSF4ELF0Z2LGDM"]["note"]


def test_reject_makes_zero_crm_writes(tmp_path):
    mock = MockCRM()
    _, c, _ = _app(tmp_path, "live", mock)
    for p in c.get("/api/proposals").json():
        r = c.post(f"/api/proposals/{p['id']}/reject", json={"note": "no"})
        assert r.status_code == 200 and r.json()["status"] == "rejected"
    assert mock.writes == []
    audit = c.get("/api/audit").json()
    assert sum(1 for a in audit if a["event"] == "rejected") == 27


def test_deciding_twice_returns_existing_result(tmp_path):
    mock = MockCRM()
    _, c, _ = _app(tmp_path, "live", mock)
    p = _find(c, "create", slug="bellhaven-of-batavia")
    first = c.post(f"/api/proposals/{p['id']}/approve", json={})
    assert first.status_code == 200 and first.json()["status"] == "approved"
    for action in ("approve", "reject"):
        again = c.post(f"/api/proposals/{p['id']}/{action}", json={"note": "again"})
        assert again.status_code == 200 and again.json() == first.json()
    assert len(mock.writes) == 1


def test_rerun_is_idempotent_after_decisions(tmp_path):
    mock = MockCRM()
    s, c, _ = _app(tmp_path, "dry_run", mock)
    a = _find(c, "chow_split", "001A34WFSUYHCRBLFT")
    b = _find(c, "create", slug="amberly-manor")
    c.post(f"/api/proposals/{a['id']}/approve", json={})
    c.post(f"/api/proposals/{b['id']}/reject", json={})
    for _ in range(2):
        summary = c.post("/api/sync", json={"source": "fixtures"}).json()
        assert summary["persistence"]["new"] == 0
        assert summary["persistence"]["already_decided"] == 1
        assert summary["persistence"]["unchanged_simulated"] == 1
    rows = c.get("/api/proposals").json()
    assert len(rows) == 27
    statuses = {r["id"]: r["status"] for r in rows}
    assert statuses[a["id"]] == "simulated" and statuses[b["id"]] == "rejected"
    assert sum(1 for v in statuses.values() if v == "pending") == 25


def test_source_change_reopens_as_new_proposal(tmp_path):
    s = make_settings(tmp_path, "dry_run")
    run_sync(s, snapshot_dir=FIX)
    conn = db.connect(s.db_path)
    target = [p for p in db.list_proposals(conn) if p["target_account_ids"] == ["001CF3LDWVRGL09P4F"]][0]
    db.set_decision(conn, target["id"], "rejected", "keep")
    conn.close()
    again = run_sync(s, snapshot_dir=FIX)
    assert again["persistence"]["new"] == 0
    snap = tmp_path / "snap"
    snap.mkdir()
    (snap / "website_locations.json").write_text((FIX / "website_locations.json").read_text())
    accts = json.loads((FIX / "crm_accounts.json").read_text())
    for a in accts:
        if a["account_id"] == "001CF3LDWVRGL09P4F":
            a["billing_zip"] = "45627"
    (snap / "crm_accounts.json").write_text(json.dumps(accts))
    changed = run_sync(s, snapshot_dir=snap)
    assert changed["persistence"]["new"] == 1
    conn = db.connect(s.db_path)
    portsmouth = [p for p in db.list_proposals(conn) if p["target_account_ids"] == ["001CF3LDWVRGL09P4F"]]
    assert sorted(p["status"] for p in portsmouth) == ["pending", "rejected"]
    conn.close()


def test_partial_failure_resume_does_not_repeat_create(tmp_path):
    mock = MockCRM()
    fail_once = {"n": 0}
    inner = mock.handler

    def flaky(request):
        if request.method == "PATCH" and request.url.path.endswith("001A34WFSUYHCRBLFT") and fail_once["n"] == 0:
            fail_once["n"] += 1
            mock.writes.append(("PATCH", request.url.path, json.loads(request.content)))
            return httpx.Response(500, json={"detail": "temporary"})
        return inner(request)

    s = make_settings(tmp_path, "live")
    c = TestClient(create_app(s, crm_transport=httpx.MockTransport(flaky), fixtures_dir=str(FIX)))
    c.post("/api/sync", json={"source": "fixtures"})
    p = _find(c, "chow_split", "001A34WFSUYHCRBLFT")
    assert c.post(f"/api/proposals/{p['id']}/approve", json={}).json()["status"] == "failed"
    res = c.post(f"/api/proposals/{p['id']}/approve", json={}).json()
    assert res["status"] == "approved"
    assert sum(1 for m, _, _ in mock.writes if m == "POST") == 1
    assert mock.accounts["001A34WFSUYHCRBLFT"]["chow_current_account"] == res["execution"]["captured"]["created_account_id"]
