param([switch]$Lan,[switch]$NoBrowser)
. "$PSScriptRoot\couple-listener.ps1"
New-Item -ItemType Directory -Force "$root\.tools" | Out-Null
$env:TMP = $env:TEMP = Join-Path $root ".tmp"
New-Item -ItemType Directory -Force $env:TEMP | Out-Null
$python = "$root\.venv\Scripts\python.exe"
$vite = "$root\mobile\node_modules\vite\bin\vite.js"
$node = (Get-Command node.exe).Source
foreach ($file in $python,$vite) { if (!(Test-Path $file)) { throw "Missing $file" } }
$api = Get-CoupleListener 8000
$web = Get-CoupleListener 5173
$bind = if ($Lan) { '0.0.0.0' } else { '127.0.0.1' }
if (!$api) {
    Start-Process $python -ArgumentList ('"{0}\run_backend.py" 127.0.0.1 8000' -f $root) -WorkingDirectory $root -WindowStyle Hidden -RedirectStandardOutput "$root\.tools\backend.log" -RedirectStandardError "$root\.tools\backend.err"
}
if (!$web) {
    Start-Process $node -ArgumentList ('"{0}" --host {1} --port 5173 --strictPort' -f $vite,$bind) -WorkingDirectory "$root\mobile" -WindowStyle Hidden -RedirectStandardOutput "$root\.tools\frontend.log" -RedirectStandardError "$root\.tools\frontend.err"
}
$url = 'http://127.0.0.1:5173'
$end = (Get-Date).AddSeconds(90)
do {
    try {
        $health = Invoke-RestMethod http://127.0.0.1:8000/health -TimeoutSec 3
        $page = Invoke-WebRequest $url -UseBasicParsing -TimeoutSec 3
        $vue = Invoke-WebRequest "$url/src/App.vue" -UseBasicParsing -TimeoutSec 3
        if ($health.status -eq 'ok' -and $page.Content -match 'id=.app.' -and $vue.Headers['Content-Type'] -match 'javascript') {
            Write-Host "CoupleAI ready: $url"
            if (!$NoBrowser) { Start-Process $url }
            exit 0
        }
    } catch { $detail = $_.Exception.Message }
    Start-Sleep -Milliseconds 750
} while ((Get-Date) -lt $end)
throw "Startup failed. Check .tools\backend.err and .tools\frontend.err. $detail"
