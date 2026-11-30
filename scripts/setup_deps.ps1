# 一键安装：JM(bot+jmcomic) + 鸣潮(gsuid_core+WutheringWavesUID) + SnowLuma
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$SnowLumaVersion = "2.0.3"
$GhMirrors = @(
    "",
    "https://ghfast.top/",
    "https://gh-proxy.com/",
    "https://ghproxy.net/",
    "https://mirror.ghproxy.com/"
)

function Write-Step([string]$msg) { Write-Host $msg -ForegroundColor Cyan }
function Write-Ok([string]$msg) { Write-Host $msg -ForegroundColor Green }
function Write-Skip([string]$msg) { Write-Host $msg -ForegroundColor Yellow }

function Ensure-Command([string]$Name) {
    return [bool](Get-Command $Name -ErrorAction SilentlyContinue)
}

function Download-WithMirrors([string]$Url, [string]$OutFile) {
    $dir = Split-Path -Parent $OutFile
    if ($dir -and -not (Test-Path $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
    foreach ($m in $GhMirrors) {
        $u = if ($m) { "$m$Url" } else { $Url }
        try {
            Write-Host "  下载: $u"
            Invoke-WebRequest -Uri $u -OutFile $OutFile -TimeoutSec 180 -UserAgent "QQBotBoxSetup"
            if ((Test-Path $OutFile) -and ((Get-Item $OutFile).Length -gt 1000)) { return $true }
        } catch {
            Write-Host "  失败: $($_.Exception.Message)" -ForegroundColor DarkYellow
        }
    }
    return $false
}

function Ensure-Uv {
    if (Ensure-Command "uv") { return }
    Write-Step "[安装] uv …"
    try {
        irm https://astral.sh/uv/install.ps1 | iex
    } catch {
        Write-Host "uv 安装失败，将尽量用 python -m venv / pip：$($_.Exception.Message)" -ForegroundColor Yellow
    }
    $env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" +
                [System.Environment]::GetEnvironmentVariable("Path", "User")
}

Write-Host "=== QQ机器人盒子 依赖安装（JM + 鸣潮 + SnowLuma）===" -ForegroundColor Cyan
Write-Host "仓库根目录: $Root"

if (-not (Ensure-Command "git")) { throw "需要 Git，请先安装 https://git-scm.com/" }
if (-not (Ensure-Command "python")) { throw "需要 Python 3.10–3.12，并加入 PATH" }
Ensure-Uv

# ---------- JM：bot venv + jmcomic ----------
$bot = Join-Path $Root "bot"
$venvPy = Join-Path $bot ".venv\Scripts\python.exe"
$venvPip = Join-Path $bot ".venv\Scripts\pip.exe"
if (-not (Test-Path $venvPy)) {
    Write-Step "[创建] bot/.venv …"
    Push-Location $bot
    try {
        if (Ensure-Command "uv") {
            uv venv .venv
        } else {
            python -m venv .venv
        }
        & $venvPy -m pip install -U pip
        & $venvPip install -e .
    } finally {
        Pop-Location
    }
    Write-Ok "[完成] bot 虚拟环境"
} else {
    Write-Skip "[跳过] bot/.venv 已存在"
    Push-Location $bot
    try {
        & $venvPip install -e . --quiet
    } catch { }
    finally { Pop-Location }
}

Write-Step "[安装] jmcomic（JM 下载 CLI）→ bot/.venv …"
& $venvPip install -U "jmcomic" | Out-Host
$jmv = Join-Path $bot ".venv\Scripts\jmv.exe"
if (Test-Path $jmv) { Write-Ok "[完成] jmv: $jmv" } else { Write-Host "[警告] 未找到 jmv.exe，JM 下载可能失败" -ForegroundColor Yellow }

# ---------- 鸣潮：gsuid_core + WutheringWavesUID ----------
$core = Join-Path $Root "gsuid_core"
$coreGit = Join-Path $core ".git"
$needCloneCore = $false
if (Test-Path $coreGit) {
    Write-Skip "[跳过] gsuid_core 已存在"
} elseif ((Test-Path $core) -and (Get-ChildItem $core -Force | Where-Object { $_.Name -ne "README.md" })) {
    Write-Skip "[跳过] gsuid_core 目录非空，请自行确认"
} else {
    $needCloneCore = $true
}
if ($needCloneCore) {
    Write-Step "[克隆] gsuid_core …"
    if (Test-Path $core) { Remove-Item $core -Recurse -Force }
    git clone --depth 1 https://github.com/GenshinUID/gsuid_core.git $core
}
if (Test-Path (Join-Path $core "pyproject.toml")) {
    Write-Step "[同步] gsuid_core uv sync …"
    Push-Location $core
    try {
        if (Ensure-Command "uv") { uv sync } else { Write-Host "无 uv，跳过 sync（请手动安装早柚依赖）" -ForegroundColor Yellow }
    } finally {
        Pop-Location
    }
    Write-Ok "[完成] gsuid_core"
}

$pluginsRoot = Join-Path $core "gsuid_core\plugins"
$ww = Join-Path $pluginsRoot "WutheringWavesUID"
if (-not (Test-Path $pluginsRoot)) {
    New-Item -ItemType Directory -Path $pluginsRoot -Force | Out-Null
}
if (Test-Path (Join-Path $ww ".git")) {
    Write-Skip "[跳过] WutheringWavesUID 已存在"
} else {
    Write-Step "[克隆] WutheringWavesUID（鸣潮）…"
    if (Test-Path $ww) { Remove-Item $ww -Recurse -Force }
    git clone --depth 1 https://github.com/MoonShadow1976/WutheringWavesUID.git $ww
    Write-Ok "[完成] WutheringWavesUID"
}

# ---------- SnowLuma ----------
function Resolve-SnowLumaHome {
    $cfgPath = Join-Path $Root "manager\config.json"
    if (Test-Path $cfgPath) {
        try {
            $cfg = Get-Content $cfgPath -Raw -Encoding UTF8 | ConvertFrom-Json
            $h = [string]$cfg.snowluma.homeDir
            if ($h -and (Test-Path (Join-Path $h "index.mjs"))) { return $h }
            if ($h) { return $h }
        } catch { }
    }
    if (Test-Path "D:\SnowLuma\index.mjs") { return "D:\SnowLuma" }
    return (Join-Path $env:LOCALAPPDATA "SnowLuma")
}

$snowHome = Resolve-SnowLumaHome
Write-Step "[SnowLuma] 目标目录: $snowHome"
if (Test-Path (Join-Path $snowHome "index.mjs")) {
    Write-Skip "[跳过] SnowLuma 已安装"
} else {
    $tmp = Join-Path $env:TEMP ("SnowLuma-" + $SnowLumaVersion + ".zip")
    $url = "https://github.com/SnowLuma/SnowLuma/releases/download/v$SnowLumaVersion/SnowLuma-v$SnowLumaVersion-win-x64-lite.zip"
    Write-Step "[下载] SnowLuma v$SnowLumaVersion …"
    if (-not (Download-WithMirrors $url $tmp)) {
        throw "SnowLuma 下载失败。请检查网络或手动安装到 $snowHome"
    }
    if (Test-Path $snowHome) {
        # 空目录或旧残骸
        $hasIndex = Test-Path (Join-Path $snowHome "index.mjs")
        if (-not $hasIndex) {
            Get-ChildItem $snowHome -Force -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
    New-Item -ItemType Directory -Path $snowHome -Force | Out-Null
    Write-Step "[解压] → $snowHome"
    Expand-Archive -Path $tmp -DestinationPath $snowHome -Force
    # 有的包会多一层目录
    if (-not (Test-Path (Join-Path $snowHome "index.mjs"))) {
        $inner = Get-ChildItem $snowHome -Directory | Select-Object -First 1
        if ($inner -and (Test-Path (Join-Path $inner.FullName "index.mjs"))) {
            Get-ChildItem $inner.FullName -Force | ForEach-Object {
                Move-Item $_.FullName -Destination $snowHome -Force
            }
            Remove-Item $inner.FullName -Force -ErrorAction SilentlyContinue
        }
    }
    if (-not (Test-Path (Join-Path $snowHome "index.mjs"))) {
        throw "SnowLuma 解压后未找到 index.mjs"
    }
    Write-Ok "[完成] SnowLuma → $snowHome"
}

# ---------- 配置模板 + 写入 snowluma.homeDir ----------
$envProd = Join-Path $bot ".env.prod"
$envEx = Join-Path $bot ".env.example"
if (-not (Test-Path $envProd) -and (Test-Path $envEx)) {
    Copy-Item $envEx $envProd
    Write-Ok "[生成] bot/.env.prod"
}

$sec = Join-Path $Root "manager\secrets.json"
$secEx = Join-Path $Root "manager\secrets.example.json"
if (-not (Test-Path $sec) -and (Test-Path $secEx)) {
    Copy-Item $secEx $sec
    Write-Ok "[生成] manager/secrets.json"
}

$cfg = Join-Path $Root "manager\config.json"
$cfgEx = Join-Path $Root "manager\config.example.json"
if (-not (Test-Path $cfg) -and (Test-Path $cfgEx)) {
    Copy-Item $cfgEx $cfg
    Write-Ok "[生成] manager/config.json"
}
if (Test-Path $cfg) {
    try {
        $obj = Get-Content $cfg -Raw -Encoding UTF8 | ConvertFrom-Json
        if (-not $obj.snowluma) { $obj | Add-Member -NotePropertyName snowluma -NotePropertyValue (@{}) }
        $obj.snowluma.homeDir = $snowHome
        $obj.protocol = "snowluma"
        if (-not $obj.features) {
            $obj | Add-Member -NotePropertyName features -NotePropertyValue (@{ jm = $true; ww = $true })
        } else {
            $obj.features.jm = $true
            $obj.features.ww = $true
        }
        $json = $obj | ConvertTo-Json -Depth 8
        Set-Content -Path $cfg -Value $json -Encoding UTF8
        Write-Ok "[写入] config.json snowluma.homeDir = $snowHome"
    } catch {
        Write-Host "写入 config.json 失败：$($_.Exception.Message)" -ForegroundColor Yellow
    }
}

Write-Host ""
Write-Ok "依赖安装完成。"
Write-Host "接下来：安装/登录 PC QQ → 双击桌面「QQ机器人」走向导（选账号并加载）。"
Write-Host "SnowLuma: $snowHome"
