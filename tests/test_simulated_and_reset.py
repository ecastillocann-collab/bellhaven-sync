"""Dry-run approvals stay open as `simulated`, and --reset-db deletes only the selected database."""
import json
import os
import subprocess
import sys

import httpx
from fastapi.testclient import TestClient

from conftest import FIX, ROOT, make_settings
from mock_crm import MockCRM
from bellhaven_sync import db
from bellhaven_sync.app import create_app
from bellhaven_sync.sync_service import export_report, run_sync

MARIETTA = "001A34WFSUYHCRBLFT"
PORTSMOUTH = "001CF3LDWVRGL09P4F"


def _client(tmp_path, mode, transport):
    """App on the shared tmp DB, so dry-run and live clients see the same proposals."""
    return TestClient(create_app(make_settings(tmp_path, mode), crm_transport=transport, fixtures_dir=str(FIX)))


def _sync(c):
    r = c.post("/api/sync", json={"source": "fixtures"})
    assert r.status_code == 200, r.text
    return r.json()


def _marietta(c):
    return next(p for p in c.get("/api/proposals").json()
                if p["category"] == "chow_split" and MARIETTA in p["target_account_ids"])


def _approve(c, pid):
    r = c.post(f"/api/proposals/{pid}/approve", json={})
    assert r.status_code == 200, r.text
    return r.json()


def _events(c, pid):
    return [(a["event"], a["mode"]) for a in c.get("/api/audit").json() if a["proposal_id"] == pid]


def test_simulated_then_live_approve_executes_writes(tmp_path):
    mock = MockCRM()
    dry, live = (_client(tmp_path, m, mock.transport()) for m in ("dry_run", "live"))
    _sync(dry)
    pid = _marietta(dry)["id"]
    assert _approve(dry, pid)["status"] == "simulated"
    assert mock.writes == []
    assert _events(dry, pid) == [("simulated", "dry_run")]

    res = _approve(live, pid)
    assert res["status"] == "approved" and res["execution"]["mode"] == "live"
    assert [m for m, _, _ in mock.writes] == ["POST", "PATCH"]
    new_id = res["execution"]["captured"]["created_account_id"]
    assert new_id in mock.accounts
    assert mock.accounts[MARIETTA]["chow_current_account"] == new_id
    assert "DRYRUN" not in json.dumps(mock.writes) + json.dumps(res["execution"])
    assert _events(live, pid) == [("approved", "live"), ("simulated", "dry_run")]
    assert _approve(live, pid) == res
    assert _approve(dry, pid) == res
    assert len(mock.writes) == 2
    assert _events(live, pid) == [("approved", "live"), ("simulated", "dry_run")]


def test_simulated_counts_as_open(tmp_path):
    c = _client(tmp_path, "dry_run", MockCRM().transport())
    _sync(c)
    before = c.get("/api/status").json()["pending_by_category"]
    _approve(c, _marietta(c)["id"])
    st = c.get("/api/status").json()
    assert st["by_status"] == {"pending": 26, "simulated": 1}
    assert st["pending_by_category"] == before
    conn = db.connect(tmp_path / "test.db")
    paths = export_report(conn, tmp_path / "reports", "dry_run")
    conn.close()
    with open(paths["json"], encoding="utf-8") as f:
        report = json.load(f)
    assert report["pending_count"] == 27 and report["simulated_count"] == 1


def test_reapproving_simulated_in_dry_run_is_a_noop(tmp_path):
    mock = MockCRM()
    c = _client(tmp_path, "dry_run", mock.transport())
    _sync(c)
    pid = _marietta(c)["id"]
    first = _approve(c, pid)
    assert _approve(c, pid) == first
    assert _events(c, pid) == [("simulated", "dry_run")]
    assert mock.writes == []


def test_simulated_can_be_rejected(tmp_path):
    mock = MockCRM()
    c = _client(tmp_path, "dry_run", mock.transport())
    _sync(c)
    pid = _marietta(c)["id"]
    _approve(c, pid)
    assert c.post(f"/api/proposals/{pid}/reject", json={}).json()["status"] == "rejected"
    assert _approve(c, pid)["status"] == "rejected"
    assert mock.writes == []


