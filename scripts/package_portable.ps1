<#
.SYNOPSIS
    Packages Stalzone Master v2.x portable Win64 ZIP and SHA256SUMS.txt.

.DESCRIPTION
    Stages StalzoneMaster.exe (plus the StalzoneSnowmanSolver.exe v1.1.0 compatibility shim)
    together with runtime data (data/exbo_db.zst,
    data/opening_book.json), assets/app_icon.ico, LICENSE, and README.md into
    dist/StalzoneMaster/, creates dist/StalzoneMaster-v<ver>-win64.zip, and
    writes dist/SHA256SUMS.txt.

    - MSVC CI builds statically link WebView2LoaderStatic.lib -> clean single-exe bundle.
    - Local MinGW/GNU builds dynamically link WebView2Loader.dll -> automatically included
      when packaging a windows-gnu binary (unless -RequireStaticMsvc is specified).

.EXAMPLE
    pwsh -NoProfile -ExecutionPolicy Bypass -File scripts/package_portable.ps1
    pwsh -NoProfile -ExecutionPolicy Bypass -File scripts/package_portable.ps1 -Version 2.0.0 -RequireStaticMsvc
    pwsh -NoProfile -ExecutionPolicy Bypass -File scripts/package_portable.ps1 -CheckOnly
#>

