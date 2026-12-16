# Windows equivalent of the Makefile:  .\tasks.ps1 <target> [-Date 2026-12-20]
param(
    [Parameter(Position = 0)][string]$Target = "help",
    [string]$Date = ""
)
$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot
$DbtDir = Join-Path $Root "dbt\mandi"
if (-not $env:MANDI_DUCKDB_PATH) { $env:MANDI_DUCKDB_PATH = Join-Path $Root "data\warehouse\mandi.duckdb" }
Set-Location $Root

function Run([string]$cmd) {
    Write-Host "> $cmd" -ForegroundColor Cyan
    Invoke-Expression $cmd
    if ($LASTEXITCODE -ne 0) { throw "failed: $cmd" }
}
function Invoke-Dbt([string]$dbtArgs) {
    Push-Location $DbtDir
    try { Run "dbt $dbtArgs --profiles-dir ." } finally { Pop-Location }
}

$targets = [ordered]@{
    "install"   = { Run 'python -m pip install -e ".[dev,dbt,app]"'; Run "pre-commit install" }
    "sync-raw"  = {
        if (Test-Path "data\raw\.git") { Run "git -C data/raw pull --ff-only origin raw-snapshots" }
        else { $o = git remote get-url origin; Run "git clone --depth 1 --branch raw-snapshots $o data/raw" }
    }
    "capture"   = { Run "python scripts/capture_push.py" }
    "ingest"    = {
        $d = if ($Date) { $Date } else { python -c "from ingestion.snapshot import today_ist; print(today_ist())" }
        Run "python -m ingestion.snapshot --date $d"
        Run "python -m ingestion.load_raw --date $d"
    }
    "load"      = { Run "python -m ingestion.load_raw" }
    "er"        = { Run "python -m entity_resolution.match_markets" }
    "geocode"   = { Run "python -m entity_resolution.geocode" }
    "reference" = { Run "python -m ingestion.load_reference" }
    "dbt"       = {
        Invoke-Dbt "deps"; Invoke-Dbt "build"
        Run "python scripts/record_dbt_results.py"
        Invoke-Dbt "run --select mart_data_health_daily"
    }
    "export"    = { Run "python scripts/export_app_data.py" }
    "build"     = { foreach ($t in "load", "er", "reference", "dbt", "export") { & $targets[$t] } }
    "backfill"  = { & $targets["sync-raw"]; & $targets["build"] }
    "test"      = { Run "python -m pytest" }
    "lint"      = { Run "ruff check ."; Run "ruff format --check ."; Run "sqlfluff lint dbt/mandi/models dbt/mandi/tests" }
    "e2e"       = { Run "bash scripts/e2e_fixtures.sh" }
    "app"       = { Run "streamlit run app/streamlit_app.py" }
    "docs"      = { Invoke-Dbt "docs generate"; Invoke-Dbt "docs serve" }
    "up"        = { Run "docker compose up -d --build" }
    "down"      = { Run "docker compose down" }
}

if ($Target -eq "help" -or -not $targets.Contains($Target)) {
    Write-Host "usage: .\tasks.ps1 <target> [-Date YYYY-MM-DD]"
    Write-Host "targets: $($targets.Keys -join ', ')"
    exit 0
}
& $targets[$Target]
