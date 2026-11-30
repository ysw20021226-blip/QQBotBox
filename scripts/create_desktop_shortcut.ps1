$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$pyw = Join-Path $Root "bot\.venv\Scripts\pythonw.exe"
$script = Join-Path $Root "manager\bot_manager.py"
$srcIco = Join-Path $Root "manager\assets\app.ico"
$stableDir = Join-Path $env:LOCALAPPDATA "QQBot"
$ico = Join-Path $stableDir "app.ico"
$desktop = [Environment]::GetFolderPath("Desktop")
# 用 ASCII 名，避免和桌面上的「qq机器人」文件夹撞名导致快捷方式看不见
$lnkPath = Join-Path $desktop "QQBot.lnk"

if (-not (Test-Path $script)) { throw "Missing bot_manager.py" }
if (-not (Test-Path $srcIco)) { throw "Missing app.ico" }

New-Item -ItemType Directory -Force -Path $stableDir | Out-Null
Copy-Item -Force $srcIco $ico

$target = if (Test-Path $pyw) { $pyw } else { "pythonw.exe" }

$w = New-Object -ComObject WScript.Shell
$s = $w.CreateShortcut($lnkPath)
$s.TargetPath = $target
$s.Arguments = "`"$script`""
$s.WorkingDirectory = $Root
$s.Description = "QQBOT // CTRL"
$s.WindowStyle = 1
$s.IconLocation = ($ico + ",0")
$s.Save()

Write-Host "Created $lnkPath"
Write-Host "Target  $target"
Write-Host "Icon    $ico"
