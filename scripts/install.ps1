<#
.SYNOPSIS
Native Windows installer for WeChat Intelligence Hub and Rion WeChat CLI.

.DESCRIPTION
Installs wechat-cli and wechat-intelligence-hub Skills plus their privacy-scanned
local engines without overwriting existing user directories, configs, or Profiles.
Never acquires keys, never restarts or modifies WeChat.

.EXAMPLE
.\scripts\install.ps1 -WithSqlcipher -WithHtml

.EXAMPLE
.\scripts\install.ps1 -WithSqlcipher -WithHtml -Agent codex,claude,cursor
#>
[CmdletBinding()]
param(
    [switch]$WithSqlcipher,
    [switch]$WithHtml,
    [string[]]$Agent = @('codex'),
    [string[]]$Skills = @(),
    [string]$Prefix = '',
    [string]$SkillRoot = '',
    [string]$Python = '',
    [string]$SqlcipherWheel = '',
    [string]$ZstandardWheel = ''
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'

$repoRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$effectivePrefix = if ($Prefix) {
    $Prefix
} elseif ($env:CODEX_HOME) {
    $env:CODEX_HOME
} else {
    Join-Path $HOME '.codex'
}

$readerSource = Join-Path $repoRoot 'projects\rion-wechat-reader'
$hubSource = Join-Path $repoRoot 'projects\wechat-intelligence-hub'
$readerTarget = Join-Path $effectivePrefix 'share\wechat-intelligence-hub\projects\rion-wechat-reader'
$hubTarget = Join-Path $effectivePrefix 'share\wechat-intelligence-hub\projects\wechat-intelligence-hub'
$readerVenv = Join-Path $effectivePrefix 'share\rion-wechat-cli\venv'
$binDir = Join-Path $effectivePrefix 'bin'

function Resolve-PythonCommand([string]$ExplicitPython) {
    if ($ExplicitPython) {
        if (-not (Test-Path -LiteralPath $ExplicitPython -PathType Leaf)) {
            throw "Specified Python executable not found: $ExplicitPython"
        }
        return @{ Exe = $ExplicitPython; PrefixArgs = @() }
    }
    $py = Get-Command 'python' -ErrorAction SilentlyContinue
    if ($py) {
        return @{ Exe = $py.Source; PrefixArgs = @() }
    }
    $pyLauncher = Get-Command 'py' -ErrorAction SilentlyContinue
    if ($pyLauncher) {
        return @{ Exe = $pyLauncher.Source; PrefixArgs = @('-3') }
    }
    throw 'Python 3.10+ (64-bit) not found. Install Python x64 from python.org or winget first.'
}

function Assert-PythonCompatible($PyInfo) {
    $checkCode = 'import platform, sys; ok = (sys.version_info >= (3, 10) and platform.architecture()[0] == "64bit"); print(f"{sys.version_info.major}.{sys.version_info.minor}|{platform.architecture()[0]}"); sys.exit(0 if ok else 2)'
    $prefix = $PyInfo.PrefixArgs
    $out = & $PyInfo.Exe @prefix -c $checkCode 2>&1
    if ($LASTEXITCODE -ne 0) {
        throw "Incompatible Python runtime ($out). Requires 64-bit Python 3.10+."
    }
}

function Resolve-SkillRoots([string]$ExplicitSkillRoot, [string[]]$AgentList, [string]$BasePrefix) {
    if ($ExplicitSkillRoot) {
        return @($ExplicitSkillRoot)
    }
    $agentMap = @{
        'codex'     = (Join-Path $BasePrefix 'skills')
        'claude'    = (Join-Path $HOME '.claude\skills')
        'cursor'    = (Join-Path $HOME '.cursor\skills')
        'workbuddy' = (Join-Path $HOME '.workbuddy\skills')
        'qoder'     = (Join-Path $HOME '.qoder\skills')
    }
    $requested = @()
    foreach ($entry in $AgentList) {
        foreach ($part in ($entry -split ',')) {
            $name = $part.Trim().ToLowerInvariant()
            if (-not $name) { continue }
            if ($name -eq 'all') {
                $requested += @('codex', 'claude', 'cursor', 'workbuddy', 'qoder')
            } elseif ($agentMap.ContainsKey($name)) {
                $requested += $name
            } else {
                throw "Unknown -Agent value: $name (supported: codex, claude, cursor, workbuddy, qoder, all)"
            }
        }
    }
    if ($requested.Count -eq 0) {
        $requested = @('codex')
    }
    $roots = [System.Collections.Generic.List[string]]::new()
    foreach ($name in $requested) {
        $path = $agentMap[$name]
        if (-not $roots.Contains($path)) {
            $roots.Add($path)
        }
    }
    return $roots.ToArray()
}

# Resolve requested skills (wechat-intelligence-hub automatically includes wechat-cli).
$skillList = [System.Collections.Generic.List[string]]::new()
if ($Skills.Count -eq 0) {
    $skillList.Add('wechat-cli')
    $skillList.Add('wechat-intelligence-hub')
} else {
    foreach ($item in $Skills) {
        foreach ($part in ($item -split ',')) {
            $trimmed = $part.Trim()
            if ($trimmed -and -not $skillList.Contains($trimmed)) {
                $skillList.Add($trimmed)
            }
        }
    }
    if ($skillList.Contains('wechat-intelligence-hub') -and -not $skillList.Contains('wechat-cli')) {
        $skillList.Insert(0, 'wechat-cli')
    }
}

$pyInfo = Resolve-PythonCommand $Python
Assert-PythonCompatible $pyInfo
$pyPrefix = $pyInfo.PrefixArgs
$skillRoots = @(Resolve-SkillRoots $SkillRoot $Agent $effectivePrefix)

# Preflight all destination paths before copying anything so conflicts never leave partial installs.
foreach ($skillName in $skillList) {
    $sourceDir = Join-Path $repoRoot ("skills\$skillName")
    if (-not (Test-Path -LiteralPath (Join-Path $sourceDir 'SKILL.md') -PathType Leaf)) {
        [Console]::Error.WriteLine("Unknown skill: $skillName")
        exit 2
    }
    foreach ($rootDir in $skillRoots) {
        $targetDir = Join-Path $rootDir $skillName
        if (Test-Path -LiteralPath $targetDir) {
            [Console]::Error.WriteLine("Already exists, not overwritten: $targetDir")
            exit 3
        }
    }
    if ($skillName -eq 'wechat-cli' -and (Test-Path -LiteralPath $readerTarget)) {
        [Console]::Error.WriteLine("Already exists, not overwritten: $readerTarget")
        exit 3
    }
    if ($skillName -eq 'wechat-intelligence-hub' -and (Test-Path -LiteralPath $hubTarget)) {
        [Console]::Error.WriteLine("Already exists, not overwritten: $hubTarget")
        exit 3
    }
    if ($skillName -eq 'wechat-cli' -and $WithSqlcipher) {
        foreach ($cmdName in @('rion-wechat-cli.cmd', 'rion-wechat-reader.cmd', 'rion-wechat-access.cmd')) {
            $cmdPath = Join-Path $binDir $cmdName
            if (Test-Path -LiteralPath $cmdPath) {
                [Console]::Error.WriteLine("Already exists, not overwritten: $cmdPath")
                exit 3
            }
        }
    }
}

$installedReader = $false
$installedHub = $false

foreach ($rootDir in $skillRoots) {
    New-Item -ItemType Directory -Path $rootDir -Force | Out-Null
    foreach ($skillName in $skillList) {
        $sourceDir = Join-Path $repoRoot ("skills\$skillName")
        $targetDir = Join-Path $rootDir $skillName
        Copy-Item -LiteralPath $sourceDir -Destination $targetDir -Recurse
        Write-Host "Installed skill: $skillName -> $targetDir"
        if ($skillName -eq 'wechat-cli') { $installedReader = $true }
        if ($skillName -eq 'wechat-intelligence-hub') { $installedHub = $true }
    }
}

if ($installedReader) {
    New-Item -ItemType Directory -Path (Split-Path -Parent $readerTarget) -Force | Out-Null
    Copy-Item -LiteralPath $readerSource -Destination $readerTarget -Recurse
    Write-Host "Installed reader core -> $readerTarget"

    if ($WithSqlcipher) {
        New-Item -ItemType Directory -Path (Split-Path -Parent $readerVenv) -Force | Out-Null
        & $pyInfo.Exe @pyPrefix -m venv $readerVenv
        if ($LASTEXITCODE -ne 0) { throw "Failed to create reader venv at $readerVenv" }
        $venvPython = Join-Path $readerVenv 'Scripts\python.exe'
        $sqlcipherSpec = if ($SqlcipherWheel) { $SqlcipherWheel } elseif ($env:RION_WECHAT_SQLCIPHER_WHEEL) { $env:RION_WECHAT_SQLCIPHER_WHEEL } else { 'sqlcipher3==0.6.2' }
        $zstdSpec = if ($ZstandardWheel) { $ZstandardWheel } elseif ($env:RION_WECHAT_ZSTANDARD_WHEEL) { $env:RION_WECHAT_ZSTANDARD_WHEEL } else { 'zstandard==0.25.0' }
        & $venvPython -m pip install --only-binary=:all: $sqlcipherSpec $zstdSpec
        if ($LASTEXITCODE -ne 0) { throw 'Failed to install sqlcipher3/zstandard binary wheels into reader venv.' }

        New-Item -ItemType Directory -Path $binDir -Force | Out-Null
        $readerScript = Join-Path $readerTarget 'rion_wechat_reader.py'
        $accessScript = Join-Path $readerTarget 'rion_wechat_access.py'
        Set-Content -LiteralPath (Join-Path $binDir 'rion-wechat-cli.cmd') -Encoding ASCII -Value "@echo off`r`nset PYTHONUTF8=1`r`n`"$venvPython`" `"$readerScript`" %*"
        Set-Content -LiteralPath (Join-Path $binDir 'rion-wechat-reader.cmd') -Encoding ASCII -Value "@echo off`r`nset PYTHONUTF8=1`r`n`"$venvPython`" `"$readerScript`" %*"
        Set-Content -LiteralPath (Join-Path $binDir 'rion-wechat-access.cmd') -Encoding ASCII -Value "@echo off`r`nset PYTHONUTF8=1`r`n`"$venvPython`" `"$accessScript`" %*"
        Write-Host "Installed isolated reader runtime -> $readerVenv"
    }
}

if ($installedHub) {
    New-Item -ItemType Directory -Path (Split-Path -Parent $hubTarget) -Force | Out-Null
    $builder = Join-Path $hubSource 'scripts\build_release.py'
    & $pyInfo.Exe @pyPrefix $builder --root $hubSource --out $hubTarget
    if ($LASTEXITCODE -ne 0) { throw 'build_release.py failed while installing Hub engine.' }
    Write-Host "Installed Hub engine -> $hubTarget"

    if ($WithHtml) {
        $hubVenv = Join-Path $hubTarget '.venv'
        & $pyInfo.Exe @pyPrefix -m venv $hubVenv
        if ($LASTEXITCODE -ne 0) { throw "Failed to create Hub HTML venv at $hubVenv" }
        $hubPython = Join-Path $hubVenv 'Scripts\python.exe'
        $reqFile = Join-Path $hubTarget 'requirements-html.txt'
        & $hubPython -m pip install --only-binary=:all: -r $reqFile
        if ($LASTEXITCODE -ne 0) { throw 'Failed to install HTML sanitizer (nh3) into Hub venv.' }
        Write-Host "Installed isolated HTML sanitizer runtime -> $hubVenv"
    } else {
        Write-Host 'Note: For interactive HTML reports, re-run with -WithHtml (or install nh3 into Hub .venv) and ensure Pandoc is installed.'
    }
}

Write-Host ''
Write-Host 'WeChat Intelligence Hub installation completed (read-only mode; no keys acquired).'
Write-Host "Next steps:"
Write-Host "  1. Run self-test:  $(Join-Path $skillRoots[0] 'wechat-cli\scripts\reader.ps1') self-test --require-sqlcipher"
Write-Host "  2. Check access:   $(Join-Path $skillRoots[0] 'wechat-cli\scripts\access.ps1') onboard"
Write-Host "  3. Restart your local AI Agent (Claude Code / Codex / Cursor / WorkBuddy / Antigravity) to refresh skills."
exit 0
