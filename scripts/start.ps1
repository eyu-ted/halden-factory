# Start the front door (this window) and the ngrok tunnel (a second window).
# Usage from delivery-harness\:   .\scripts\start.ps1 -Domain driving-canon-saffron.ngrok-free.dev
param([string]$Domain = "driving-canon-saffron.ngrok-free.dev")

$here = Split-Path -Parent $PSScriptRoot
Set-Location $here

$ngrok = (Get-Command ngrok -ErrorAction SilentlyContinue).Source
if (-not $ngrok) {
    $ngrok = "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\Ngrok.Ngrok_Microsoft.Winget.Source_8wekyb3d8bbwe\ngrok.exe"
}
if ($Domain -ne "") {
    # ngrok 3.3 uses --domain (newer versions also accept --url)
    Start-Process powershell -ArgumentList "-NoExit", "-Command", "& '$ngrok' http --domain=$Domain 8080"
    Write-Host "Tunnel starting: https://$Domain/mcp -> http://127.0.0.1:8080/mcp"
}

& "$here\.venv\Scripts\python.exe" -m factory
