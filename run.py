"""Entry point.

  python run.py serve                 start the review UI (default http://127.0.0.1:8000)
  python run.py sync                  read-only sync from the live website + CRM (GET only)
  python run.py sync --fixtures tests/fixtures
                                      offline sync from saved HTML + CRM snapshot
  python run.py sync --snapshot DIR   offline sync from audited JSON snapshot
  python run.py report --out reports  export pending proposals (JSON + Markdown)
  python run.py --reset-db            delete the SQLite DB selected by DB_PATH, nothing else
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from bellhaven_sync.config import load_settings  # noqa: E402


def reset_db(db_path: str) -> int:
    """Delete one SQLite file and its sidecars."""
    path = Path(db_path)
    if not path.exists():
        print(f"No database at {path}; nothing to reset.")
        return 0
    if not path.is_file():
        print(f"Refusing to reset {path}: not a file.", file=sys.stderr)
        return 1
    try:
        with path.open("rb") as f:
            header = f.read(16)
        if header and header != b"SQLite format 3\x00":
            print(f"Refusing to reset {path}: not a SQLite database.", file=sys.stderr)
            return 1
        for p in [path] + [Path(f"{path}{ext}") for ext in ("-journal", "-wal", "-shm")]:
            if p.is_file():
                p.unlink()
                print(f"Removed {p}")
    except OSError as e:
        print(f"Could not remove the database ({e}). Stop the app and try again.", file=sys.stderr)
        return 1
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Bellhaven website-to-CRM sync")
    ap.add_argument("--reset-db", action="store_true",
                    help="delete the SQLite database selected by DB_PATH, then exit")
    sub = ap.add_subparsers(dest="cmd")
    s = sub.add_parser("serve", help="start the review UI")
    s.add_argument("--host")
    s.add_argument("--port", type=int)
    y = sub.add_parser("sync", help="read-only scrape + match + persist proposals")
    y.add_argument("--fixtures", help="directory with saved site_pages/ and crm_accounts.json")
    y.add_argument("--snapshot", help="directory with website_locations.json and crm_accounts.json")
    y.add_argument("--report", help="also export pending report to this directory")
    rp = sub.add_parser("report", help="export pending proposals")
    rp.add_argument("--out", default="reports")
    sub.add_parser("reset-db", help="same as --reset-db")
    args = ap.parse_args()
    if args.reset_db and args.cmd not in (None, "reset-db"):
        ap.error("--reset-db cannot be combined with another command")
    settings = load_settings()

    if args.reset_db or args.cmd == "reset-db":
        return reset_db(settings.db_path)

    if args.cmd in (None, "serve"):
        import uvicorn
        from bellhaven_sync.app import create_app
        host = getattr(args, "host", None) or settings.host
        port = getattr(args, "port", None) or settings.port
        print(f"Bellhaven sync review UI: http://{host}:{port}  (mode: {settings.sync_mode})")
        uvicorn.run(create_app(settings), host=host, port=port, log_level="info")
        return 0

    from bellhaven_sync import db
    from bellhaven_sync.sync_service import export_report, run_sync

    if args.cmd == "sync":
        kw = {}
        if args.snapshot:
            kw["snapshot_dir"] = args.snapshot
        elif args.fixtures:
            kw["fixtures_dir"] = args.fixtures
        summary = run_sync(settings, **kw)
        summary.pop("proposals", None)
        summary.pop("confident_matches", None)
        print(json.dumps(summary, indent=2))
        if args.report:
            conn = db.connect(settings.db_path)
            print(json.dumps(export_report(conn, args.report, settings.sync_mode), indent=2))
            conn.close()
        return 0

    if args.cmd == "report":
        conn = db.connect(settings.db_path)
        print(json.dumps(export_report(conn, args.out, settings.sync_mode), indent=2))
        conn.close()
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
