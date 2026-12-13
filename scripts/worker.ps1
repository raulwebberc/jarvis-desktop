# Runs the Jarvis home-PC worker and restarts it if it ever stops.
# Started automatically at log-on by the scheduled task that setup-pc.ps1 creates.
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
$log = Join-Path $root "data\worker.log"
New-Item -ItemType Directory -Force -Path (Join-Path $root "data") | Out-Null
$env:Path = "$env:USERPROFILE\.local\bin;$env:Path"

# Redis lives in WSL. Start it, and keep WSL running (Windows stops idle WSL after a few seconds).
$distro = ((wsl -l -q 2>$null) -replace "`0", "" | Where-Object { $_ -match "^Ubuntu" } | Select-Object -First 1)
if ($distro) {
    $distro = $distro.Trim()
    Start-Process wsl -ArgumentList "-d $distro -u root -- sh -c 'service redis-server start; exec sleep infinity'" -WindowStyle Hidden
    Start-Sleep -Seconds 3
    "$(Get-Date -Format s) started Redis in WSL ($distro)" | Add-Content $log
} else {
    "$(Get-Date -Format s) WARNING: no Ubuntu WSL found; is Redis running somewhere else?" | Add-Content $log
}

Set-Location (Join-Path $root "core")
# The worker logs to stderr. Windows PowerShell turns a program's stderr into error records
# (NativeCommandError) and can stop the script, so cmd does the redirection instead.
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
while ($true) {
    "$(Get-Date -Format s) starting worker" | Add-Content $log
    try {
        $p = Start-Process cmd.exe -ArgumentList "/d /c uv run jarvis-worker >> `"$log`" 2>&1" -NoNewWindow -Wait -PassThru
        $code = $p.ExitCode
    } catch { $code = "error: $_" }
    "$(Get-Date -Format s) worker stopped (exit $code); restarting in 10 s" | Add-Content $log
    Start-Sleep -Seconds 10
}
