@echo off
cd /d "%~dp0backend"
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
if not exist .venv\Scripts\python.exe %PY% -m venv .venv || goto :fail
.venv\Scripts\python.exe -m pip install -q -r requirements.txt || goto :fail
if not exist .env copy .env.example .env >nul
start "" cmd /c "timeout /t 4 >nul && start http://127.0.0.1:8000"
.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
:fail
pause
