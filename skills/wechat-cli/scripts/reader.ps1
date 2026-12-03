Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'

$codexRoot = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME '.codex' }
$installedScript = Join-Path $codexRoot 'share\wechat-intelligence-hub\projects\rion-wechat-reader\rion_wechat_reader.py'
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
$repoScript = Join-Path $repoRoot 'projects\rion-wechat-reader\rion_wechat_reader.py'
$bundledBin = Join-Path $codexRoot 'bin\rion-wechat-cli.exe'

if ($env:RION_WECHAT_CLI_BIN) {
    & $env:RION_WECHAT_CLI_BIN @args
    exit $LASTEXITCODE
}
if ($env:RION_WECHAT_READER_BIN) {
    & $env:RION_WECHAT_READER_BIN @args
    exit $LASTEXITCODE
}

$cmd = Get-Command 'rion-wechat-cli' -ErrorAction SilentlyContinue
if ($cmd) {
    & $cmd.Source @args
    exit $LASTEXITCODE
}

if (Test-Path -LiteralPath $bundledBin -PathType Leaf) {
    & $bundledBin @args
    exit $LASTEXITCODE
}

$scriptPath = $null
if (Test-Path -LiteralPath $installedScript -PathType Leaf) {
    $scriptPath = $installedScript
} elseif (Test-Path -LiteralPath $repoScript -PathType Leaf) {
    $scriptPath = $repoScript
} else {
    [Console]::Error.WriteLine('rion-wechat-cli engine not found. Reinstall the wechat-cli Skill.')
    exit 127
}

$pythonCandidates = @()
if ($env:RION_WECHAT_PYTHON) { $pythonCandidates += $env:RION_WECHAT_PYTHON }
$pythonCandidates += (Join-Path $codexRoot 'share\rion-wechat-cli\venv\Scripts\python.exe')
if ($env:LOCALAPPDATA) { $pythonCandidates += (Join-Path $env:LOCALAPPDATA 'rion-wechat-cli\venv\Scripts\python.exe') }
$pythonCandidates += (Join-Path $HOME '.local\share\rion-wechat-cli\venv\Scripts\python.exe')

foreach ($candidate in $pythonCandidates) {
    if ($candidate -and (Test-Path -LiteralPath $candidate -PathType Leaf)) {
        & $candidate $scriptPath @args
        exit $LASTEXITCODE
    }
}

$pyCmd = Get-Command 'python' -ErrorAction SilentlyContinue
if ($pyCmd) {
    & $pyCmd.Source $scriptPath @args
    exit $LASTEXITCODE
}
$pyLauncher = Get-Command 'py' -ErrorAction SilentlyContinue
if ($pyLauncher) {
    & $pyLauncher.Source -3 $scriptPath @args
    exit $LASTEXITCODE
}

[Console]::Error.WriteLine('Python 3 runtime not found. Install Python 3.10+ (x64) with sqlcipher3 and zstandard.')
exit 127
