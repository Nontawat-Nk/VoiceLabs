$ErrorActionPreference = 'Stop'
$file = Join-Path $PSScriptRoot '.voicelab.pid'
if (!(Test-Path -LiteralPath $file)) { Write-Host 'No VoiceLab session recorded.'; return }
$serverId = [int](Get-Content -LiteralPath $file)
$proc = Get-Process -Id $serverId -ErrorAction SilentlyContinue
if ($proc) {
    $state = Invoke-RestMethod -Uri 'http://127.0.0.1:18764/api/health' -TimeoutSec 5
    if ($state.pid -ne $serverId) { throw 'The active server does not match this session.' }
    New-Item -Path (Join-Path $PSScriptRoot ".voicelab-stop-$serverId") -ItemType File -Force | Out-Null
    if (!$proc.WaitForExit(30000)) { throw 'Server is still shutting down. See .voicelab.log.' }
}
Remove-Item -LiteralPath $file
Write-Host 'VoiceLab stopped.'
