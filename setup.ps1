<#
.SYNOPSIS
    One-time setup: fetch and verify the pinned upstream LegacyEditor checkout.

.DESCRIPTION
    Clones https://github.com/zugebot/LegacyEditor into vendor/LegacyEditor,
    checks out tag v1.4.5, verifies the exact commit and submodule commit, and
    confirms the x64 xcompress.dll needed for Xbox 360 LZX decompression exists.

    Only the official GitHub repository is ever contacted. No mirror, no release
    asset, no other download source. Any mismatch is a hard failure - the script
    never "repairs" a checkout it cannot verify.

    vendor/ is git-ignored; nothing fetched here is committed to this repository.

.PARAMETER Force
    Delete an existing vendor/LegacyEditor checkout and clone it again.

.EXAMPLE
    .\setup.ps1
    .\setup.ps1 -Force
#>
[CmdletBinding()]
param(
    [switch]$Force
)

$ErrorActionPreference = 'Stop'

# --- pinned upstream ---------------------------------------------------------
$UpstreamUrl        = 'https://github.com/zugebot/LegacyEditor'
$UpstreamTag        = 'v1.4.5'
$UpstreamCommit     = '9836221ccd3c8698cc16a5d1fc4e0bfd4b8b3364'
$SubmodulePath      = 'include/lce'
$SubmoduleCommit    = 'a6b147ad0504284e3cb82a909fb8f58d9e45a9a0'
$RequiredLibRelPath = 'include\xcompress\bin\MSVC\xcompress.dll'

$root       = Split-Path -Parent $MyInvocation.MyCommand.Definition
$vendorDir  = Join-Path $root 'vendor'
$checkout   = Join-Path $vendorDir 'LegacyEditor'

function Write-Step($text) { Write-Host "==> $text" -ForegroundColor Cyan }
function Write-Ok($text)   { Write-Host "    OK  $text" -ForegroundColor Green }

function Fail($message) {
    Write-Host ""
    Write-Host "SETUP FAILED: $message" -ForegroundColor Red
    exit 1
}

# Runs git and fails hard on a non-zero exit code.
function Invoke-Git {
    param(
        [string[]]$Arguments,
        [string]$What
    )
    $output = & git @Arguments 2>&1
    if ($LASTEXITCODE -ne 0) {
        Write-Host ($output | Out-String)
        Fail "$What (git exited $LASTEXITCODE)"
    }
    return ($output | Out-String).Trim()
}

Write-Host ""
Write-Host "xbox360-minecraft-save-forensics - upstream setup" -ForegroundColor White
Write-Host "repository root: $root"
Write-Host ""

# --- 1. git available --------------------------------------------------------
Write-Step "Checking for Git"
$git = Get-Command git -ErrorAction SilentlyContinue
if (-not $git) {
    Fail "Git was not found on PATH. Install Git for Windows (https://git-scm.com/download/win) and retry."
}
$gitVersion = (& git --version) -join ' '
Write-Ok "$gitVersion  ($($git.Source))"

# --- 2. clone if absent ------------------------------------------------------
if ($Force -and (Test-Path $checkout)) {
    Write-Step "Removing existing checkout (-Force)"
    Remove-Item -Recurse -Force $checkout -Confirm:$false
    Write-Ok "removed $checkout"
}

if (-not (Test-Path $checkout)) {
    Write-Step "Cloning $UpstreamUrl (tag $UpstreamTag) into vendor\LegacyEditor"
    if (-not (Test-Path $vendorDir)) {
        New-Item -ItemType Directory -Path $vendorDir | Out-Null
    }
    Invoke-Git -Arguments @(
        'clone', '--recursive', '--branch', $UpstreamTag, $UpstreamUrl, $checkout
    ) -What "failed to clone $UpstreamUrl" | Out-Null
    Write-Ok "cloned into $checkout"
} else {
    Write-Step "Existing checkout found at vendor\LegacyEditor - verifying it"
    if (-not (Test-Path (Join-Path $checkout '.git'))) {
        Fail "vendor\LegacyEditor exists but is not a Git checkout. Remove it, or re-run with -Force."
    }
    Write-Ok "checkout present"
}

# --- 3. check out the exact tag ---------------------------------------------
Write-Step "Checking out tag $UpstreamTag"
$currentCommit = Invoke-Git -Arguments @('-C', $checkout, 'rev-parse', 'HEAD') -What "could not read HEAD"

if ($currentCommit -ne $UpstreamCommit) {
    # Only fetch tags from the already-configured official origin.
    $origin = Invoke-Git -Arguments @('-C', $checkout, 'remote', 'get-url', 'origin') -What "could not read the origin remote"
    if ($origin.TrimEnd('/') -ne $UpstreamUrl -and $origin.TrimEnd('/') -ne "$UpstreamUrl.git") {
        Fail "vendor\LegacyEditor points at an unexpected remote: '$origin'. Expected '$UpstreamUrl'. Re-run with -Force to re-clone from the official repository."
    }
    Invoke-Git -Arguments @('-C', $checkout, 'fetch', '--tags', 'origin') -What "could not fetch tags from origin" | Out-Null
    Invoke-Git -Arguments @('-C', $checkout, 'checkout', '--force', "tags/$UpstreamTag") -What "could not check out tag $UpstreamTag" | Out-Null
}
Write-Ok "tag $UpstreamTag checked out"

