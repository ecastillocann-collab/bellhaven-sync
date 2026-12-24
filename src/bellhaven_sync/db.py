"""SQLite persistence: proposals, sync runs, audit log.

Each proposal has a deterministic fingerprint over its logical key plus the source fields
that drive it. Re-running sync never re-opens an approved/rejected proposal with the same
fingerprint. If the source data changes, the fingerprint changes and a new proposal is queued;
the older open version (same logical key, different fingerprint) is marked superseded.

A dry-run approval is stored as `simulated`. That is still an open status: the proposal stays in
the review queue and can later be approved in live mode or rejected.

`approving` is a short-lived claim held while one request executes the write steps. It is taken with
a conditional UPDATE, so only one of several concurrent requests can win it. If the process dies
mid-approval the claim goes stale and release_stale_claims() turns it into `failed`, which is
retryable. Staleness is judged by age instead of resetting at startup, because a second process
opening the same database must not release a claim that is still being worked on.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

OPEN_STATUSES = ("pending", "failed", "simulated")
# The claim is refreshed before every CRM step, so this only has to outlast one step (30 s timeouts).
CLAIM_STALE_SECONDS = 300

SCHEMA = """
CREATE TABLE IF NOT EXISTS proposals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fingerprint TEXT NOT NULL UNIQUE,
    logical_key TEXT NOT NULL,
    category TEXT NOT NULL,
    title TEXT NOT NULL,
    website_slug TEXT,
    target_account_ids TEXT NOT NULL,
    reason TEXT NOT NULL,
    evidence TEXT NOT NULL,
    steps TEXT NOT NULL,
    flags TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    execution TEXT,
    operator_note TEXT,
    decided_at TEXT,
    first_seen_run INTEGER,
    last_seen_run INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_proposals_logical ON proposals(logical_key);

CREATE TABLE IF NOT EXISTS sync_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    source TEXT NOT NULL,
    website_count INTEGER,
    crm_count INTEGER,
    proposals_total INTEGER,
    new_pending INTEGER,
    confident_matches INTEGER,
    summary TEXT
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    proposal_id INTEGER,
    event TEXT NOT NULL,
    mode TEXT,
    detail TEXT
);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(db_path: str | Path) -> sqlite3.Connection:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def _row(r: sqlite3.Row | None) -> dict | None:
    if r is None:
        return None
    d = dict(r)
    for k in ("target_account_ids", "evidence", "steps", "flags", "execution"):
        if d.get(k) is not None:
            d[k] = json.loads(d[k])
    return d


def log(conn: sqlite3.Connection, event: str, proposal_id: int | None = None, mode: str | None = None,
        detail: Any = None) -> None:
    conn.execute(
        "INSERT INTO audit_log (ts, proposal_id, event, mode, detail) VALUES (?, ?, ?, ?, ?)",
        (now(), proposal_id, event, mode, json.dumps(detail, default=str) if detail is not None else None),
    )


def start_run(conn: sqlite3.Connection, source: str) -> int:
    cur = conn.execute("INSERT INTO sync_runs (started_at, source) VALUES (?, ?)", (now(), source))
    conn.commit()
    return int(cur.lastrowid)


def finish_run(conn: sqlite3.Connection, run_id: int, **fields: Any) -> None:
    conn.execute(
        "UPDATE sync_runs SET finished_at=?, website_count=?, crm_count=?, proposals_total=?, new_pending=?, "
        "confident_matches=?, summary=? WHERE id=?",
        (now(), fields["website_count"], fields["crm_count"], fields["proposals_total"], fields["new_pending"],
         fields["confident_matches"], json.dumps(fields.get("summary", {})), run_id),
    )
    conn.commit()


def upsert_proposals(conn: sqlite3.Connection, proposals: list, run_id: int) -> dict[str, int]:
    """Insert new proposals; keep decided ones untouched. Returns counters."""
    stats = {"new": 0, "unchanged_pending": 0, "unchanged_simulated": 0, "already_decided": 0, "superseded": 0}
    ts = now()
    current_fps = {p.fingerprint for p in proposals}
    for p in proposals:
        existing = conn.execute("SELECT * FROM proposals WHERE fingerprint=?", (p.fingerprint,)).fetchone()
        if existing:
            conn.execute("UPDATE proposals SET last_seen_run=?, updated_at=? WHERE id=?", (run_id, ts, existing["id"]))
            if existing["status"] == "pending":
                stats["unchanged_pending"] += 1
            elif existing["status"] == "simulated":
                stats["unchanged_simulated"] += 1
            elif existing["status"] == "superseded":
                conn.execute("UPDATE proposals SET status='pending' WHERE id=?", (existing["id"],))
                stats["new"] += 1
            else:
                stats["already_decided"] += 1
            continue
        # Source changed for the same logical proposal: retire older open versions.
        old = conn.execute(
            "SELECT id FROM proposals WHERE logical_key=? AND status IN ('pending','failed','simulated')",
            (p.logical_key,),
        ).fetchall()
        for o in old:
            conn.execute("UPDATE proposals SET status='superseded', updated_at=? WHERE id=?", (ts, o["id"]))
            log(conn, "superseded", o["id"], detail={"reason": "source data changed", "new_fingerprint": p.fingerprint})
            stats["superseded"] += 1
        conn.execute(
            "INSERT INTO proposals (fingerprint, logical_key, category, title, website_slug, target_account_ids, "
            "reason, evidence, steps, flags, status, first_seen_run, last_seen_run, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?, 'pending', ?,?,?,?)",
            (p.fingerprint, p.logical_key, p.category, p.title, p.website_slug,
             json.dumps(p.target_account_ids), p.reason, json.dumps(p.evidence), 
             json.dumps([s.model_dump() for s in p.steps]), json.dumps(p.flags), run_id, run_id, ts, ts),
        )
        stats["new"] += 1
    # Pending or simulated proposals no longer produced at all (e.g. fixed upstream) are superseded.
    keys = {p.logical_key for p in proposals}
    for r in conn.execute("SELECT id, fingerprint, logical_key, execution FROM proposals "
                          "WHERE status IN ('pending','simulated')").fetchall():
        if real_steps(json.loads(r["execution"]) if r["execution"] else None):
            continue  # partially applied in live mode: keep it so the remaining steps can be finished
        if r["fingerprint"] not in current_fps and r["logical_key"] not in keys:
            conn.execute("UPDATE proposals SET status='superseded', updated_at=? WHERE id=?", (ts, r["id"]))
            log(conn, "superseded", r["id"], detail={"reason": "no longer proposed by latest sync"})
            stats["superseded"] += 1
    conn.commit()
    return stats


