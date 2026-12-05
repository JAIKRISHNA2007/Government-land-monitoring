param([switch]$Research)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot
$runtime = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $runtime)) { throw 'Development runtime missing. Follow docs/LOCAL_DEVELOPMENT.md.' }
$port = if ($Research) { 8502 } else { 8503 }
$module = if ($Research) { 'src/landwatch/ui.py' } else { 'src/landwatch/presentation_ui.py' }
$existing = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
if ($existing) {
    $owner = Get-CimInstance Win32_Process -Filter "ProcessId = $($existing[0].OwningProcess)"
    if ($owner.CommandLine -notlike "*$module*") { throw "Port $port belongs to another application. It was not modified." }
} else {
    $logs = Join-Path $projectRoot 'runs\presentation'
    New-Item -ItemType Directory -Path $logs -Force | Out-Null
    Start-Process -FilePath $runtime -ArgumentList "-m streamlit run $module --server.address 127.0.0.1 --server.port $port --server.headless true --browser.gatherUsageStats false" -WorkingDirectory $projectRoot -WindowStyle Hidden -RedirectStandardOutput "$logs\launcher-$port.stdout.log" -RedirectStandardError "$logs\launcher-$port.stderr.log" | Out-Null
}
$ready = $false
for ($attempt = 0; $attempt -lt 30; $attempt++) {
        try {
            $health = Invoke-WebRequest -Uri "http://127.0.0.1:$port/_stcore/health" -UseBasicParsing -TimeoutSec 2
            if ($health.StatusCode -eq 200) { $ready = $true; break }
        } catch { Start-Sleep -Milliseconds 500 }
}
if (-not $ready) { throw "Landwatch is not responding on port $port. See runs/presentation logs." }
Start-Process "http://127.0.0.1:$port/"
