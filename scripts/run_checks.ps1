$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Python = Join-Path $Root ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $Python)) {
    throw "Не найден Python виртуального окружения: $Python"
}

Push-Location $Root
try {
    & $Python -m unittest discover -s tests -v
    & $Python -m compileall -q main.py config.py handlers services tests scripts
    & $Python -c "import main; print('main import ok')"
    & $Python -m pip check
    & $Python scripts\check_ready.py
}
finally {
    Pop-Location
}