def real_steps(execution: dict | None) -> list[dict]:
    """Step results that came from real CRM calls, leaving out dry-run simulations."""
    return [s for s in (execution or {}).get("steps", []) if not s.get("simulated")]


def list_open(conn: sqlite3.Connection) -> list[dict]:
    return [p for p in list_proposals(conn) if p["status"] in OPEN_STATUSES]


def list_proposals(conn: sqlite3.Connection, status: str | None = None, category: str | None = None) -> list[dict]:
    q = "SELECT * FROM proposals WHERE 1=1"
    args: list[Any] = []
    if status:
        q += " AND status=?"
        args.append(status)
    if category:
        q += " AND category=?"
        args.append(category)
    q += " ORDER BY CASE category WHEN 'chow_split' THEN 0 WHEN 'kettering' THEN 1 WHEN 'reparent' THEN 2 "
    q += "WHEN 'field_fix' THEN 3 WHEN 'create' THEN 4 WHEN 'duplicate' THEN 5 ELSE 6 END, id"
    return [_row(r) for r in conn.execute(q, args).fetchall()]


def get_proposal(conn: sqlite3.Connection, proposal_id: int) -> dict | None:
    return _row(conn.execute("SELECT * FROM proposals WHERE id=?", (proposal_id,)).fetchone())


def set_decision(conn: sqlite3.Connection, proposal_id: int, status: str, operator_note: str | None,
                execution: Any = None) -> None:
    conn.execute(
        "UPDATE proposals SET status=?, operator_note=?, execution=COALESCE(?, execution), decided_at=?, updated_at=? "
        "WHERE id=?",
        (status, operator_note, json.dumps(execution, default=str) if execution is not None else None,
         now(), now(), proposal_id),
    )
    conn.commit()


def claim(conn: sqlite3.Connection, proposal_id: int, new_status: str, from_statuses: tuple[str, ...]) -> bool:
    """Atomically move a proposal to new_status. False means its status did not allow it (any more).

    While a proposal is `approving`, decided_at holds the time the claim was taken or last refreshed.
    """
    marks = ",".join("?" * len(from_statuses))
    cur = conn.execute(f"UPDATE proposals SET status=?, decided_at=?, updated_at=? WHERE id=? AND status IN ({marks})",
                       (new_status, now(), now(), proposal_id, *from_statuses))
    conn.commit()
    return cur.rowcount == 1


def save_progress(conn: sqlite3.Connection, proposal_id: int, execution: Any) -> None:
    """Persist completed steps plus the one about to be sent, and refresh the claim."""
    conn.execute("UPDATE proposals SET execution=?, decided_at=?, updated_at=? WHERE id=?",
                 (json.dumps(execution, default=str), now(), now(), proposal_id))
    conn.commit()


def release_stale_claims(conn: sqlite3.Connection) -> list[int]:
    """Turn abandoned `approving` claims into `failed`, keeping the steps already recorded."""
    cutoff = (datetime.now(timezone.utc) - timedelta(seconds=CLAIM_STALE_SECONDS)).isoformat(timespec="seconds")
    released = []
    for r in conn.execute("SELECT id, execution, decided_at FROM proposals WHERE status='approving' AND decided_at < ?",
                          (cutoff,)).fetchall():
        execution = json.loads(r["execution"]) if r["execution"] else {"steps": []}
        execution["error"] = "Approval was interrupted before it finished. Approve again to run the remaining steps."
        if (execution.get("in_flight") or {}).get("method") == "POST":
            execution["error"] += (" The create request may have reached the CRM: check there for the new account "
                                   "first, because approving again sends the create again.")
        cur = conn.execute("UPDATE proposals SET status='failed', execution=?, updated_at=? "
                           "WHERE id=? AND status='approving' AND decided_at=?",
                           (json.dumps(execution), now(), r["id"], r["decided_at"]))
        if cur.rowcount:
            log(conn, "approve_interrupted", r["id"], execution.get("mode"), execution)
            released.append(r["id"])
        conn.commit()
    return released


def list_audit(conn: sqlite3.Connection, limit: int = 500) -> list[dict]:
    rows = conn.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["detail"] = json.loads(d["detail"]) if d["detail"] else None
        out.append(d)
    return out


def latest_run(conn: sqlite3.Connection) -> dict | None:
    r = conn.execute("SELECT * FROM sync_runs ORDER BY id DESC LIMIT 1").fetchone()
    if not r:
        return None
    d = dict(r)
    d["summary"] = json.loads(d["summary"]) if d["summary"] else None
    return d
