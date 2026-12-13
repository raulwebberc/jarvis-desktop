# Jarvis home-PC setup (Windows 10/11). Run in PowerShell **as Administrator** from the JARVIS folder:
#   powershell -ExecutionPolicy Bypass -File .\scripts\setup-pc.ps1
#
# What it does (each step is skipped if already done):
#   1. Installs uv (Python manager) and the worker's Python packages (light: no voice/AI libraries)
#   2. Creates .env from .env.example
#   3. Sets up Redis inside WSL (Ubuntu) with a strong password, saving data to disk
#   4. Lets your Tailscale devices (and only them) reach Redis
#   5. Keeps the PC from sleeping when plugged in
#   6. Starts the worker automatically when you log in
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
function Step($t) { Write-Host "`n== $t" -ForegroundColor Cyan }
function Ok($t) { Write-Host "   $t" -ForegroundColor Green }
function Warn($t) { Write-Host "   $t" -ForegroundColor Yellow }

$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) { Write-Host "Please run this in PowerShell opened with 'Run as administrator'." -ForegroundColor Red; exit 1 }

# ── 1. uv + Python packages ───────────────────────────────────────────────
Step "Python packages"
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Warn "Installing uv (from astral.sh, the official installer)…"
    powershell -ExecutionPolicy Bypass -c "irm https://astral.sh/uv/install.ps1 | iex"
    $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
}
Push-Location (Join-Path $root "core")
uv sync
Pop-Location
Ok "Worker packages installed"

# ── 2. .env ───────────────────────────────────────────────────────────────
Step ".env settings file"
$envFile = Join-Path $root ".env"
if (-not (Test-Path $envFile)) { Copy-Item (Join-Path $root ".env.example") $envFile; Ok "Created .env" } else { Ok ".env already exists" }

# ── 3. Redis in WSL ───────────────────────────────────────────────────────
Step "Redis (inside WSL Ubuntu)"
$distros = (wsl -l -q 2>$null) -replace "`0", "" | Where-Object { $_ -match "\S" }
if (-not ($distros -match "^Ubuntu")) {
    Warn "WSL with Ubuntu isn't installed yet. Run:  wsl --install -d Ubuntu"
    Warn "Restart the PC, open Ubuntu once to create a user, then run this script again."
    exit 1
}
$distro = ($distros | Where-Object { $_ -match "^Ubuntu" } | Select-Object -First 1).Trim()

# Mirrored networking: Redis in WSL becomes reachable on the PC's own addresses (incl. Tailscale).
$wslcfg = Join-Path $env:USERPROFILE ".wslconfig"
$cfg = if (Test-Path $wslcfg) { Get-Content $wslcfg -Raw } else { "" }
if ($cfg -notmatch "networkingMode\s*=\s*mirrored") {
    if ($cfg -notmatch "\[wsl2\]") { $cfg += "`n[wsl2]`n" }
    $cfg = $cfg -replace "\[wsl2\]", "[wsl2]`nnetworkingMode=mirrored"
    Set-Content -Path $wslcfg -Value $cfg.Trim()
    wsl --shutdown
    Ok "WSL set to mirrored networking"
}

$passFile = Join-Path $root "data\redis-password.txt"
New-Item -ItemType Directory -Force -Path (Join-Path $root "data") | Out-Null
if (Test-Path $passFile) { $pass = (Get-Content $passFile -Raw).Trim() } else {
    $bytes = New-Object byte[] 24
    [Security.Cryptography.RNGCryptoServiceProvider]::Create().GetBytes($bytes)
    $pass = ($bytes | ForEach-Object { $_.ToString("x2") }) -join ""
    Set-Content -Path $passFile -Value $pass
}
$conf = @"
# Jarvis job board. Only reachable with the password, and the firewall only lets Tailscale devices in.
bind 0.0.0.0 -::*
protected-mode yes
port 6379
requirepass $pass
appendonly yes
"@
$tmp = Join-Path $env:TEMP "jarvis-redis.conf"
Set-Content -Path $tmp -Value $conf -Encoding ascii
$wslTmp = (wsl -d $distro wslpath -a ($tmp -replace "\\", "/")).Trim()
wsl -d $distro -u root -- bash -c "command -v redis-server >/dev/null || (apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq redis-server) && install -m 640 -o redis -g redis '$wslTmp' /etc/redis/jarvis.conf && (grep -q 'include /etc/redis/jarvis.conf' /etc/redis/redis.conf || echo 'include /etc/redis/jarvis.conf' >> /etc/redis/redis.conf) && sed -i 's/^bind 127.0.0.1 -::1/# bind 127.0.0.1 -::1/' /etc/redis/redis.conf && service redis-server restart"
Remove-Item $tmp
$pong = wsl -d $distro -- redis-cli -a $pass --no-auth-warning ping
if ($pong -match "PONG") { Ok "Redis is running" } else { Warn "Redis didn't answer: $pong" }

# Use it from the worker on this PC.
$envText = Get-Content $envFile -Raw
$localUrl = "JARVIS_REDIS_URL=redis://:$pass@127.0.0.1:6379/0"
if ($envText -notmatch "(?m)^JARVIS_REDIS_URL=") { Add-Content $envFile "`n$localUrl"; Ok "Added JARVIS_REDIS_URL to .env" }

# ── 4. Firewall: only Tailscale devices may reach Redis ──────────────────
Step "Firewall"
$tsRange = "100.64.0.0/10"
if (-not (Get-NetFirewallRule -Name "JarvisRedisTailscale" -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -Name "JarvisRedisTailscale" -DisplayName "Jarvis Redis (Tailscale only)" -Direction Inbound -Protocol TCP -LocalPort 6379 -RemoteAddress $tsRange -Action Allow | Out-Null
}
try {
    if (-not (Get-NetFirewallHyperVRule -Name "JarvisRedisWSL" -ErrorAction SilentlyContinue)) {
        New-NetFirewallHyperVRule -Name "JarvisRedisWSL" -DisplayName "Jarvis Redis in WSL (Tailscale only)" -Direction Inbound -VMCreatorId "{40E0AC32-46A5-438A-A0B2-2B479E8F2E90}" -Protocol TCP -LocalPorts 6379 -RemoteAddresses $tsRange | Out-Null
    }
    Ok "Port 6379 open to Tailscale devices only"
} catch { Warn "Couldn't add the WSL firewall rule automatically (older Windows?). See SETUP-PC.md > Troubleshooting." }

# ── 5. Stay awake ────────────────────────────────────────────────────────
Step "Power"
powercfg /change standby-timeout-ac 0
powercfg /change hibernate-timeout-ac 0
Ok "The PC won't sleep while plugged in (the screen can still turn off)"

# ── 6. Start at log-on ───────────────────────────────────────────────────
Step "Auto-start"
$worker = Join-Path $root "scripts\worker.ps1"
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$worker`""
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName "Jarvis Worker" -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
Ok "The worker starts when you log in (task 'Jarvis Worker')"

$tsName = try { ((tailscale status --json | ConvertFrom-Json).Self.DNSName -split "\.")[0] } catch { "jarvis-pc" }
Write-Host "`n================ DONE ================" -ForegroundColor Cyan
Write-Host "Put this line in ~/JARVIS/.env on your Mac (then restart Jarvis there):`n"
Write-Host "JARVIS_REDIS_URL=redis://:$pass@$($tsName):6379/0" -ForegroundColor White
Write-Host "`nNext: add your Telegram bot to .env (see SETUP-PC.md), then start the worker:"
Write-Host "   Start-ScheduledTask 'Jarvis Worker'    (logs: data\worker.log)"
