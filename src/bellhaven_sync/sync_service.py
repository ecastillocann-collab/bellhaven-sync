"""Orchestration: scrape + CRM read + match + persist, and approve/reject execution."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from . import db
from .config import Settings
from .crm_client import CRMClient, CRMError
from .matcher import build_proposals, category_counts
from .models import CRMAccount, WebsiteLocation
from .scraper import FixtureFetcher, HttpFetcher, scrape_locations

PLACEHOLDER_RE = re.compile(r"\{\{(\w+)\}\}")


class DecisionError(RuntimeError):
    def __init__(self, message: str, status_code: int = 409):
        super().__init__(message)
        self.status_code = status_code


def load_snapshot(snapshot_dir: str | Path) -> tuple[list[WebsiteLocation], list[CRMAccount]]:
    """Load audited JSON snapshot (website_locations.json + crm_accounts.json)."""
    d = Path(snapshot_dir)
    locs = [WebsiteLocation.model_validate(x) for x in json.loads((d / "website_locations.json").read_text())]
    accts = [CRMAccount.model_validate(x) for x in json.loads((d / "crm_accounts.json").read_text())]
    return locs, accts


def run_sync(
    settings: Settings,
    *,
    fixtures_dir: str | Path | None = None,
    snapshot_dir: str | Path | None = None,
    crm_transport=None,
    conn=None,
) -> dict[str, Any]:
    """Read-only sync. Never writes to the CRM."""
    own_conn = conn is None
    conn = conn or db.connect(settings.db_path)
    source = "snapshot" if snapshot_dir else ("fixtures" if fixtures_dir else "live")
    run_id = db.start_run(conn, source)
    try:
        if snapshot_dir:
            locations, accounts = load_snapshot(snapshot_dir)
        else:
            fx = Path(fixtures_dir) if fixtures_dir else None
            pages = fx / "site_pages" if fx and (fx / "site_pages").is_dir() else fx
            fetcher = FixtureFetcher(pages) if fx else HttpFetcher(settings.website_url)
            try:
                locations = scrape_locations(fetcher, settings.website_url)
            finally:
                fetcher.close()
            if fixtures_dir and (Path(fixtures_dir) / "crm_accounts.json").exists():
                accounts = [CRMAccount.model_validate(x) for x in
                            json.loads((Path(fixtures_dir) / "crm_accounts.json").read_text())]
            else:
                client = CRMClient(settings.crm_base_url, settings.crm_api_token, dry_run=True, transport=crm_transport)
                try:
                    accounts = client.list_accounts()
                finally:
                    client.close()

        result = build_proposals(locations, accounts, settings.bellhaven_parent_id)
        stats = db.upsert_proposals(conn, result.proposals, run_id)
        counts = category_counts(result.proposals)
        summary = {
            "source": source,
            "website_locations": len(locations),
            "crm_accounts": len(accounts),
            "confident_matches_noop": len(result.confident_matches),
            "proposals_by_category": counts,
            "proposals_total": len(result.proposals),
            "persistence": stats,
        }
        db.finish_run(conn, run_id, website_count=len(locations), crm_count=len(accounts),
                      proposals_total=len(result.proposals), new_pending=stats["new"],
                      confident_matches=len(result.confident_matches), summary=summary)
        db.log(conn, "sync", mode=settings.sync_mode, detail=summary)
        conn.commit()
        summary["run_id"] = run_id
        summary["confident_matches"] = [m.model_dump() for m in result.confident_matches]
        summary["proposals"] = [p.model_dump() for p in result.proposals]
        return summary
    finally:
        if own_conn:
            conn.close()


def _fill(value: Any, captured: dict[str, str]) -> Any:
    if isinstance(value, str):
        def repl(m):
            key = m.group(1)
            if key not in captured:
                raise DecisionError(f"Unresolved placeholder {m.group(0)}", 500)
            return captured[key]
        return PLACEHOLDER_RE.sub(repl, value)
    if isinstance(value, dict):
        return {k: _fill(v, captured) for k, v in value.items()}
    if isinstance(value, list):
        return [_fill(v, captured) for v in value]
    return value


def _extract_id(resp_body: Any) -> str | None:
    if isinstance(resp_body, dict):
        for k in ("account_id", "id"):
            if resp_body.get(k):
                return str(resp_body[k])
        if isinstance(resp_body.get("data"), dict):
            return _extract_id(resp_body["data"])
    return None


def approve(conn, proposal_id: int, client: CRMClient, operator_note: str = "", fallback: bool = False) -> dict:
    """Execute a proposal's write steps.

    In dry-run the client sends nothing and the proposal becomes `simulated`, which is still open:
    a later live approval executes the real writes. Simulating it again is a no-op.
    """
    p = db.get_proposal(conn, proposal_id)
    if not p:
        raise DecisionError("Proposal not found", 404)
    if p["status"] not in db.OPEN_STATUSES:
        raise DecisionError(f"Proposal is {p['status']}; only open proposals can be approved")
    if client.dry_run and p["status"] == "simulated":
        return p
    mode = "dry_run" if client.dry_run else "live"
    # Resume only from real CRM calls. Simulated steps and their placeholder ids never carry over.
    results: list[dict] = db.real_steps(p.get("execution"))
    done = {r["step"]: r for r in results if r.get("ok")}
    captured: dict[str, str] = {
        s["capture_id_as"]: done[s["step"]]["created_account_id"]
        for s in p["steps"] if s.get("capture_id_as") and s["step"] in done
    }

    for step in p["steps"]:
        if step["step"] in done:
            continue  # resume a partially applied multi-step proposal without repeating writes
        path = _fill(step["path"], captured)
        body = _fill(step["body"], captured)
        entry: dict[str, Any] = {"step": step["step"], "method": step["method"], "path": path, "request_body": body}
        try:
            try:
                resp = _send(client, step["method"], path, body)
            except CRMError as e:
                if e.status_code == 422 and step.get("fallback_body") and fallback:
                    entry["primary_error"] = {"status_code": e.status_code, "body": e.body}
                    body = _fill(step["fallback_body"], captured)
                    entry["request_body"] = body
                    entry["used_fallback"] = True
                    resp = _send(client, step["method"], path, body)
                else:
                    raise
        except CRMError as e:
            entry.update(ok=False, status_code=e.status_code, response=e.body)
            if e.status_code == 422 and step.get("fallback_body"):
                entry["fallback_available"] = _fill(step["fallback_body"], captured)
            results.append(entry)
            execution = {"mode": mode, "steps": results, "captured": captured, "error": str(e)}
            db.save_execution(conn, proposal_id, execution)
            db.set_decision(conn, proposal_id, "failed", operator_note or None)
            db.log(conn, "approve_failed", proposal_id, mode, execution)
            conn.commit()
            return db.get_proposal(conn, proposal_id)
        entry.update(ok=True, status_code=resp.get("status_code"), response=resp.get("body"),
                     simulated=bool(resp.get("simulated")))
        if step.get("capture_id_as"):
            new_id = _extract_id(resp.get("body")) or (f"DRYRUN-NEW-{proposal_id}" if client.dry_run else None)
            if not new_id:
                entry.update(ok=False, error="Create succeeded but response had no account id")
                results.append(entry)
                execution = {"mode": mode, "steps": results, "captured": captured}
                db.set_decision(conn, proposal_id, "failed", operator_note or None, execution)
                db.log(conn, "approve_failed", proposal_id, mode, execution)
                return db.get_proposal(conn, proposal_id)
            captured[step["capture_id_as"]] = new_id
            entry["created_account_id"] = new_id
        results.append(entry)

    execution = {"mode": mode, "steps": results, "captured": captured}
    outcome = "simulated" if client.dry_run else "approved"
    db.set_decision(conn, proposal_id, outcome, operator_note or None, execution)
    db.log(conn, outcome, proposal_id, mode, {"operator_note": operator_note, **execution})
    conn.commit()
    return db.get_proposal(conn, proposal_id)


def _send(client: CRMClient, method: str, path: str, body: dict) -> dict:
    if method == "POST":
        return client.create_account(body)
    if method == "PATCH":
        account_id = path.rsplit("/", 1)[-1]
        return client.update_account(account_id, body)
    raise DecisionError(f"Unsupported method {method}", 500)


def reject(conn, proposal_id: int, operator_note: str = "", mode: str = "dry_run") -> dict:
    """Reject a proposal. Never contacts the CRM."""
    p = db.get_proposal(conn, proposal_id)
    if not p:
        raise DecisionError("Proposal not found", 404)
    if p["status"] not in db.OPEN_STATUSES:
        raise DecisionError(f"Proposal is {p['status']}; only open proposals can be rejected")
    db.set_decision(conn, proposal_id, "rejected", operator_note or None)
    db.log(conn, "rejected", proposal_id, mode, {"operator_note": operator_note, "crm_writes": 0})
    conn.commit()
    return db.get_proposal(conn, proposal_id)


def export_report(conn, out_dir: str | Path, mode: str) -> dict[str, str]:
    """Write open proposals (pending, failed, simulated) as JSON + Markdown (used by the daily workflow)."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    pending = db.list_open(conn)
    simulated = sum(1 for p in pending if p["status"] == "simulated")
    run = db.latest_run(conn)
    payload = {"mode": mode, "latest_run": run, "pending_count": len(pending),
               "simulated_count": simulated, "pending": pending}
    jp = out / "pending_proposals.json"
    jp.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    lines = ["# Bellhaven sync: pending proposals", "",
             f"Mode: `{mode}` (read-only; nothing is written to the CRM by this report)", "",
             f"Pending: **{len(pending)}** (including {simulated} simulated in dry-run, not yet applied)", ""]
    if run and run.get("summary"):
        s = run["summary"]
        lines += [f"Website locations: {s.get('website_locations')} · CRM accounts: {s.get('crm_accounts')} · "
                  f"Confident no-op matches: {s.get('confident_matches_noop')}", "",
                  "| Category | Count |", "|---|---|"]
        lines += [f"| {k} | {v} |" for k, v in sorted(s.get("proposals_by_category", {}).items())]
        lines.append("")
    lines += ["| # | Status | Category | Proposal | Targets |", "|---|---|---|---|---|"]
    lines += [f"| {p['id']} | {p['status']} | {p['category']} | {p['title']} | "
              f"{', '.join(p['target_account_ids']) or '-'} |"
              for p in pending]
    mp = out / "pending_proposals.md"
    mp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"json": str(jp), "markdown": str(mp)}
