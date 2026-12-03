# AdversIQ Pro — Local AI + Cloudflare Tunnel Supervisor Script
# Prevents Windows sleep while running and restarts services if needed.
param(
    [string]$TunnelName = "",
    [int]$Port = 8000
)

# Prevent system sleep while this supervisor is active (PowerShell/Win32 SetThreadExecutionState)
$code = @'
[DllImport("kernel32.dll", CharSet = CharSet.Auto, SetLastError = true)]
public static extern uint SetThreadExecutionState(uint esFlags);
'@
$ste = Add-Type -MemberDefinition $code -Name "PowerUtils" -Namespace Win32 -PassThru
# ES_CONTINUOUS (0x80000000) | ES_SYSTEM_REQUIRED (0x00000001)
$ste::SetThreadExecutionState([uint32]"0x80000001") | Out-Null
Write-Host "[AdversIQ] Sleep prevention active while serving AI requests."

# Ensure Ollama is running
$ollamaExe = "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe"
if (Test-Path $ollamaExe) {
    Start-Process -FilePath $ollamaExe -ArgumentList "serve" -WindowStyle Hidden
    Start-Sleep -Seconds 2
}

# Start FastAPI backend
$backend = Start-Process -FilePath "python" -ArgumentList "run.py" -PassThru -NoNewWindow

# Start Cloudflare Tunnel
$cfArgs = if ($TunnelName) { "tunnel run $TunnelName" } else { "tunnel --url http://127.0.0.1:$Port" }
$tunnel = Start-Process -FilePath "cloudflared" -ArgumentList $cfArgs -PassThru -NoNewWindow

Write-Host "[AdversIQ] Backend PID $($backend.Id) and Cloudflared PID $($tunnel.Id) started."
Wait-Process -Id $backend.Id, $tunnel.Id