def test_resync_keeps_simulated_applicable(tmp_path):
    mock = MockCRM()
    dry, live = (_client(tmp_path, m, mock.transport()) for m in ("dry_run", "live"))
    _sync(dry)
    pid = _marietta(dry)["id"]
    _approve(dry, pid)
    for _ in range(2):
        stats = _sync(dry)["persistence"]
        assert stats["new"] == 0 and stats["superseded"] == 0 and stats["unchanged_simulated"] == 1
    assert len(dry.get("/api/proposals").json()) == 27
    assert _marietta(dry)["id"] == pid and _marietta(dry)["status"] == "simulated"
    assert _approve(live, pid)["status"] == "approved"
    assert len(mock.writes) == 2


def test_source_change_supersedes_simulated(tmp_path):
    s = make_settings(tmp_path)
    run_sync(s, snapshot_dir=FIX)
    c = _client(tmp_path, "dry_run", MockCRM().transport())
    pid = next(p["id"] for p in c.get("/api/proposals").json() if p["target_account_ids"] == [PORTSMOUTH])
    _approve(c, pid)
    snap = tmp_path / "snap"
    snap.mkdir()
    (snap / "website_locations.json").write_text((FIX / "website_locations.json").read_text())
    accts = json.loads((FIX / "crm_accounts.json").read_text())
    next(a for a in accts if a["account_id"] == PORTSMOUTH)["billing_zip"] = "45627"
    (snap / "crm_accounts.json").write_text(json.dumps(accts))
    run_sync(s, snapshot_dir=snap)
    rows = [p for p in c.get("/api/proposals").json() if p["target_account_ids"] == [PORTSMOUTH]]
    assert sorted(p["status"] for p in rows) == ["pending", "superseded"]


def test_dry_run_between_live_attempts_does_not_repeat_create(tmp_path):
    """Live create succeeds, live PATCH fails, a dry-run approve follows, then live finishes the job."""
    mock = MockCRM()
    failures = [True]

    def flaky(request):
        if request.method == "PATCH" and failures:
            failures.pop()
            return httpx.Response(500, json={"detail": "temporary"})
        return mock.handler(request)

    dry, live = (_client(tmp_path, m, httpx.MockTransport(flaky)) for m in ("dry_run", "live"))
    _sync(live)
    pid = _marietta(live)["id"]
    failed = _approve(live, pid)
    assert failed["status"] == "failed"
    new_id = failed["execution"]["captured"]["created_account_id"]
    assert _approve(dry, pid)["status"] == "simulated"
    assert _approve(live, pid)["status"] == "approved"
    assert [m for m, _, _ in mock.writes] == ["POST", "PATCH"]
    assert mock.accounts[MARIETTA]["chow_current_account"] == new_id


def _reset(db_path, *args):
    return subprocess.run([sys.executable, str(ROOT / "run.py"), *(args or ("--reset-db",))],
                          env={**os.environ, "DB_PATH": str(db_path)}, capture_output=True, text=True, timeout=60)


def test_reset_db_clears_only_selected_db(tmp_path):
    target, other = tmp_path / "demo.db", tmp_path / "real.db"
    for p in (target, other):
        conn = db.connect(p)
        db.log(conn, "marker")
        conn.commit()
        conn.close()
    sidecars = [tmp_path / f"demo.db{ext}" for ext in ("-journal", "-wal", "-shm")]
    for p in sidecars:
        p.write_bytes(b"")
    neighbour = tmp_path / "demo.db.bak"
    neighbour.write_text("keep")
    other_bytes = other.read_bytes()

    r = _reset(target)
    assert r.returncode == 0, r.stderr
    for p in [target, *sidecars]:
        assert not p.exists() and str(p) in r.stdout
    assert other.read_bytes() == other_bytes and neighbour.read_text() == "keep"
    conn = db.connect(target)
    assert db.list_audit(conn) == [] and db.list_proposals(conn) == []
    conn.close()

    assert _reset(target, "reset-db").returncode == 0
    assert not target.exists()


def test_reset_db_missing_file_and_non_sqlite(tmp_path):
    r = _reset(tmp_path / "absent.db")
    assert r.returncode == 0 and "nothing to reset" in r.stdout
    notes = tmp_path / "notes.txt"
    notes.write_text("this is not a database")
    assert _reset(notes).returncode == 1
    assert notes.exists()
