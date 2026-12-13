param([ValidateSet('tiny','base','small','medium','large-v3','turbo','none')][string]$Model='small')
$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    function Assert-VoiceLabStep([string]$Step) {
        if ($LASTEXITCODE -ne 0) { throw "$Step failed. See TROUBLESHOOTING.md." }
    }
    Get-Command node.exe, npm.cmd | Out-Null
    & node.exe -e "const [a,b]=process.versions.node.split('.').map(Number);process.exit((a===20&&b>=19)||(a===22&&b>=12)||a>22?0:1)"
    Assert-VoiceLabStep 'Node version check (requires 20.19+ or 22.12+)'
    $python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    if (!(Test-Path -LiteralPath $python)) {
        if (Get-Command py.exe -ErrorAction SilentlyContinue) {
            & py.exe -3.11 -m venv .venv
        } else {
            & python.exe -m venv .venv
        }
        Assert-VoiceLabStep 'Create Python 3.11 environment'
    }
    & $python -c "import sys; assert sys.version_info[:2]==(3,11) and sys.maxsize>2**32"
    Assert-VoiceLabStep 'Python 3.11 x64 check'
    & $python -m pip install --disable-pip-version-check --only-binary=:all: -r requirements.lock
    Assert-VoiceLabStep 'Install Python packages'
    & $python -m pip check
    Assert-VoiceLabStep 'Check Python compatibility'
    & npm.cmd --prefix frontend ci --no-audit --no-fund
    Assert-VoiceLabStep 'Install frontend packages'
    & npm.cmd --prefix frontend run build
    Assert-VoiceLabStep 'Build frontend'
    & $python -X utf8 -m backend.check
    Assert-VoiceLabStep 'Database, audio and hardware checks'
    if ($Model -ne 'none') {
        & $python -X utf8 -m backend.models $Model
        Assert-VoiceLabStep 'Model download'
    }
    Write-Host 'Setup complete. Run .\start.ps1'
} finally { Pop-Location }
