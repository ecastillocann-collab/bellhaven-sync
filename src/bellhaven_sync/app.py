"""FastAPI review app. Approve is the only path that can write to the CRM, and only in live mode."""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import db
from .config import Settings, load_settings
from .crm_client import CRMClient
from .models import CATEGORY_LABELS
from .sync_service import DecisionError, approve, reject, run_sync

STATIC = Path(__file__).parent / "static"


class DecisionBody(BaseModel):
    note: str = ""
    fallback: bool = False


class SyncBody(BaseModel):
    source: str = "live"  # live | fixtures | snapshot


def create_app(settings: Settings | None = None, crm_transport=None, fixtures_dir: str | None = None,
               snapshot_dir: str | None = None) -> FastAPI:
    settings = settings or load_settings()
    app = FastAPI(title="Bellhaven CRM Sync Review")
    app.state.settings = settings
    app.state.crm_transport = crm_transport

    def conn():
        return db.connect(settings.db_path)

    def client() -> CRMClient:
        return CRMClient(settings.crm_base_url, settings.crm_api_token, dry_run=settings.dry_run,
                         transport=crm_transport)

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/api/status")
    def status():
        c = conn()
        try:
            db.release_stale_claims(c)  # the UI polls this first, so interrupted approvals become retryable
            rows = db.list_proposals(c)
            by_status: dict[str, int] = {}
            by_cat_pending: dict[str, int] = {}
            for r in rows:
                by_status[r["status"]] = by_status.get(r["status"], 0) + 1
                if r["status"] in db.OPEN_STATUSES:
                    by_cat_pending[r["category"]] = by_cat_pending.get(r["category"], 0) + 1
            return {
                "mode": settings.sync_mode,
                "dry_run": settings.dry_run,
                "crm_base_url": settings.crm_base_url,
                "token_configured": bool(settings.crm_api_token),
                "bellhaven_parent_id": settings.bellhaven_parent_id,
                "by_status": by_status,
                "pending_by_category": by_cat_pending,
                "category_labels": CATEGORY_LABELS,
                "latest_run": db.latest_run(c),
            }
        finally:
            c.close()

    @app.get("/api/proposals")
    def proposals(status: str | None = None, category: str | None = None):
        c = conn()
        try:
            return db.list_proposals(c, status=status, category=category)
        finally:
            c.close()

    @app.get("/api/proposals/{proposal_id}")
    def proposal(proposal_id: int):
        c = conn()
        try:
            p = db.get_proposal(c, proposal_id)
            if not p:
                raise HTTPException(404, "Proposal not found")
            return p
        finally:
            c.close()

    @app.post("/api/proposals/{proposal_id}/approve")
    def approve_proposal(proposal_id: int, body: DecisionBody | None = None):
        body = body or DecisionBody()
        c = conn()
        cl = client()
        try:
            return approve(c, proposal_id, cl, body.note, body.fallback)
        except DecisionError as e:
            raise HTTPException(e.status_code, str(e))
        finally:
            cl.close()
            c.close()

    @app.post("/api/proposals/{proposal_id}/reject")
    def reject_proposal(proposal_id: int, body: DecisionBody | None = None):
        body = body or DecisionBody()
        c = conn()
        try:
            return reject(c, proposal_id, body.note, settings.sync_mode)
        except DecisionError as e:
            raise HTTPException(e.status_code, str(e))
        finally:
            c.close()

    @app.post("/api/sync")
    def sync(body: SyncBody | None = None):
        body = body or SyncBody()
        c = conn()
        try:
            kw = {}
            if body.source == "fixtures" and fixtures_dir:
                kw["fixtures_dir"] = fixtures_dir
            elif body.source == "snapshot" and snapshot_dir:
                kw["snapshot_dir"] = snapshot_dir
            summary = run_sync(settings, crm_transport=crm_transport, conn=c, **kw)
            summary.pop("proposals", None)
            return summary
        except Exception as e:  # surface scrape/CRM read errors to the UI
            raise HTTPException(502, f"Sync failed: {e}")
        finally:
            c.close()

    @app.get("/api/audit")
    def audit(limit: int = 300):
        c = conn()
        try:
            return db.list_audit(c, limit)
        finally:
            c.close()

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


def app_factory() -> FastAPI:
    return create_app()
