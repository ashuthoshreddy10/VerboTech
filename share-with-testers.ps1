# Runs the VerboTech server on this PC and gives it a public https address, for
# a small group of testers. Double-click share-with-testers.cmd to start it.
# Closing the window takes the server offline again.
#
#   -LocalOnly   start with the same settings but no public address
param([switch]$LocalOnly, [string]$Site = "https://verbo-tech.vercel.app")

$ErrorActionPreference = "Stop"
# Not 8000: the development server there has looser settings and must stay private.
$port = 8010
$backend = Join-Path $PSScriptRoot "confidence-backend"
$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"

function Stop-WithHelp([string]$message) {
    Write-Host "`n$message`n" -ForegroundColor Yellow
    exit 1
}

function Test-Health([string]$url) {
    try { return (Invoke-RestMethod "$url/health" -TimeoutSec 10).database -eq "ok" } catch { return $false }
}

if (-not (Test-Path $python)) { Stop-WithHelp "Python was not found at $python. See docs/setup.md." }
if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) {
    Stop-WithHelp "Something already uses port $port. The server may be running in another window."
}

if (-not $LocalOnly) {
    $tailscale = (Get-Command tailscale -ErrorAction SilentlyContinue).Source
    if (-not $tailscale) { $tailscale = "$env:ProgramFiles\Tailscale\tailscale.exe" }
    if (-not (Test-Path $tailscale)) {
        Stop-WithHelp "Tailscale is not installed. Get it from https://tailscale.com/download, sign in, then run this again."
    }
    $status = $null
    try { $status = & $tailscale status --json | Out-String | ConvertFrom-Json } catch { }
    if (-not $status -or $status.BackendState -ne "Running") {
        Stop-WithHelp "Tailscale is not connected. Open it from the Start menu, sign in, then run this again."
    }
    $address = "https://" + $status.Self.DNSName.TrimEnd(".")
}

# These apply to this window only and win over confidence-backend\.env.
$env:HOST = "127.0.0.1"          # reachable through the tunnel, not from the local network
$env:PORT = "$port"
$env:RELOAD = "false"
$env:REQUIRE_CONSENT = "true"
$env:INVITE_ONLY = "true"         # only people invited to the trial can use it
$env:CORS_ALLOW_ORIGINS = $Site
$env:AUTH_DEV_BYPASS_TOKEN = ""  # the test sign-in must never work here

# With nobody invited and nobody able to invite, the site would turn everyone away.
Push-Location $backend
try { $trial = & $python -m jobs.pilot list | Out-String } finally { Pop-Location }
if ($trial -match "ADMIN_EMAILS is empty" -and $trial -notmatch "(?m)\b(joined|invited)\s*$") {
    Stop-WithHelp "Nobody can use the trial yet. Add a line ADMIN_EMAILS=your sign-in email to confidence-backend\.env, then run this again."
}

# Keep the PC awake while this window is open. The screen may still turn off.
Add-Type -Namespace VerboTech -Name Power -MemberDefinition '[DllImport("kernel32.dll")] public static extern uint SetThreadExecutionState(uint flags);'
[void][VerboTech.Power]::SetThreadExecutionState([uint32]2147483649)

$server = $null
$tunnel = $null
try {
    Write-Host "Starting the server. This takes up to a minute..."
    $server = Start-Process $python -ArgumentList "main.py" -WorkingDirectory $backend -NoNewWindow -PassThru
    $deadline = (Get-Date).AddMinutes(3)
    while (-not (Test-Health "http://127.0.0.1:$port")) {
        if ($server.HasExited) { Stop-WithHelp "The server stopped while starting. The reason is in the text above." }
        if ((Get-Date) -gt $deadline) { Stop-WithHelp "The server did not start within 3 minutes." }
        Start-Sleep -Seconds 1
    }

    if ($LocalOnly) {
        Write-Host "`nReady on http://127.0.0.1:$port (this PC only). Press Ctrl+C to stop.`n" -ForegroundColor Green
    }
    else {
        # In the foreground, so the address stops working when this window closes.
        # The first time, Tailscale prints a link for allowing public addresses.
        $tunnel = Start-Process $tailscale -ArgumentList "funnel", "$port" -NoNewWindow -PassThru
        $deadline = (Get-Date).AddMinutes(10)
        while (-not (Test-Health $address)) {
            if ($tunnel.HasExited) { Stop-WithHelp "Tailscale could not open a public address. The reason is in the text above." }
            if ((Get-Date) -gt $deadline) { Stop-WithHelp "The public address did not answer within 10 minutes." }
            Start-Sleep -Seconds 3
        }
        Write-Host "`nOnline at $address" -ForegroundColor Green
        Write-Host "Keep this window open and the PC on. Press Ctrl+C to go offline.`n"
    }

    while (-not $server.HasExited -and ($LocalOnly -or -not $tunnel.HasExited)) { Start-Sleep -Seconds 2 }
    Stop-WithHelp "The server or its public address stopped. Run this again to go back online."
}
finally {
    foreach ($process in $tunnel, $server) {
        if ($process -and -not $process.HasExited) { & taskkill.exe /PID $process.Id /T /F *> $null }
    }
}
