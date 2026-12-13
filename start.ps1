param([switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
$url = 'http://127.0.0.1:18764'
if (!(Test-Path -LiteralPath $python) -or !(Test-Path -LiteralPath (Join-Path $PSScriptRoot 'frontend\dist\index.html'))) {
    & (Join-Path $PSScriptRoot 'setup.ps1')
}
function Get-VoiceLabState {
    try { return Invoke-RestMethod -Uri "$url/api/health" -TimeoutSec 2 -ErrorAction Stop } catch { return $null }
}
$state = Get-VoiceLabState
if (!$state) {
    $proc = Start-Process -FilePath $python -ArgumentList '-X utf8 -m backend.serve' -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -RedirectStandardError (Join-Path $PSScriptRoot '.voicelab.log') -RedirectStandardOutput (Join-Path $PSScriptRoot '.voicelab.out') -PassThru
    for ($i=0; $i -lt 60; $i++) {
        if ($proc.HasExited) { throw 'Startup failed. See .voicelab.log and TROUBLESHOOTING.md.' }
        Start-Sleep -Milliseconds 500
        $state = Get-VoiceLabState
        if ($state.version) { break }
    }
}
if ($state.app -ne 'VoiceLab' -or !$state.pid) { throw 'VoiceLab did not start. Check port 18764 and .voicelab.log.' }
Set-Content -LiteralPath (Join-Path $PSScriptRoot '.voicelab.pid') -Value $state.pid -Encoding ASCII
Write-Host "VoiceLab v$($state.version) running at $url"
if (!$NoBrowser) { Start-Process -FilePath $url }
