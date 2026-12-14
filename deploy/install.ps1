# BeeHerd for Windows in one line, no administrator rights (PowerShell 5.1 or 7):
#   irm https://raw.githubusercontent.com/Githarold/beeherd/main/deploy/install.ps1 | iex
# It downloads BeeHerd-Setup.exe from the latest release, checks it against the release's SHA256SUMS, installs it for
# this user (%LOCALAPPDATA%\Programs\BeeHerd, Start menu), the same as running Setup yourself, and opens BeeHerd.
# Stops on any mismatch and installs nothing. $env:BEEHERD_RELEASE_BASE: another folder URL holding the assets (tests,
# mirrors). $env:BEEHERD_NO_OPEN=1: install only.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'  # Invoke-WebRequest crawls while it draws a progress bar
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor 3072  # TLS 1.2 on PowerShell 5.1
$base = if ($env:BEEHERD_RELEASE_BASE) { $env:BEEHERD_RELEASE_BASE.TrimEnd('/') } else { 'https://github.com/Githarold/beeherd/releases/latest/download' }
$tmp = Join-Path ([IO.Path]::GetTempPath()) ('beeherd-' + [guid]::NewGuid())
New-Item -ItemType Directory $tmp | Out-Null
try {
  Invoke-WebRequest "$base/SHA256SUMS" -OutFile "$tmp\SHA256SUMS" -UseBasicParsing
  Invoke-WebRequest "$base/BeeHerd-Setup.exe" -OutFile "$tmp\BeeHerd-Setup.exe" -UseBasicParsing
  $want = @(Get-Content "$tmp\SHA256SUMS" | ForEach-Object { if ($_ -match '^([0-9a-fA-F]{64})\s+\*?BeeHerd-Setup\.exe\s*$') { $Matches[1].ToLower() } })
  if ($want.Count -ne 1) { throw 'BeeHerd-Setup.exe is not listed exactly once in SHA256SUMS; nothing installed' }
  $have = (Get-FileHash "$tmp\BeeHerd-Setup.exe" -Algorithm SHA256).Hash.ToLower()
  if ($have -ne $want[0]) { throw "CHECKSUM MISMATCH for BeeHerd-Setup.exe (expected $($want[0]), got $have); nothing installed" }
  $p = Start-Process "$tmp\BeeHerd-Setup.exe" -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART' -Wait -PassThru
  if ($p.ExitCode -ne 0) { throw "Setup failed (exit $($p.ExitCode))" }
} finally {
  Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
}
$exe = Join-Path $env:LOCALAPPDATA 'Programs\BeeHerd\BeeHerd.exe'
Write-Host "BeeHerd is installed: $exe (Start menu: BeeHerd; uninstall in Settings, Apps)"
if (-not $env:BEEHERD_NO_OPEN) { Start-Process $exe -ArgumentList 'app' -WindowStyle Minimized }
