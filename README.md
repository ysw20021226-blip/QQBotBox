# QQ 群机器人（JM + 鸣潮）

本机编排：**SnowLuma / NapCat** → **NoneBot2**（JM）→ **早柚 gsuid_core**（鸣潮）。

不上 AI 陪伴。第三方核心**不塞进本仓库**，用脚本安装。

## 目录

```
├── bot/                 # NoneBot2 + 自研插件（JM、群范围等）
├── manager/             # 启动器 GUI + 配置模板
├── scripts/             # 依赖安装、桌面快捷方式
├── docs/DEPLOY.md       # 部署说明
├── napcat/README.md     # NapCat 放置说明（二进制外置）
└── gsuid_core/README.md # 早柚拉取说明（代码外置）
```

## 给普通用户（推荐）

公开分发以 **安装包** 为主（GitHub Releases 里的 `QQBot-Setup.exe`）：

1. 本机先有 **Git、Python 3.10–3.12、PC QQ**  
2. 运行安装包 → 选目录 → **自动安装 JM / 鸣潮 / SnowLuma** 并生成桌面快捷方式  
3. 用 PC QQ 登录机器人号 → 双击桌面 **QQ机器人** 走启动向导  

本机开发者打包安装包：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\prepare_release_payload.ps1
powershell -ExecutionPolicy Bypass -File .\scripts\build_setup_exe.ps1
```

产物在 `dist/QQBot-Setup.exe`（含程序包，不含密钥与 AI 人设）。

## 从源码安装（开发者）

1. 安装 Git、Python 3.10–3.12、[uv](https://github.com/astral-sh/uv)
2. 克隆本仓库后执行：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\setup_deps.ps1
powershell -ExecutionPolicy Bypass -File .\scripts\create_desktop_shortcut.ps1
```

3. 安装并配置 **SnowLuma**（推荐），反向 WS：`ws://127.0.0.1:18080/onebot/v11/ws`
4. 编辑 `bot/.env.prod`、`manager/config.json`（可从 `*.example` 复制）
5. 双击桌面 **QQ机器人**，按向导走完三步

桌面快捷方式走无黑窗启动（`start_launcher.vbs`）。异常只写入 `manager/logs/launcher.log`。

## 启动向导流程

1. **弹窗1**：选链路（SnowLuma / NapCat）+ 勾选 JM / 鸣潮 + 填机器人 QQ  
2. **自动准备**：写入配置；勾了鸣潮则检查/拉取早柚；SnowLuma 写入反向 WS  
3. **弹窗2**：启动协议端并打开登录页，确认已登录  
4. **正式界面**：状态监控、启停、群开关（进入后按勾选自动拉服务）

## 功能说明

- JM：见项目内 skill / `bot/src/plugins/jm_comic`
- 鸣潮：见 `docs/DEPLOY.md` 与上游 [WutheringWavesUID](https://github.com/MoonShadow1976/WutheringWavesUID)

## 安全

- 勿提交 `manager/secrets.json`、`bot/.env.prod`、图集下载目录
- 公开仓库请先脱敏群号与账号
