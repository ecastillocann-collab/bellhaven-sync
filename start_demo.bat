@echo off
REM Bellhaven CRM Sync - practice launcher: separate demo database, dry-run only
setlocal
cd /d "%~dp0"
REM These take precedence over .env and end with this script (setlocal)
set "DB_PATH=data/demo.db"
set "SYNC_MODE=dry_run"
if not exist .venv (
  echo Creating virtual environment...
  py -3 -m venv .venv 2>nul || python -m venv .venv
)
call .venv\Scripts\activate.bat
python -m pip install -q --upgrade pip
python -m pip install -q -r requirements.txt
echo Loading saved fixtures into %DB_PATH% (offline, no token needed)...
python run.py sync --fixtures tests/fixtures
start "" http://127.0.0.1:8000
python run.py serve
