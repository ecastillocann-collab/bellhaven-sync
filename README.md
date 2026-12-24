# Bellhaven Senior Living — CRM Sync Review App

Clipboard Health · Sales Operations Analyst take-home.

Bellhaven's public website lists its communities. The CRM holds the accounts sales works from. This tool scrapes the website, compares it with the CRM, and queues the differences as proposals. A person reviews each proposal side by side with the evidence and approves or rejects it. Nothing reaches the CRM until someone clicks Approve, and by default even Approve is simulated.

## Quick start (Windows)

1. Install Python 3.10 or newer.
2. Double-click `start.bat`. On the first run it creates `.venv`, installs `requirements.txt`, and copies `.env.example` to `.env`.
3. Put your candidate token in `.env` as `CRM_API_TOKEN=...`, then run `start.bat` again.
4. The browser opens `http://127.0.0.1:8000`.

### Practice runs with a demo database

Double-click `start_demo.bat`. It forces dry-run, uses a separate database (`data/demo.db`), and loads the saved fixtures, so it opens without a token. The **Run Sync** button in the app still reads the live site and CRM (GET only) and needs the token.

On any OS, set `DB_PATH=demo.db` in `.env` or the shell to use a separate database. Relative paths start at the repo root.

To start over, stop the app and run:

```bash
python run.py --reset-db                       # deletes only the SQLite file selected by DB_PATH
DB_PATH=data/demo.db python run.py --reset-db  # demo DB; in cmd.exe run  set "DB_PATH=data/demo.db"  first
```

The reset also removes that file's `-journal`, `-wal`, and `-shm` sidecars if present.

Manual setup (any OS):

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt      # Windows: .venv\Scripts\pip
cp .env.example .env                           # then add CRM_API_TOKEN
python run.py sync                             # read-only: website GET + CRM GET
python run.py serve                            # review UI
```

Offline, with no token and no network:

```bash
python run.py sync --fixtures tests/fixtures   # saved HTML pages + CRM snapshot
python run.py sync --snapshot tests/fixtures   # audited JSON snapshot
python run.py report --out reports             # pending proposals as JSON + Markdown
```

## Safety guardrails

- `SYNC_MODE=dry_run` is the default. In dry-run, Approve marks the proposal `simulated` and stores the simulated result. The CRM client returns before any HTTP write is sent.
- A `simulated` proposal is still open. It can be approved later in live mode, which sends the writes and marks it `approved`, or it can be rejected. Approving it again in dry-run changes nothing.
- `SYNC_MODE=live` is required before Approve sends `POST`/`PATCH`. The header badge shows **DRY-RUN** or **LIVE**.
- Reject never contacts the CRM.
- Sync, the CLI, and the daily GitHub Action only read (GET).
- `.env` is gitignored. Only `.env.example` is committed.

## Architecture

```
Bellhaven website (HTML)          CRM API (/api/v1/accounts, GET)
  /communities?page=1..3 ─┐         │
  home-page notice ───────┤         │
                          ▼         ▼
                   scraper.py    crm_client.py (writes gated by SYNC_MODE)
                          \         /
                           matcher.py   address-first matching, SOP rules
                               │
                           db.py (SQLite: proposals, sync_runs, audit_log)
                               │
              ┌────────────────┴───────────────┐
        app.py + static/ (review UI)     run.py CLI / daily-sync.yml report
