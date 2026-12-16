# AdversIQ Pro — Local AI + Backend + Cloudflare Tunnel Launcher
param(
    [string]$TunnelName = "",
    [int]$Port = 8000
)

$RepoDir = Split-Path -Parent $PSScriptRoot
Set-Location $RepoDir

Write-Host "======================================================================" -ForegroundColor Cyan
Write-Host "  ADVERSIQ PRO - Remote AI Launcher (Backend + Ollama + Cloudflare)" -ForegroundColor Cyan
Write-Host "======================================================================" -ForegroundColor Cyan

# 1. Prevent Windows sleep while serving AI requests
$code = @'
[DllImport("kernel32.dll", CharSet = CharSet.Auto, SetLastError = true)]
public static extern uint SetThreadExecutionState(uint esFlags);
'@
$ste = Add-Type -MemberDefinition $code -Name "PowerUtils" -Namespace Win32 -PassThru
$ste::SetThreadExecutionState([uint32]"0x80000001") | Out-Null
Write-Host "[1/4] Sleep prevention enabled while window is open." -ForegroundColor Green

# Bypass Windows system HTTP proxy for local 127.0.0.1 health checks
[System.Net.WebRequest]::DefaultWebProxy = New-Object System.Net.WebProxy

# 2. Ensure Ollama is running
$ollamaUp = $false
try {
    Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/tags" -TimeoutSec 2 | Out-Null
    $ollamaUp = $true
} catch {}

if ($ollamaUp) {
    Write-Host "[2/4] Ollama already running on 127.0.0.1:11434." -ForegroundColor Green
} else {
    $ollamaExe = "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe"
    if (Test-Path $ollamaExe) {
        Start-Process -FilePath $ollamaExe -ArgumentList "serve" -WindowStyle Hidden
        Start-Sleep -Seconds 3
        Write-Host "[2/4] Started Ollama on 127.0.0.1:11434." -ForegroundColor Green
    } else {
        Write-Host "[2/4] Warning: Ollama executable not found at $ollamaExe" -ForegroundColor Yellow
    }
}

# 3. Start FastAPI backend if not already listening
$backendProc = $null
$backendUp = $false
try {
    Invoke-RestMethod -Uri "http://127.0.0.1:$Port/health" -TimeoutSec 2 | Out-Null
    $backendUp = $true
} catch {}

if ($backendUp) {
    Write-Host "[3/4] AdversIQ Backend already running on http://127.0.0.1:$Port." -ForegroundColor Green
} else {
    $backendProc = Start-Process -FilePath "python" -ArgumentList "run.py" -WorkingDirectory $RepoDir -PassThru -WindowStyle Minimized
    Start-Sleep -Seconds 3
    Write-Host "[3/4] Started AdversIQ Backend (PID $($backendProc.Id)) on http://127.0.0.1:$Port." -ForegroundColor Green
}

# 4. Locate cloudflared and run tunnel in foreground so URL is visible
$cfExe = (Get-Command cloudflared -ErrorAction SilentlyContinue).Source
if (-not $cfExe) {
    foreach ($candidate in @(
        "C:\Program Files (x86)\cloudflared\cloudflared.exe",
        "C:\Program Files\cloudflared\cloudflared.exe"
    )) {
        if (Test-Path $candidate) { $cfExe = $candidate; break }
    }
}

if (-not $cfExe) {
    Write-Host "[4/4] ERROR: cloudflared.exe not found! Install via: winget install Cloudflare.cloudflared" -ForegroundColor Red
    exit 1
}

Write-Host "[4/4] Starting Cloudflare Tunnel -> http://127.0.0.1:$Port ..." -ForegroundColor Cyan
Write-Host "      Waiting for public https://*.trycloudflare.com URL..." -ForegroundColor Yellow
Write-Host "      Press Ctrl+C to stop." -ForegroundColor DarkGray

# Background watcher to print the live Quick Tunnel URL cleanly once ready
Start-Job -ScriptBlock {
    for ($i = 0; $i -lt 30; $i++) {
        Start-Sleep -Seconds 1
        try {
            $qt = Invoke-RestMethod -Uri "http://127.0.0.1:20241/quicktunnel" -TimeoutSec 2
            if ($qt.hostname) {
                $url = "https://$($qt.hostname)"
                Set-Content -Path "$using:RepoDir\tunnel_url.txt" -Value $url -Encoding UTF8
                Write-Host "`n======================================================================" -ForegroundColor Green
                Write-Host "  PUBLIC CLOUDFLARE TUNNEL LIVE: $url" -ForegroundColor Green
                Write-Host "======================================================================`n" -ForegroundColor Green
                break
            }
        } catch {}
    }
} | Out-Null

try {
    if ($TunnelName) {
        & $cfExe tunnel run $TunnelName
    } else {
        & $cfExe tunnel --url "http://127.0.0.1:$Port"
    }
} finally {
    if ($backendProc -and -not $backendProc.HasExited) {
        Write-Host "`nStopping AdversIQ Backend (PID $($backendProc.Id))..." -ForegroundColor Yellow
        Stop-Process -Id $backendProc.Id -Force -ErrorAction SilentlyContinue
    }
}
