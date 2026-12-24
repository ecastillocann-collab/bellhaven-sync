"""Approve/reject are idempotent on the server, including under concurrency and after a crash. Mock CRM only."""
import json
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from fastapi.testclient import TestClient

from conftest import FIX, make_settings
from mock_crm import MockCRM
from bellhaven_sync import db
from bellhaven_sync.app import create_app

MARIETTA = "001A34WFSUYHCRBLFT"
LONG_AGO = "2020-01-01T00:00:00+00:00"


def _client(tmp_path, transport, mode="live", **kw):
    c = TestClient(create_app(make_settings(tmp_path, mode), crm_transport=transport, fixtures_dir=str(FIX)), **kw)
    assert c.post("/api/sync", json={"source": "fixtures"}).status_code == 200
    return c


def _chow_id(c):
    return next(p["id"] for p in c.get("/api/proposals").json()
                if p["category"] == "chow_split" and MARIETTA in p["target_account_ids"])


def _decide(c, pid, action="approve", note=""):
    r = c.post(f"/api/proposals/{pid}/{action}", json={"note": note})
    assert r.status_code == 200, r.text
    return r.json()


def _methods(mock):
    return [m for m, _, _ in mock.writes]


def _events(c, pid):
    return [a["event"] for a in c.get("/api/audit").json() if a["proposal_id"] == pid]


def _sql(tmp_path, query, args=()):
    conn = db.connect(tmp_path / "test.db")
    conn.execute(query, args)
    conn.commit()
    conn.close()


def test_sequential_double_approve_writes_once(tmp_path):
    mock = MockCRM()
    c = _client(tmp_path, mock.transport())
    pid = _chow_id(c)
    first = _decide(c, pid)
    assert first["status"] == "approved"
    assert _decide(c, pid, note="second") == first
    assert _methods(mock) == ["POST", "PATCH"]
    assert _events(c, pid) == ["approved"]


def test_concurrent_approves_write_once(tmp_path):
    n = 8
    mock = MockCRM(post_delay=0.3)
    c = _client(tmp_path, mock.transport())
    pid = _chow_id(c)
    barrier = threading.Barrier(n)

    def fire(_):
        barrier.wait()
        return _decide(c, pid)

    with ThreadPoolExecutor(n) as ex:
        results = list(ex.map(fire, range(n)))
    assert _methods(mock) == ["POST", "PATCH"]
    assert {r["status"] for r in results} == {"approved"}
    ids = {r["execution"]["captured"]["created_account_id"] for r in results}
    assert ids == {mock.accounts[MARIETTA]["chow_current_account"]}
    assert _events(c, pid) == ["approved"]


def test_reject_during_approve_waits_and_keeps_approval(tmp_path):
    mock = MockCRM()
    posting, finish = threading.Event(), threading.Event()

    def held(request):
        if request.method == "POST":
            posting.set()
            assert finish.wait(10)
        return mock.handler(request)

    c = _client(tmp_path, httpx.MockTransport(held))
    pid = _chow_id(c)
    with ThreadPoolExecutor(2) as ex:
        a = ex.submit(_decide, c, pid)
        assert posting.wait(10)
        assert c.get(f"/api/proposals/{pid}").json()["status"] == "approving"
        r = ex.submit(_decide, c, pid, "reject")
        finish.set()
        assert a.result(10)["status"] == "approved"
        assert r.result(10) == a.result()
    assert _methods(mock) == ["POST", "PATCH"]
    assert _events(c, pid) == ["approved"]


def test_reject_after_approve_keeps_approval(tmp_path):
    mock = MockCRM()
    c = _client(tmp_path, mock.transport())
    pid = _chow_id(c)
    first = _decide(c, pid)
    assert _decide(c, pid, "reject", "changed my mind") == first
    assert c.get(f"/api/proposals/{pid}").json() == first
    assert _methods(mock) == ["POST", "PATCH"]
    assert _events(c, pid) == ["approved"]


def test_reject_twice_and_approve_after_reject(tmp_path):
    mock = MockCRM()
    c = _client(tmp_path, mock.transport())
    pid = _chow_id(c)
    first = _decide(c, pid, "reject", "no")
    assert first["status"] == "rejected" and first["operator_note"] == "no"
    assert _decide(c, pid, "reject", "again") == first
    assert _decide(c, pid) == first
    assert mock.writes == []
    assert _events(c, pid) == ["rejected"]