```

| File | Role |
|---|---|
| `src/bellhaven_sync/config.py` | Env loading; `SYNC_MODE` defaults to `dry_run` |
| `src/bellhaven_sync/scraper.py` | Directory pagination plus home-page notice links; detail-page parsing; fixture fetcher |
| `src/bellhaven_sync/crm_client.py` | Paginated GET; POST/PATCH refused (simulated) in dry-run |
| `src/bellhaven_sync/matcher.py` | Normalization, candidate guards, classification, write-payload construction |
| `src/bellhaven_sync/db.py` | SQLite schema, fingerprint-based idempotent upsert, audit log |
| `src/bellhaven_sync/sync_service.py` | Sync orchestration, approve/reject execution, report export |
| `src/bellhaven_sync/app.py` + `static/` | FastAPI JSON API and plain HTML/CSS/JS UI (no build step) |

### Matching rules

1. Candidates must share state and city.
2. Then either the normalized street matches (suffixes and directionals folded: Boulevard→Blvd, Road→Rd, West→W, Northwest→NW, Pike/Pk), or the CRM street is a PO Box and name + ZIP agree.
3. Name similarity alone never matches. This blocks the traps: Amberly Manor (CO vs Hudson OH), Bellhaven of New Carlisle (OH) vs Bellhaven of Carlisle (PA), Union Square Senior Living (240 Market St), Maplewood Senior Care Center (431 Main St).
4. Phone differences and care vocabulary (Short-Term Rehabilitation & Nursing → Skilled Nursing, Memory Support → Memory Care) are not treated as drift.

### Decision rules

| Situation | Proposal |
|---|---|
| Under Bellhaven, fields equal | Confident match, no proposal |
| Under Bellhaven, name/street/ZIP differs | Field fix (PATCH) |
| Not under Bellhaven, revenue > 0 and AR > 0 | CHOW split: POST new account under Bellhaven, then PATCH old account with `chow_current_account` + note. Old `parent_id` and `status` untouched |
| Not under Bellhaven, not both > 0 | Direct re-parent (PATCH `parent_id`), rename if needed |
| Several records at one address, one under Bellhaven | Survivor = Bellhaven record; each other copy gets `duplicate_of_account`, `Inactive`, note. A copy with revenue > 0 or AR > 0 is left unchanged |
| `chow_current_account` already set | Retired by an earlier CHOW split: never proposed for any change |
| Several records at one address, none under Bellhaven (Kettering) | Create one Bellhaven account, mark all legacy records duplicate + Inactive (flagged for reviewer) |
| Website location with no candidate | Create under Bellhaven |
| Bellhaven child not on website | `status = Needs Review` + note; note-only fallback offered if the API returns 422 |

### Idempotency

Each proposal stores a fingerprint over its logical key and the source fields behind it. Re-running sync leaves approved and rejected proposals alone, and a `simulated` proposal stays `simulated` and open. If the source data changes, the fingerprint changes: a new pending proposal is created and any older open version is marked superseded.

Approve and Reject are idempotent too. The first request claims the proposal with an atomic status change (`approving`), so a double-click or a concurrent request sends no second write. It waits up to 30 seconds for the running approval and returns that result with HTTP 200. The first decision stands: approving a rejected proposal, or rejecting an approved one, changes nothing. Superseded proposals are still refused with 409.

If the app dies mid-approval, the claim expires after 5 minutes and the proposal becomes `failed`. Approving it again runs only the steps not recorded as done. If a create was in flight at that moment, its outcome is unknown, so the proposal's error asks you to check the CRM before retrying.

## Review UI

- Mode badge and banner (DRY-RUN / LIVE), **Run Sync**, **Audit Log**.
- KPI strip: pending (includes simulated), simulated, approved, rejected, confident no-op matches, pending by category.
- Tabs: All, CHOW Split, Re-Parent, Field Fix, Create, Duplicate, Kettering 3-Way, Missing from Website, Simulated, Decided.
- Detail pane: website vs CRM evidence table with differing fields highlighted, billing badge showing lifetime revenue and outstanding AR (highlighted as the CHOW trigger on CHOW Split proposals only), exact JSON payload per step, Approve / Reject with optional note.

## Tests

```bash
python -m pytest -v
```

All tests use saved HTML fixtures and an in-memory mock CRM (`httpx.MockTransport`). `tests/conftest.py` also blocks any non-GET request to the live host.

## Daily schedule

`.github/workflows/daily-sync.yml` runs tests, then a read-only sync with `SYNC_MODE=dry_run`, and uploads `reports/pending_proposals.json` and `.md` as an artifact. It needs the `CRM_API_TOKEN` repository secret. It never writes to the CRM.

## Verified results (Dec 23, 2026)

Live read-only sync: 35 website locations (34 directory + Bellhaven Meadows of Findlay from the home page), 121 CRM accounts, 40 HTTP requests, all GET.

| Bucket | Count |
|---|---|
| Confident matches (no-op) | 16 |
| Field/name fix | 9 |
| CHOW split | 2 |
| Direct re-parent | 3 |
| Duplicate losing copies | 5 |
| Kettering 3-way consolidation | 1 |
| Create (missing from CRM) | 4 |
| Missing from website (review) | 3 |
| **Proposals** | **27** |

## Docs

- `docs/WRITEUP.md` — half-page writeup
- `docs/AUDIT_EDGE_CASES.md` — location-by-location classification and edge cases
- `docs/WALKTHROUGH_CHEATSHEET.md` — walkthrough Q&A and demo script
