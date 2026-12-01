<#
.SYNOPSIS
    Read-only forensic scanner for Minecraft: Xbox 360 Edition .bin world saves.

.DESCRIPTION
    Ranks worlds by the number of distinct persisted player records (players/*.dat).
    Source saves are opened read-only; nothing under -InputDir is ever written,
    moved, renamed, resigned or deleted.

    Built on the upstream LegacyEditor project (https://github.com/zugebot/LegacyEditor),
    tag v1.4.5, cloned into vendor/LegacyEditor. The Xbox 360 LZX/XMemDecompress
    step reuses the prebuilt xcompress library shipped in that checkout.

.PARAMETER Test
    Run the automated test suite instead of scanning.

.PARAMETER Smoke
    Run the single-save smoke test instead of scanning. Uses the first save found
    under -InputDir unless -SavePath names one.

.PARAMETER SavePath
    With -Smoke: the single .bin save to inspect (opened read-only).

.PARAMETER InputDir
    Directory scanned recursively for .bin saves. Default: .\input-worlds

.PARAMETER OutputDir
    Directory for results.csv, results.json, internal-files.txt. Default: .\output

.PARAMETER Quiet
    Suppress the per-file progress lines while scanning.

.EXAMPLE
    .\setup.ps1                          # once, to fetch the pinned upstream checkout
    .\run.ps1 -Test                      # offline test suite, no saves needed
    .\run.ps1 -Smoke                     # inspect one save, writes nothing
    .\run.ps1 -Smoke -SavePath D:\saves\world.bin
    .\run.ps1                            # scan .\input-worlds -> .\output
    .\run.ps1 -InputDir D:\saves -OutputDir D:\report
#>
[CmdletBinding()]
param(
    [switch]$Test,
    [switch]$Smoke,
    [string]$SavePath,
    [string]$InputDir,
    [string]$OutputDir,
    [switch]$Quiet
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Definition

if (-not $InputDir)  { $InputDir  = Join-Path $root 'input-worlds' }
if (-not $OutputDir) { $OutputDir = Join-Path $root 'output' }

if ($Test -and $Smoke) {
    Write-Error "Use either -Test or -Smoke, not both."
    exit 2
}
if ($SavePath -and -not $Smoke) {
    Write-Error "-SavePath only applies with -Smoke. To scan a directory, use -InputDir."
    exit 2
}

# --- locate a Python 3 interpreter -------------------------------------------
$python = $null
foreach ($candidate in @('python', 'py')) {
    $cmd = Get-Command $candidate -ErrorAction SilentlyContinue
    if ($cmd) { $python = $cmd.Source; break }
}
if (-not $python) {
    Write-Error "Python 3 was not found on PATH. Install Python 3.9+ and retry."
    exit 2
}

# --- the test suite is offline: it needs no upstream checkout and no saves ----
if ($Test) {
    Write-Host "Running test suite..." -ForegroundColor Cyan
    & $python (Join-Path $root 'src\tests\test_scanner.py')
    exit $LASTEXITCODE
}

# --- verify the vendored upstream checkout is present ------------------------
$vendorLib = Join-Path $root 'vendor\LegacyEditor\include\xcompress\bin\MSVC\xcompress.dll'
if (-not (Test-Path $vendorLib)) {
    Write-Error @"
The vendored LegacyEditor checkout is missing: $vendorLib
Run the setup script from the repository root:
  .\setup.ps1
It clones https://github.com/zugebot/LegacyEditor at tag v1.4.5 into
vendor\LegacyEditor and verifies the pinned commit.
"@
    exit 2
}

if ($Smoke) {
    Write-Host "Running single-save smoke test (read-only, writes nothing)..." -ForegroundColor Cyan
    $smokeArgs = @((Join-Path $root 'src\smoke_test.py'))
    if ($SavePath) {
        if (-not (Test-Path -LiteralPath $SavePath -PathType Leaf)) {
            Write-Error "Save file not found: $SavePath"
            exit 2
        }
        $smokeArgs += (Resolve-Path -LiteralPath $SavePath).Path
    }
    & $python @smokeArgs
    exit $LASTEXITCODE
}

if (-not (Test-Path $InputDir)) {
    Write-Error "Input directory not found: $InputDir"
    exit 2
}

$scanArgs = @(
    (Join-Path $root 'src\scan_worlds.py'),
    '--input',  $InputDir,
    '--output', $OutputDir
)
if ($Quiet) { $scanArgs += '--quiet' }

& $python @scanArgs
exit $LASTEXITCODE
