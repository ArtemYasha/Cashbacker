@echo off
setlocal
cd /d "%~dp0\.."

set "PYTHON=.venv\Scripts\python.exe"
if not exist "%PYTHON%" (
  echo Python virtual environment not found: %PYTHON%
  exit /b 1
)

"%PYTHON%" -c "from services.backups import backup_database; print(backup_database())"
