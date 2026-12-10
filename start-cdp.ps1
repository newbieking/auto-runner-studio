param(
    [int]$Port = 9222,
    [string]$Url = ""
)

$ErrorActionPreference = "Stop"

function Get-CdpVersion {
    try {
        return Invoke-RestMethod -Uri "http://127.0.0.1:$Port/json/version" -TimeoutSec 1
    } catch {
        return $null
    }
}

$ready = Get-CdpVersion
if ($ready) {
    Write-Host "CDP already ready on 127.0.0.1:$Port ($($ready.Browser))"
    if ($Url) {
        Write-Host "Open this URL in that Chrome window: $Url"
    }
    exit 0
}

$listener = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
    Select-Object -First 1
if ($listener) {
    Write-Host "Port $Port is already in use by PID $($listener.OwningProcess), but it is not a CDP endpoint. Use -Port with another port." -ForegroundColor Red
    exit 1
}

$chrome = @(
    "C:\Program Files\Google\Chrome\Application\chrome.exe",
    "C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe"
) | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (-not $chrome) {
    Write-Host "Chrome executable not found." -ForegroundColor Red
    exit 1
}

$scriptRoot = if ($PSScriptRoot) { $PSScriptRoot } else { (Get-Location).Path }
$profileDir = Join-Path $scriptRoot ".chrome-auto-runner"
$arguments = @(
    "--remote-debugging-port=$Port",
    "--user-data-dir=`"$profileDir`"",
    "--remote-allow-origins=*"
)
if ($Url) {
    $arguments += "`"$Url`""
}

Write-Host "Starting Chrome with CDP on 127.0.0.1:$Port"
Write-Host "User data dir: $profileDir"
Start-Process -FilePath $chrome -ArgumentList $arguments

$deadline = (Get-Date).AddSeconds(15)
do {
    Start-Sleep -Milliseconds 300
    $ready = Get-CdpVersion
    if ($ready) {
        Write-Host "CDP ready: 127.0.0.1:$Port ($($ready.Browser))"
        exit 0
    }
} while ((Get-Date) -lt $deadline)

Write-Host @"
CDP did not become ready on 127.0.0.1:$Port.
Close every Chrome window that uses this user data directory and retry:
$profileDir
If Chrome is already running with the same profile, the new launch only opens a tab in the existing process and does not enable the debugging port.
"@ -ForegroundColor Red
exit 1
