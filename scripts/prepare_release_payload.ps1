# 打一份可公开分发的程序包（不含密钥、本机数据、第三方大目录、AI 桥）
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$Root = Split-Path -Parent $PSScriptRoot
$Dist = Join-Path $Root "dist"
$Stage = Join-Path $Dist "payload_src"
$Zip = Join-Path $Dist "payload.zip"

Write-Host "=== 准备公开 payload ===" -ForegroundColor Cyan
if (Test-Path $Stage) { Remove-Item $Stage -Recurse -Force }
New-Item -ItemType Directory -Path $Stage | Out-Null
New-Item -ItemType Directory -Path $Dist -Force | Out-Null

$include = @(
    "bot",
    "manager",
    "scripts",
    "docs",
    "napcat",
    "gsuid_core",
    "README.md",
    "项目布局.md",
    "start_launcher.bat",
    "start_launcher.vbs",
    "一键启动.bat",
    "一键停止.bat"
)

foreach ($name in $include) {
    $src = Join-Path $Root $name
    if (-not (Test-Path $src)) { continue }
    $dst = Join-Path $Stage $name
    Write-Host "复制 $name"
    Copy-Item $src $dst -Recurse -Force
}

# 清掉不该进公开包的内容
$removePaths = @(
    "manager\secrets.json",
    "manager\logs",
    "manager\config.json",
    "bot\.venv",
    "bot\.env",
    "bot\.env.prod",
    "bot\.env.dev",
    "bot\.env.local",
    "bot\data\jm_comic_cache",
    "bot\data\pica_cache",
    "bot\data\jm_album_index.json",
    "bot\data\jm_xp.json",
    "bot\data\service_switches.json",
    "feiyu"
)
foreach ($rel in $removePaths) {
    $p = Join-Path $Stage $rel
    if (Test-Path $p) {
        Remove-Item $p -Recurse -Force
        Write-Host "排除 $rel" -ForegroundColor Yellow
    }
}

# napcat / gsuid_core 只留 README（二进制与上游仓由安装脚本拉）
foreach ($vendor in @("napcat", "gsuid_core")) {
    $dir = Join-Path $Stage $vendor
    if (-not (Test-Path $dir)) { continue }
    Get-ChildItem $dir -Force | Where-Object { $_.Name -ne "README.md" } | ForEach-Object {
        Remove-Item $_.FullName -Recurse -Force
    }
}

# 清理 Python 缓存
Get-ChildItem $Stage -Recurse -Directory -Filter "__pycache__" -ErrorAction SilentlyContinue |
    Remove-Item -Recurse -Force -ErrorAction SilentlyContinue

if (Test-Path $Zip) { Remove-Item $Zip -Force }
Compress-Archive -Path (Join-Path $Stage "*") -DestinationPath $Zip -Force
Write-Host "已生成 $Zip" -ForegroundColor Green
Write-Host "下一步: powershell -File .\scripts\build_setup_exe.ps1"
