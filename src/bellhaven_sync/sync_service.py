"""Orchestration: scrape + CRM read + match + persist, and approve/reject execution."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

import httpx

from . import db
from .config import Settings
from .crm_client import CRMClient, CRMError
from .matcher import build_proposals, category_counts
from .models import CRMAccount, WebsiteLocation
from .scraper import FixtureFetcher, HttpFetcher, scrape_locations

PLACEHOLDER_RE = re.compile(r"\{\{(\w+)\}\}")
CLAIM_WAIT_SECONDS = 30  # how long a losing request waits for the running approval to finish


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
    db.release_stale_claims(conn)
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


def _claim(conn, proposal_id: int, new_status: str, from_statuses: tuple[str, ...]) -> tuple[dict, bool]:
    """Try to take the proposal for one decision. Returns (proposal, claimed).

    A caller that does not get the claim must not write; it returns the proposal as it stands. If an
    approval is running right now, wait for it so the caller sees the final result.
    """
    if not db.get_proposal(conn, proposal_id):
        raise DecisionError("Proposal not found", 404)
    if proposal_id in db.release_stale_claims(conn):
        # Show the operator the interrupted state before anything is sent again.
        return db.get_proposal(conn, proposal_id), False
    claimed = db.claim(conn, proposal_id, new_status, from_statuses)
    # Read after claiming: an earlier attempt may have recorded completed steps in the meantime.
    p = db.get_proposal(conn, proposal_id)
    if claimed:
        return p, True
    deadline = time.monotonic() + CLAIM_WAIT_SECONDS
    while p["status"] == "approving" and time.monotonic() < deadline:
        time.sleep(0.05)
        p = db.get_proposal(conn, proposal_id)
    if p["status"] == "superseded":
        raise DecisionError("Proposal is superseded; decide on the newer version instead")
    return p, False


def approve(conn, proposal_id: int, client: CRMClient, operator_note: str = "", fallback: bool = False) -> dict:
    """Execute a proposal's write steps, unless it is already decided or being approved.

    Repeated or concurrent approvals, and approving a rejected proposal, return the existing result.
    In dry-run the client sends nothing and the proposal becomes `simulated`, which is still open:
    a later live approval executes the real writes. Simulating it again is a no-op.
    """
    claimable = ("pending", "failed") if client.dry_run else db.OPEN_STATUSES
    p, claimed = _claim(conn, proposal_id, "approving", claimable)
    if not claimed:
        return p
    # Resume only from real CRM calls. Simulated steps and their placeholder ids never carry over.
    execution: dict[str, Any] = {"mode": "dry_run" if client.dry_run else "live",
                                 "steps": db.real_steps(p.get("execution")), "captured": {}}
    try:
        return _execute(conn, p, client, operator_note, fallback, execution)
    except Exception as e:
        # Never keep the claim after an unexpected error: `failed` can be retried. execution is the
        # in-memory progress, so a create that already succeeded is recorded and not repeated.
        error = f"Unexpected error: {e}. Check the CRM for the step after the last one listed before approving again."
        _finish(conn, p, client, "failed", operator_note, {**execution, "error": error})
        raise


def _finish(conn, p: dict, client: CRMClient, status: str, operator_note: str, execution: dict) -> dict:
    """Store the outcome, which also releases the claim."""
    db.set_decision(conn, p["id"], status, operator_note or None, execution)
    db.log(conn, "approve_failed" if status == "failed" else status, p["id"],
           "dry_run" if client.dry_run else "live", {"operator_note": operator_note, **execution})
    conn.commit()
    return db.get_proposal(conn, p["id"])


def _execute(conn, p: dict, client: CRMClient, operator_note: str, fallback: bool, execution: dict) -> dict:
    """Run the steps of a proposal this request has claimed, recording progress in execution in place."""
    proposal_id = p["id"]
    results: list[dict] = execution["steps"]
    captured: dict[str, str] = execution["captured"]
    done = {r["step"]: r for r in results if r.get("ok")}
    captured.update({
        s["capture_id_as"]: done[s["step"]]["created_account_id"]
        for s in p["steps"] if s.get("capture_id_as") and s["step"] in done
    })

    for step in p["steps"]:
        if step["step"] in done:
            continue  # resume a partially applied multi-step proposal without repeating writes
        path = _fill(step["path"], captured)
        body = _fill(step["body"], captured)
        entry: dict[str, Any] = {"step": step["step"], "method": step["method"], "path": path, "request_body": body}
        if not client.dry_run:
            # Saved before sending, so a crash keeps the finished steps and shows which one was open.
            db.save_progress(conn, proposal_id, {**execution, "in_flight": entry})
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
            return _finish(conn, p, client, "failed", operator_note, {**execution, "error": str(e)})
        except httpx.HTTPError as e:  # timeout or dropped connection: no answer from the CRM
            entry.update(ok=False, status_code=None, response=None)
            results.append(entry)
            error = (f"{step['method']} {path} got no response ({type(e).__name__}). It may still have reached "
                     "the CRM: check there before approving again.")
            return _finish(conn, p, client, "failed", operator_note, {**execution, "error": error})
        entry.update(ok=True, status_code=resp.get("status_code"), response=resp.get("body"),
                     simulated=bool(resp.get("simulated")))
        if step.get("capture_id_as"):
            new_id = _extract_id(resp.get("body")) or (f"DRYRUN-NEW-{proposal_id}" if client.dry_run else None)
            if not new_id:
                entry.update(ok=False, error="Create succeeded but response had no account id")
                results.append(entry)
                return _finish(conn, p, client, "failed", operator_note, execution)
            captured[step["capture_id_as"]] = new_id
            entry["created_account_id"] = new_id
        results.append(entry)

    return _finish(conn, p, client, "simulated" if client.dry_run else "approved", operator_note, execution)


def _send(client: CRMClient, method: str, path: str, body: dict) -> dict:
    if method == "POST":
        return client.create_account(body)
    if method == "PATCH":
        account_id = path.rsplit("/", 1)[-1]
        return client.update_account(account_id, body)
    raise DecisionError(f"Unsupported method {method}", 500)


def reject(conn, proposal_id: int, operator_note: str = "", mode: str = "dry_run") -> dict:
    """Reject a proposal. Never contacts the CRM. An already decided proposal is returned unchanged."""
    p, claimed = _claim(conn, proposal_id, "rejected", db.OPEN_STATUSES)
    if not claimed:
        return p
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
