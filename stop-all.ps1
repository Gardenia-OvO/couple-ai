. "$PSScriptRoot\couple-listener.ps1"
foreach ($port in 5173,8000) {
    Get-CoupleListener $port | ForEach-Object {
        Stop-Process -InputObject $_ -Force -ErrorAction Stop
        $_.WaitForExit(5000) | Out-Null
        if (!$_.HasExited) { throw "Timeout stopping $port" }
        Write-Host "Stopped CoupleAI on $port"
    }
}
