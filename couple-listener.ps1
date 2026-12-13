$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
function Get-CoupleListener([int]$port) {
    $ids = netstat -ano | Select-String "^\s*TCP\s+\S+:$port\s+\S+\s+LISTENING\s+(\d+)\s*$" |
        ForEach-Object { [int]$_.Matches[0].Groups[1].Value } | Sort-Object -Unique
    foreach ($id in $ids) {
        $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$id"
        $cmd = $proc.CommandLine
        $backend = [regex]::Escape("$root\run_backend.py")
        $vite = [regex]::Escape("$root\mobile\node_modules\")
        if (($port -eq 8000 -and $proc.Name -eq 'python.exe' -and $cmd -match "(?:^|[\s\x22])$backend(?:[\s\x22]|$)") -or
            ($port -eq 5173 -and $proc.Name -eq 'node.exe' -and $cmd -match "(?:^|[\s\x22])$vite[^\x22]*vite[\\/]bin[\\/]vite\.js(?:[\s\x22]|$)")) {
            Get-Process -Id $id -ErrorAction Stop
        } else { throw "Port $port belongs to an unverified process ($id). No action taken on it." }
    }
}
