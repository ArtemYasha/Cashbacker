@echo off
setlocal
cd /d "%~dp0\.."

set "PYTHON=.venv\Scripts\python.exe"
if not exist "%PYTHON%" (
  echo Python virtual environment not found: %PYTHON%
  exit /b 1
)

"%PYTHON%" -m unittest discover -s tests -v || exit /b 1
"%PYTHON%" -m compileall -q main.py config.py handlers services tests scripts || exit /b 1
"%PYTHON%" -c "import main; print('main import ok')" || exit /b 1
"%PYTHON%" -m pip check || exit /b 1
"%PYTHON%" scripts\check_ready.py || exit /b 1
