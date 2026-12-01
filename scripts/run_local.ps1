<#
  Tryb lokalny: jeden przebieg bota z Twojego komputera (przydatny, gdy sklepy blokują serwery GitHuba).
  Użycie:  .\scripts\run_local.ps1            (przebieg + alerty + eksport dashboardu)
           .\scripts\run_local.ps1 -DryRun    (bez zapisu i bez alertów)
           .\scripts\run_local.ps1 -PushData  (po przebiegu wypchnij bazę na gałąź "data" na GitHubie)
  Webhook Discorda czytany jest ze zmiennej DISCORD_WEBHOOK_URL albo z pliku .env (nigdy nie jest wypisywany).
#>
param(
    [switch]$DryRun,
    [switch]$PushData
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { throw "Brak .venv. Utwórz: py -3.12 -m venv .venv; .venv\Scripts\pip install -r requirements.txt" }

$env:PYTHONIOENCODING = "utf-8"
New-Item -ItemType Directory -Force -Path (Join-Path $root "data\logs") | Out-Null
$log = Join-Path $root ("data\logs\run-" + (Get-Date -Format "yyyyMMdd-HHmm") + ".txt")

if ($DryRun) { & $py -m gpubot run --dry-run *>&1 | Tee-Object -FilePath $log }
else         { & $py -m gpubot run *>&1 | Tee-Object -FilePath $log }
if ($LASTEXITCODE -ne 0) { throw "Przebieg zakończył się błędem (kod $LASTEXITCODE). Log: $log" }

# Zostaw 30 ostatnich logów
Get-ChildItem (Join-Path $root "data\logs") -Filter "run-*.txt" | Sort-Object LastWriteTime -Descending | Select-Object -Skip 30 | Remove-Item -Force

if ($PushData -and -not $DryRun) {
    $db = Join-Path $root "data\prices.db"
    if (-not (Test-Path $db)) { throw "Brak bazy $db" }
    $tmp = Join-Path $env:TEMP ("gpubot-data-" + [guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Path $tmp | Out-Null
    try {
        $remote = (git -C $root remote get-url origin)
        Copy-Item $db (Join-Path $tmp "prices.db")
        git -C $tmp init -q -b data
        git -C $tmp add prices.db
        git -C $tmp commit -q -m ("Baza cen (lokalnie) " + (Get-Date -Format "yyyy-MM-dd HH:mm"))
        git -C $tmp push -q --force $remote data
        Write-Host "Baza wypchnięta na gałąź data."
    } finally { Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue }
}
