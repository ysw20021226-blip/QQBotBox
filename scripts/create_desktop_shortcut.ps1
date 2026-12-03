$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$pyw = Join-Path $Root "bot\.venv\Scripts\pythonw.exe"
$script = Join-Path $Root "manager\bot_manager.py"
$srcIco = Join-Path $Root "manager\assets\app.ico"
$stableDir = Join-Path $env:LOCALAPPDATA "QQBotBox"
$ico = Join-Path $stableDir "app.ico"
$desktop = [Environment]::GetFolderPath("Desktop")
$lnkName = "QQ" + [char]0x673A + [char]0x5668 + [char]0x4EBA + [char]0x76D2 + [char]0x5B50 + ".lnk"
$lnkPath = Join-Path $desktop $lnkName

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
$s.Description = "QQ Bot Box"
$s.WindowStyle = 1
$s.IconLocation = ($ico + ",0")
$s.Save()

foreach ($old in @("QQBot.lnk", "InkTide.lnk")) {
    $p = Join-Path $desktop $old
    if (Test-Path $p) { Remove-Item $p -Force -ErrorAction SilentlyContinue }
}

Write-Host "Created $lnkPath"
Write-Host "Target  $target"
Write-Host "Icon    $ico"
