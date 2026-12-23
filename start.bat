@echo off
REM Bellhaven CRM Sync - one-click launcher for Windows
cd /d "%~dp0"
if not exist .venv (
  echo Creating virtual environment...
  py -3 -m venv .venv 2>nul || python -m venv .venv
)
call .venv\Scripts\activate.bat
python -m pip install -q --upgrade pip
python -m pip install -q -r requirements.txt
if not exist .env (
  copy .env.example .env >nul
  echo Created .env from .env.example. Add CRM_API_TOKEN to .env, then run start.bat again.
  pause
  exit /b 0
)
echo Running initial read-only sync...
python run.py sync
start "" http://127.0.0.1:8000
python run.py serve
