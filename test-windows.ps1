$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$env:TEMP = $env:TMP = Join-Path $PSScriptRoot '.tmp'
New-Item -ItemType Directory -Force $env:TEMP | Out-Null
$env:PYTHONUTF8 = '1'
& "$PSScriptRoot\.venv\Scripts\python.exe" -m pytest @args
exit $LASTEXITCODE
