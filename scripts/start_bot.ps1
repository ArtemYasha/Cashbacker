$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Python = Join-Path $Root ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $Python)) {
    throw "Не найден Python виртуального окружения: $Python"
}

Push-Location $Root
try {
    & $Python main.py
}
finally {
    Pop-Location
}