[CmdletBinding()]
param(
    [string]$Version = "",
    [string]$ExePath = "",
    [string]$OutputDir = "",
    [switch]$RequireStaticMsvc,
    [switch]$IncludeWebView2Dll,
    [switch]$CheckOnly
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
if ([string]::IsNullOrWhiteSpace($OutputDir)) {
    $OutputDir = Join-Path $ProjectRoot "dist"
}

function Resolve-AppVersion {
    param([string]$Root, [string]$ExplicitVersion)

    if (-not [string]::IsNullOrWhiteSpace($ExplicitVersion)) {
        return $ExplicitVersion.Trim().TrimStart("v", "V")
    }

    $tauriConf = Join-Path $Root "src-tauri\tauri.conf.json"
    if (Test-Path -LiteralPath $tauriConf) {
        try {
            $json = Get-Content -LiteralPath $tauriConf -Raw -Encoding UTF8 | ConvertFrom-Json
            if ($json.version) {
                return ([string]$json.version).Trim().TrimStart("v", "V")
            }
        } catch {
            Write-Warning "Failed to parse src-tauri/tauri.conf.json for version: $_"
        }
    }

    $tauriCargo = Join-Path $Root "src-tauri\Cargo.toml"
    if (Test-Path -LiteralPath $tauriCargo) {
        $content = Get-Content -LiteralPath $tauriCargo -Raw -Encoding UTF8
        $match = [regex]::Match($content, '(?m)^\s*version\s*=\s*"([^"]+)"')
        if ($match.Success) {
            return $match.Groups[1].Value.Trim().TrimStart("v", "V")
        }
    }

    return "2.0.0"
}

function Resolve-ExecutablePath {
    param([string]$Root, [string]$ExplicitExe)

    if (-not [string]::IsNullOrWhiteSpace($ExplicitExe)) {
        if (-not (Test-Path -LiteralPath $ExplicitExe)) {
            throw "Specified executable not found: $ExplicitExe"
        }
        return (Resolve-Path -LiteralPath $ExplicitExe).Path
    }

    $candidates = @(
        (Join-Path $Root "target\release\StalzoneMaster.exe"),
        (Join-Path $Root "src-tauri\target\release\StalzoneMaster.exe"),
        (Join-Path $Root "target\x86_64-pc-windows-msvc\release\StalzoneMaster.exe"),
        (Join-Path $Root "src-tauri\target\x86_64-pc-windows-msvc\release\StalzoneMaster.exe"),
        (Join-Path $Root "target\x86_64-pc-windows-gnu\release\StalzoneMaster.exe"),
        (Join-Path $Root "src-tauri\target\x86_64-pc-windows-gnu\release\StalzoneMaster.exe")
    )

    foreach ($candidate in $candidates) {
        if (Test-Path -LiteralPath $candidate) {
            return (Resolve-Path -LiteralPath $candidate).Path
        }
    }

    throw ("Could not find StalzoneMaster.exe in any standard Cargo release target directory:`n - " + ($candidates -join "`n - "))
}

function Find-WebView2LoaderDll {
    param([string]$ExeDir, [string]$Root)

    $direct = Join-Path $ExeDir "WebView2Loader.dll"
    if (Test-Path -LiteralPath $direct) {
        return (Resolve-Path -LiteralPath $direct).Path
    }

    $searchRoots = @(
        (Join-Path $ExeDir "build"),
        (Join-Path $Root "target\x86_64-pc-windows-gnu\release\build"),
        (Join-Path $Root "src-tauri\target\x86_64-pc-windows-gnu\release\build")
    )

    foreach ($sr in $searchRoots) {
        if (-not (Test-Path -LiteralPath $sr)) {
            continue
        }
        $found = Get-ChildItem -LiteralPath $sr -Filter "WebView2Loader.dll" -Recurse -File -ErrorAction SilentlyContinue |
            Where-Object { $_.FullName -match 'x64' } |
            Select-Object -First 1
        if ($found) {
            return $found.FullName
        }
    }

    return $null
}

function New-DeterministicZip {
    param(
        [string]$SourceDir,
        [string]$ZipPath,
        [string]$RootFolderName
    )

    Add-Type -AssemblyName System.IO.Compression
    Add-Type -AssemblyName System.IO.Compression.FileSystem

    if (Test-Path -LiteralPath $ZipPath) {
        Remove-Item -LiteralPath $ZipPath -Force
    }

    $parentDir = Split-Path -Path $ZipPath -Parent
    if (-not (Test-Path -LiteralPath $parentDir)) {
        New-Item -ItemType Directory -Path $parentDir -Force | Out-Null
    }

    $resolvedSource = (Resolve-Path -LiteralPath $SourceDir).Path.TrimEnd('\', '/')
    $files = @(Get-ChildItem -LiteralPath $resolvedSource -Recurse -File | Sort-Object FullName)

    $archive = [System.IO.Compression.ZipFile]::Open($ZipPath, [System.IO.Compression.ZipArchiveMode]::Create)
    try {
        foreach ($file in $files) {
            $relPath = $file.FullName.Substring($resolvedSource.Length).TrimStart('\', '/').Replace('\', '/')
            $entryName = "$RootFolderName/$relPath"
            [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
                $archive,
                $file.FullName,
                $entryName,
                [System.IO.Compression.CompressionLevel]::Optimal
            ) | Out-Null
        }
    } finally {
        $archive.Dispose()
    }
}

$ResolvedVersion = Resolve-AppVersion -Root $ProjectRoot -ExplicitVersion $Version
$BundleName = "StalzoneMaster"
$ZipName = "$BundleName-v$ResolvedVersion-win64.zip"
$ZipPath = Join-Path $OutputDir $ZipName
$SumsPath = Join-Path $OutputDir "SHA256SUMS.txt"
$StageDir = Join-Path $OutputDir $BundleName

Write-Host "[package_portable] Project root : $ProjectRoot"
Write-Host "[package_portable] App version  : $ResolvedVersion"
Write-Host "[package_portable] Target zip   : $ZipPath"

# Validate required static inputs
$requiredInputs = @(
    @{ Rel = "data\exbo_db.zst";        Required = $true },
    @{ Rel = "data\opening_book.json";  Required = $true },
    @{ Rel = "assets\app_icon.ico";     Required = $true },
    @{ Rel = "LICENSE";                 Required = $true },
    @{ Rel = "README.md";               Required = $true }
)

$missing = @()
foreach ($item in $requiredInputs) {
    $full = Join-Path $ProjectRoot $item.Rel
    if (-not (Test-Path -LiteralPath $full)) {
        $missing += $item.Rel
    } elseif ((Get-Item -LiteralPath $full).Length -eq 0) {
        $missing += "$($item.Rel) (empty file)"
    }
}

if ($missing.Count -gt 0) {
    throw ("Missing or empty required release inputs:`n - " + ($missing -join "`n - "))
}

if ($CheckOnly) {
    Write-Host "[package_portable] Preflight checks PASSED (check-only mode)."
    exit 0
}

$ResolvedExe = Resolve-ExecutablePath -Root $ProjectRoot -ExplicitExe $ExePath
$ExeDir = Split-Path -Path $ResolvedExe -Parent
$IsGnuBuild = $ResolvedExe -match 'windows-gnu'

Write-Host "[package_portable] Executable   : $ResolvedExe"

if ($RequireStaticMsvc -and $IsGnuBuild) {
    throw "RequireStaticMsvc was set, but resolved executable is a windows-gnu build: $ResolvedExe"
}

# Prepare clean staging directory (do not touch Vite dist/index.html or dist/assets)
if (-not (Test-Path -LiteralPath $OutputDir)) {
    New-Item -ItemType Directory -Path $OutputDir -Force | Out-Null
}
if (Test-Path -LiteralPath $StageDir) {
    Remove-Item -LiteralPath $StageDir -Recurse -Force
}

New-Item -ItemType Directory -Path $StageDir -Force | Out-Null
New-Item -ItemType Directory -Path (Join-Path $StageDir "data") -Force | Out-Null
New-Item -ItemType Directory -Path (Join-Path $StageDir "assets") -Force | Out-Null

# Copy executable
Copy-Item -LiteralPath $ResolvedExe -Destination (Join-Path $StageDir "StalzoneMaster.exe") -Force

# Copy the StalzoneSnowmanSolver.exe shim (crates/legacy-launcher). The v1.1.0 updater relaunches
# that file name after extracting, and old shortcuts point at it; the shim starts StalzoneMaster.exe.
$LegacyShim = Join-Path $ExeDir "StalzoneSnowmanSolver.exe"
if (Test-Path -LiteralPath $LegacyShim) {
    Copy-Item -LiteralPath $LegacyShim -Destination (Join-Path $StageDir "StalzoneSnowmanSolver.exe") -Force
} elseif ($RequireStaticMsvc) {
    throw "Missing $LegacyShim (build it with: cargo build --release -p legacy-launcher). Required for the v1.1.0 upgrade path."
} else {
    Write-Warning "StalzoneSnowmanSolver.exe shim not found beside the binary; v1.1.0 auto-update would relaunch the old build."
}

# Optional WebView2Loader.dll for local GNU builds only (MSVC statically links it)
if (($IncludeWebView2Dll -or $IsGnuBuild) -and (-not $RequireStaticMsvc)) {
    $loaderDll = Find-WebView2LoaderDll -ExeDir $ExeDir -Root $ProjectRoot
    if ($loaderDll) {
        Copy-Item -LiteralPath $loaderDll -Destination (Join-Path $StageDir "WebView2Loader.dll") -Force
        Write-Host "[package_portable] Included GNU runtime DLL: $loaderDll"
    } elseif ($IsGnuBuild) {
        Write-Warning "GNU build detected, but WebView2Loader.dll was not found beside the binary."
    }
}

# Copy bundled data, assets, license, and README
Copy-Item -LiteralPath (Join-Path $ProjectRoot "data\exbo_db.zst")       -Destination (Join-Path $StageDir "data\exbo_db.zst") -Force
Copy-Item -LiteralPath (Join-Path $ProjectRoot "data\opening_book.json") -Destination (Join-Path $StageDir "data\opening_book.json") -Force
Copy-Item -LiteralPath (Join-Path $ProjectRoot "assets\app_icon.ico")    -Destination (Join-Path $StageDir "assets\app_icon.ico") -Force
Copy-Item -LiteralPath (Join-Path $ProjectRoot "LICENSE")                -Destination (Join-Path $StageDir "LICENSE") -Force
Copy-Item -LiteralPath (Join-Path $ProjectRoot "README.md")              -Destination (Join-Path $StageDir "README.md") -Force

# Verify zero personal/runtime files slipped into staged directory
$forbiddenNames = @(
    "config.json",
    "stats.json",
    "board_analytics.json",
    "saved_builds.json",
    "tier_lists.json",
    "web_profile",
    "icon_cache",
    "logs",
    "updates"
)
$stagedItems = @(Get-ChildItem -LiteralPath $StageDir -Recurse -Force)
foreach ($entry in $stagedItems) {
    if ($forbiddenNames -contains $entry.Name.ToLowerInvariant()) {
        throw "Forbidden personal/runtime item found in staging folder: $($entry.FullName)"
    }
    if ($RequireStaticMsvc -and $entry.Name -ieq "WebView2Loader.dll") {
        throw "WebView2Loader.dll must not be bundled in static MSVC release builds!"
    }
}

# Create portable ZIP with StalzoneMaster/ top-level folder
New-DeterministicZip -SourceDir $StageDir -ZipPath $ZipPath -RootFolderName $BundleName

# Write SHA256SUMS.txt (UTF-8 without BOM, LF newline)
$Hash = (Get-FileHash -LiteralPath $ZipPath -Algorithm SHA256).Hash.ToLowerInvariant()
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($SumsPath, "$Hash  $ZipName`n", $Utf8NoBom)

$ZipSizeBytes = (Get-Item -LiteralPath $ZipPath).Length
$ZipSizeMiB = [math]::Round($ZipSizeBytes / 1MB, 2)
$ExeSizeMiB = [math]::Round((Get-Item -LiteralPath (Join-Path $StageDir "StalzoneMaster.exe")).Length / 1MB, 2)

Write-Host "[package_portable] Bundled files:"
Get-ChildItem -LiteralPath $StageDir -Recurse -File | Sort-Object FullName | ForEach-Object {
    $rel = $_.FullName.Substring($StageDir.Length).TrimStart('\', '/')
    $kb = [math]::Round($_.Length / 1KB, 1)
    Write-Host ("  - {0} ({1} KiB)" -f $rel, $kb)
}
Write-Host "[package_portable] EXE size     : $ExeSizeMiB MiB"
Write-Host "[package_portable] ZIP size     : $ZipSizeMiB MiB ($ZipSizeBytes bytes)"
Write-Host "[package_portable] SHA256       : $Hash"
Write-Host "[package_portable] Checksums    : $SumsPath"
Write-Host "[package_portable] Done."
