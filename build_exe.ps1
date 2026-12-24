<#
.SYNOPSIS
    Builds a standalone, shareable Windows executable (dist\HyperOS_Debloater.exe)
    using PyInstaller. Bundles packages_db.json so users do NOT need Python installed.

.USAGE
    powershell -ExecutionPolicy Bypass -File .\build_exe.ps1
#>

$ErrorActionPreference = "Stop"

Write-Host "[1/3] Checking / installing PyInstaller..." -ForegroundColor Cyan
python -c "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('PyInstaller') else 1)"
if ($LASTEXITCODE -ne 0) {
    python -m pip install --upgrade pyinstaller
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller installation failed." }
}

Write-Host "[2/3] Building standalone EXE..." -ForegroundColor Cyan
$workDir = Join-Path $env:TEMP "hyperos_pyi_build"
$specDir = Join-Path $env:TEMP "hyperos_pyi_spec"
$rootDir     = Split-Path -Parent $MyInvocation.MyCommand.Path
$dbFile      = Join-Path $rootDir "packages_db.json"
$iconFile    = Join-Path $rootDir "assets\app.ico"
$versionFile = Join-Path $rootDir "version_info.txt"
$entry       = Join-Path $rootDir "main.py"
$pyiArgs = @(
    "-m", "PyInstaller",
    "--noconfirm",
    "--clean",
    "--onefile",
    "--windowed",
    "--noupx",
    "--name", "HyperOS_Debloater",
    "--workpath", $workDir,
    "--specpath", $specDir,
    "--distpath", (Join-Path $rootDir "dist"),
    "--add-data", "${dbFile};."
)
if (Test-Path $iconFile) {
    $pyiArgs += @("--icon", $iconFile, "--add-data", "${iconFile};assets")
}
if (Test-Path $versionFile) {
    $pyiArgs += @("--version-file", $versionFile)
}
$pyiArgs += $entry
python @pyiArgs
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed." }

$exePath = Join-Path $rootDir "dist\HyperOS_Debloater.exe"
$sumPath = Join-Path $rootDir "dist\SHA256SUMS.txt"
$hash = (Get-FileHash -Path $exePath -Algorithm SHA256).Hash.ToLower()
"$hash  HyperOS_Debloater.exe" | Set-Content -Path $sumPath -Encoding ascii

Write-Host "[3/3] Build complete!" -ForegroundColor Green
Write-Host "Shareable EXE: $exePath" -ForegroundColor Yellow
Write-Host "SHA-256 file:  $sumPath ($hash)" -ForegroundColor Yellow
Write-Host "Tip: Place a 'platform-tools' folder next to the EXE so users don't even need ADB installed." -ForegroundColor Cyan
