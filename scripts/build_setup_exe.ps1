# Build dist/QQBotBox-Setup.exe with PyInstaller
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$Root = Split-Path -Parent $PSScriptRoot
$Dist = Join-Path $Root "dist"
$Zip = Join-Path $Dist "payload.zip"
$SetupPy = Join-Path $Root "installer\setup_gui.py"
$Ico = Join-Path $Root "manager\assets\app.ico"
$OutName = "QQBotBox-Setup"

if (-not (Test-Path $Zip)) {
    Write-Host "Missing payload.zip, preparing..." -ForegroundColor Yellow
    & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "prepare_release_payload.ps1")
}
if (-not (Test-Path $SetupPy)) { throw "Missing installer\setup_gui.py" }

$pyi = Get-Command pyinstaller -ErrorAction SilentlyContinue
if (-not $pyi) {
    python -m pip install -U pyinstaller
}

Write-Host "=== PyInstaller Setup.exe ===" -ForegroundColor Cyan
$pyiArgs = @(
    "--noconfirm",
    "--clean",
    "--onefile",
    "--windowed",
    "--name", $OutName,
    "--distpath", $Dist,
    "--workpath", (Join-Path $Dist "build_setup"),
    "--specpath", (Join-Path $Dist "build_setup"),
    "--add-data", ($Zip + ";."),
    $SetupPy
)
if (Test-Path $Ico) {
    $pyiArgs = @("--icon", $Ico) + $pyiArgs
}

& pyinstaller @pyiArgs
$exe = Join-Path $Dist ($OutName + ".exe")
if (-not (Test-Path $exe)) { throw "Build failed: $exe missing" }
Write-Host "OK: $exe" -ForegroundColor Green
Write-Host "Put this file on GitHub Releases for public download."