def test_superseded_is_refused(tmp_path):
    mock = MockCRM()
    c = _client(tmp_path, mock.transport())
    pid = _chow_id(c)
    _sql(tmp_path, "UPDATE proposals SET status='superseded' WHERE id=?", (pid,))
    for action in ("approve", "reject"):
        assert c.post(f"/api/proposals/{pid}/{action}", json={}).status_code == 409
    assert mock.writes == []


class Killed(BaseException):
    """Stands in for the process dying: approve() gets no chance to release its claim."""


def _crash_on(tmp_path, mock, method):
    """Approve the CHOW split and die when `method` is sent. Leaves the claim in place."""
    armed = [True]

    def handler(request):
        if request.method == method and armed:
            armed.pop()
            raise Killed()
        return mock.handler(request)

    from bellhaven_sync.crm_client import CRMClient
    from bellhaven_sync.sync_service import approve
    transport = httpx.MockTransport(handler)
    c = _client(tmp_path, transport)
    pid = _chow_id(c)
    conn = db.connect(tmp_path / "test.db")
    with pytest.raises(Killed):
        approve(conn, pid, CRMClient("https://mock-crm.test/api/v1", "t", dry_run=False, transport=transport))
    conn.close()
    return c, pid


def test_crash_after_create_resumes_without_second_create(tmp_path):
    mock = MockCRM()
    c, pid = _crash_on(tmp_path, mock, "PATCH")
    # A fresh claim is respected, also by a newly started app on the same database.
    assert c.get("/api/status").json()["by_status"]["approving"] == 1
    _sql(tmp_path, "UPDATE proposals SET decided_at=? WHERE id=?", (LONG_AGO, pid))
    assert c.get("/api/status").json()["by_status"]["failed"] == 1
    p = c.get(f"/api/proposals/{pid}").json()
    assert p["status"] == "failed" and "interrupted" in p["execution"]["error"]
    assert "check there" not in p["execution"]["error"]
    res = _decide(c, pid)
    assert res["status"] == "approved"
    assert _methods(mock) == ["POST", "PATCH"]
    assert mock.accounts[MARIETTA]["chow_current_account"] == res["execution"]["captured"]["created_account_id"]


def test_crash_during_create_warns_before_anything_is_resent(tmp_path):
    mock = MockCRM()
    c, pid = _crash_on(tmp_path, mock, "POST")
    _sql(tmp_path, "UPDATE proposals SET decided_at=? WHERE id=?", (LONG_AGO, pid))
    res = _decide(c, pid)  # finds the stale claim: reports it instead of re-sending the create
    assert res["status"] == "failed" and "may have reached the CRM" in res["execution"]["error"]
    assert mock.writes == []
    assert _decide(c, pid)["status"] == "approved"
    assert _methods(mock) == ["POST", "PATCH"]


@pytest.mark.parametrize("error, code", [(httpx.ReadTimeout("slow"), 200), (RuntimeError("boom"), 500)])
def test_exception_releases_claim_as_failed(tmp_path, error, code):
    mock = MockCRM()
    errors = [error]

    def handler(request):
        if request.method == "PATCH" and errors:
            raise errors.pop()
        return mock.handler(request)

    c = _client(tmp_path, httpx.MockTransport(handler), raise_server_exceptions=False)
    pid = _chow_id(c)
    assert c.post(f"/api/proposals/{pid}/approve", json={}).status_code == code
    p = c.get(f"/api/proposals/{pid}").json()
    assert p["status"] == "failed" and p["execution"]["error"]
    assert _decide(c, pid)["status"] == "approved"
    assert _methods(mock) == ["POST", "PATCH"]
    assert "DRYRUN" not in json.dumps(mock.writes)


def test_database_error_after_create_does_not_repeat_create(tmp_path, monkeypatch):
    mock = MockCRM()
    c = _client(tmp_path, mock.transport(), raise_server_exceptions=False)
    pid = _chow_id(c)
    real, calls = db.save_progress, []

    def locked_on_second_call(*args):
        calls.append(1)
        if len(calls) == 2:  # after the POST succeeded, before the PATCH is sent
            raise sqlite3.OperationalError("database is locked")
        return real(*args)

    monkeypatch.setattr(db, "save_progress", locked_on_second_call)
    assert c.post(f"/api/proposals/{pid}/approve", json={}).status_code == 500
    assert _methods(mock) == ["POST"]
    assert c.get(f"/api/proposals/{pid}").json()["status"] == "failed"
    assert _decide(c, pid)["status"] == "approved"
    assert _methods(mock) == ["POST", "PATCH"]
