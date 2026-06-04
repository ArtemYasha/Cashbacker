$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Python = Join-Path $Root ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $Python)) {
    throw "Не найден Python виртуального окружения: $Python"
}

Push-Location $Root
try {
    & $Python -c "from services.backups import backup_database; print(backup_database())"
}
finally {
    Pop-Location
}
