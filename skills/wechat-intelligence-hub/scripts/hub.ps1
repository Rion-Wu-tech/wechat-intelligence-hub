Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$scriptDir = $PSScriptRoot
$codexRoot = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME '.codex' }
$projectDir = if ($env:WECHAT_HUB_HOME) { $env:WECHAT_HUB_HOME } else { '' }
$pythonBin = if ($env:PYTHON_BIN) { $env:PYTHON_BIN } else { '' }
$localHomeFile = Join-Path $codexRoot 'config\wechat-hub-home'

function Get-HubEntry([string]$DirPath) {
    if (-not $DirPath) { return $null }
    if (Test-Path -LiteralPath (Join-Path $DirPath 'wechat_intelligence_hub.py') -PathType Leaf) {
        return 'wechat_intelligence_hub.py'
    }
    if (Test-Path -LiteralPath (Join-Path $DirPath 'wechat_deal_radar.py') -PathType Leaf) {
        return 'wechat_deal_radar.py'
    }
    return $null
}

if (-not $projectDir -and (Test-Path -LiteralPath $localHomeFile -PathType Leaf)) {
    $configured = (Get-Content -LiteralPath $localHomeFile -TotalCount 1 -ErrorAction SilentlyContinue)
    if ($configured) {
        $configured = $configured.Trim()
        if (Get-HubEntry $configured) {
            $projectDir = $configured
        } else {
            [Console]::Error.WriteLine("提示：$localHomeFile 指向的 $configured 已失效，改为自动查找；找到后请更新该文件。")
        }
    }
}

if (-not $projectDir) {
    $candidates = @(
        (Get-Location).Path,
        (Join-Path $scriptDir '..\..\..\projects\wechat-intelligence-hub'),
        (Join-Path $scriptDir '..\..\..\..\projects\wechat-intelligence-hub'),
        (Join-Path $codexRoot 'share\wechat-intelligence-hub\projects\wechat-intelligence-hub'),
        (Join-Path $HOME 'wechat-intelligence-hub'),
        (Join-Path $HOME 'Documents\wechat-intelligence-hub')
    )
    if ($env:LOCALAPPDATA) {
        $candidates += (Join-Path $env:LOCALAPPDATA 'wechat-intelligence-hub\projects\wechat-intelligence-hub')
    }
    foreach ($candidate in $candidates) {
        if ($candidate -and (Test-Path -LiteralPath $candidate -PathType Container)) {
            $resolved = (Resolve-Path -LiteralPath $candidate).Path
            if (Get-HubEntry $resolved) {
                $projectDir = $resolved
                break
            }
        }
    }
}

$hubEntry = Get-HubEntry $projectDir
if (-not $projectDir -or -not $hubEntry) {
    [Console]::Error.WriteLine('找不到 WeChat Intelligence Hub 项目。请设置 WECHAT_HUB_HOME=C:\path\to\wechat-intelligence-hub 或先运行 scripts\install.ps1。')
    exit 2
}

$pythonCmd = $null
$pythonPrefixArgs = @()
if ($pythonBin) {
    $pythonCmd = $pythonBin
} else {
    $venvCandidates = @(
        (Join-Path $projectDir '.venv\Scripts\python.exe'),
        (Join-Path $codexRoot 'share\rion-wechat-cli\venv\Scripts\python.exe')
    )
    if ($env:LOCALAPPDATA) {
        $venvCandidates += (Join-Path $env:LOCALAPPDATA 'rion-wechat-cli\venv\Scripts\python.exe')
    }
    foreach ($candidate in $venvCandidates) {
        if ($candidate -and (Test-Path -LiteralPath $candidate -PathType Leaf)) {
            $pythonCmd = $candidate
            break
        }
    }
}

if (-not $pythonCmd) {
    $py = Get-Command 'python' -ErrorAction SilentlyContinue
    if ($py) {
        $pythonCmd = $py.Source
    } else {
        $pyLauncher = Get-Command 'py' -ErrorAction SilentlyContinue
        if ($pyLauncher) {
            $pythonCmd = $pyLauncher.Source
            $pythonPrefixArgs = @('-3')
        }
    }
}

if (-not $pythonCmd) {
    [Console]::Error.WriteLine('Python 3 runtime not found. Install Python 3.10+ (x64) first.')
    exit 127
}

Push-Location -LiteralPath $projectDir
try {
    $env:PYTHONUTF8 = '1'
    if ($args.Count -ge 1 -and $args[0] -eq '--runtime-info') {
        $moduleName = [System.IO.Path]::GetFileNameWithoutExtension($hubEntry)
        $snippet = 'import json, pathlib, sys, importlib; hub = importlib.import_module(sys.argv[1]); print(json.dumps({"project_dir": str(pathlib.Path(hub.__file__).resolve().parent), "entry": sys.argv[1] + ".py", "reader_path": getattr(hub, "DEFAULT_WECHAT_READER", None)}, ensure_ascii=False, indent=2))'
        & $pythonCmd @pythonPrefixArgs -c $snippet $moduleName
        exit $LASTEXITCODE
    }
    if ($args.Count -ge 1 -and $args[0] -eq 'reply-draft') {
        $rest = if ($args.Count -gt 1) { $args[1..($args.Count - 1)] } else { @() }
        & $pythonCmd @pythonPrefixArgs (Join-Path $projectDir 'reply_drafts.py') @rest
        exit $LASTEXITCODE
    }
    & $pythonCmd @pythonPrefixArgs (Join-Path $projectDir $hubEntry) @args
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
