# Write data/backend.json for Pi → PC dev backend (Tailscale + LAN fallbacks)
param(
  [string]$TailscaleIp = "",
  [string]$LanIp = "",
  [int]$Port = 4002
)

$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Cfg = Join-Path $Root "data\backend.json"

if (-not $TailscaleIp) {
  $TailscaleIp = (
    Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object { $_.IPAddress -match '^100\.' } |
    Select-Object -First 1 -ExpandProperty IPAddress
  )
}
if (-not $LanIp) {
  $LanIp = (
    Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object {
      $_.InterfaceAlias -notmatch 'Loopback|Tailscale' -and
      $_.IPAddress -notlike '169.*' -and
      $_.IPAddress -notmatch '^100\.'
    } |
    Select-Object -First 1 -ExpandProperty IPAddress
  )
}
if (-not $TailscaleIp) { $TailscaleIp = "100.90.128.80" }
if (-not $LanIp) { $LanIp = "192.168.1.72" }

$primary = "http://${TailscaleIp}:${Port}"
$fallback = @("http://${LanIp}:${Port}")
$obj = @{
  backendBaseUrl       = $primary
  backendFallbackUrls  = $fallback
  _networkNote         = "Pi: Tailscale first (MDVR LAN cannot route to PC WiFi). Restart HMI after copy."
  canRequireResponse   = $false
  cameraAutoSave       = $true
  cameraClipSec        = 120
}
$json = ($obj | ConvertTo-Json -Depth 4)
[System.IO.File]::WriteAllText($Cfg, $json + "`n", [System.Text.UTF8Encoding]::new($false))
Write-Host "Wrote $Cfg"
Write-Host "  Pi primary:   $primary"
Write-Host "  Pi fallback:  $($fallback[0])"
Write-Host "From Pi test: curl -m 5 $primary/api/health"
Write-Host "PC firewall:  Monitor plc ui\backend\scripts\open-firewall-4002.bat (Admin)"