# --- 4. verify the exact commit ---------------------------------------------
Write-Step "Verifying upstream commit"
$headCommit = Invoke-Git -Arguments @('-C', $checkout, 'rev-parse', 'HEAD') -What "could not read HEAD"
if ($headCommit -ne $UpstreamCommit) {
    Fail @"
upstream commit mismatch.
  expected : $UpstreamCommit
  actual   : $headCommit
The pinned tag $UpstreamTag must resolve to the expected commit. Re-run with
-Force to re-clone, and do not point this checkout at a mirror or fork.
"@
}
Write-Ok "HEAD = $headCommit"

# --- 5. submodules -----------------------------------------------------------
Write-Step "Initializing submodules recursively"
Invoke-Git -Arguments @('-C', $checkout, 'submodule', 'update', '--init', '--recursive') -What "could not initialize submodules" | Out-Null

$submoduleStatus = Invoke-Git -Arguments @('-C', $checkout, 'submodule', 'status', '--recursive') -What "could not read submodule status"
$lceLine = $submoduleStatus -split "`r?`n" | Where-Object { $_ -match [regex]::Escape($SubmodulePath) } | Select-Object -First 1
if (-not $lceLine) {
    Fail "submodule '$SubmodulePath' is missing from the checkout."
}
if ($lceLine.Trim().StartsWith('-')) {
    Fail "submodule '$SubmodulePath' is not initialized: $($lceLine.Trim())"
}
$lceCommit = ($lceLine.Trim() -replace '^[+\-U]', '').Split(' ')[0]
if ($lceCommit -ne $SubmoduleCommit) {
    Fail @"
submodule commit mismatch for '$SubmodulePath'.
  expected : $SubmoduleCommit
  actual   : $lceCommit
"@
}
Write-Ok "$SubmodulePath = $lceCommit"

# --- 6. verify the required x64 xcompress.dll -------------------------------
Write-Step "Verifying the x64 xcompress library"
$libPath = Join-Path $checkout $RequiredLibRelPath
if (-not (Test-Path $libPath)) {
    Fail @"
required library not found: $libPath
Xbox 360 saves are LZX-compressed and this project does not reimplement that
step; it loads upstream's prebuilt xcompress build. Re-run with -Force to
re-clone the pinned upstream checkout.
"@
}

# Confirm it is a 64-bit PE, since the scanner loads it into a 64-bit Python.
$machine = $null
try {
    $stream = [System.IO.File]::OpenRead($libPath)
    try {
        $reader = New-Object System.IO.BinaryReader($stream)
        $stream.Position = 0x3C
        $peOffset = $reader.ReadInt32()
        $stream.Position = $peOffset
        $signature = $reader.ReadUInt32()          # 'PE\0\0' == 0x00004550
        if ($signature -eq 0x00004550) {
            $machine = $reader.ReadUInt16()        # 0x8664 == x64
        }
    } finally {
        $stream.Dispose()
    }
} catch {
    Fail "could not read $libPath : $_"
}

if ($machine -ne 0x8664) {
    $seen = if ($null -eq $machine) { 'not a PE image' } else { ('0x{0:X4}' -f $machine) }
    Fail @"
$libPath is not an x64 (AMD64) library.
  expected machine : 0x8664
  actual           : $seen
A 64-bit Python cannot load a 32-bit DLL. Re-run with -Force to re-clone.
"@
}
Write-Ok "$RequiredLibRelPath is a valid x64 image ($([math]::Round((Get-Item $libPath).Length / 1KB, 1)) KB)"

# Verify the exact binary obtained from the pinned upstream commit.
$expectedDllSha256 = '82056761ccfd790c68dd534c04c7a07d16f96c23688f281246c6541f7f76d8a1'
$actualDllSha256 = (Get-FileHash -LiteralPath $libPath -Algorithm SHA256).Hash.ToLowerInvariant()
if ($actualDllSha256 -ne $expectedDllSha256) {
    Fail "xcompress DLL SHA-256 mismatch. Re-run setup.ps1 -Force."
}
Write-Ok "xcompress DLL SHA-256 verified"

# --- done --------------------------------------------------------------------
Write-Host ""
Write-Host "Setup verified." -ForegroundColor Green
Write-Host "  upstream : $UpstreamUrl"
Write-Host "  tag      : $UpstreamTag"
Write-Host "  commit   : $UpstreamCommit"
Write-Host "  $SubmodulePath : $SubmoduleCommit"
Write-Host "  library  : $libPath"
Write-Host ""
Write-Host "Next:  .\run.ps1 -Test        (offline test suite)"
Write-Host "       .\run.ps1              (scan .\input-worlds -> .\output)"
Write-Host ""
exit 0
