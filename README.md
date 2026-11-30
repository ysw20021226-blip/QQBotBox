# QQ机器人盒子

QQ 群机器人一键启动器：**禁漫（JM）** + **鸣潮**。  
带图形向导和控制台，装好依赖后点几下就能跑。

> 个人数据（密码、群开关、XP 记录等）只留在本机，不会进仓库。

---

## 能做什么

| 模块 | 作用 |
|------|------|
| **禁漫 JM** | 群里搜本、看本、日榜、XP 记录等（NoneBot 插件） |
| **鸣潮** | 查面板、体力等（早柚 gsuid_core + WutheringWavesUID） |
| **启动器** | 选链路、登录机器人 QQ、看服务状态、按群开关功能 |

链路默认 **SnowLuma**（也可用 NapCat）。不包含 AI 陪伴。

---

## 普通用户：用安装包（推荐）

1. 本机先有：**Git**、**Python 3.10–3.12**、**PC QQ**  
2. 打开 [Releases](https://github.com/ysw20021226-blip/QQBotBox/releases) 下载 **`QQBotBox-Setup.exe`**  
3. 运行安装包 → 选安装目录 → 自动装 JM / 鸣潮 / SnowLuma，并生成桌面快捷方式  
4. 用 **PC QQ 登录机器人号**（保持在线）  
5. 双击桌面 **QQ机器人盒子** → 按向导：选功能 → 登录/加载 QQ → 进控制台  

安装包只在 Releases 提供，不塞进源码目录。

---

## 开发者：从源码跑

```powershell
# 装依赖（JM + 鸣潮插件 + SnowLuma）
powershell -ExecutionPolicy Bypass -File .\scripts\setup_deps.ps1

# 桌面快捷方式
powershell -ExecutionPolicy Bypass -File .\scripts\create_desktop_shortcut.ps1
```

然后：

1. 复制配置模板并按需填写  
   - `manager/config.example.json` → `config.json`  
   - `manager/secrets.example.json` → `secrets.json`  
   - `bot/.env.example` → `.env.prod`  
2. PC QQ 登录机器人号  
3. 双击桌面 **QQ机器人盒子**，走完向导三步  

打包给别人用的安装包：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\prepare_release_payload.ps1
powershell -ExecutionPolicy Bypass -File .\scripts\build_setup_exe.ps1
```

产物：`dist/QQBotBox-Setup.exe`

---

## 启动向导在干什么

1. **选择** — SnowLuma / NapCat，勾选 JM、鸣潮  
2. **登录** — 启动协议端，选要加载的 QQ，打开登录页  
3. **控制台** — 看服务是否在跑、开关群功能、打开登录页、看日志  

控制台右上角 **⚙ 设置 → 卸载**：可删除安装目录、下载缓存、运行记录、桌面快捷方式及相关 SnowLuma 目录（不影响 PC QQ）。

更细的部署说明见 [`docs/DEPLOY.md`](docs/DEPLOY.md)。

---

## 目录（源码）

```
bot/         NoneBot2 + JM / 群范围等插件
manager/     启动器 GUI、配置模板
scripts/     依赖安装、快捷方式、打安装包
installer/   Setup 向导源码
docs/        部署说明
```

`gsuid_core`、NapCat、SnowLuma 本体由脚本拉取，不进本仓库。

---

## 安全提醒

请勿提交或公开分享：

- `manager/secrets.json`、`manager/config.json`  
- `bot/.env.prod`、`bot/data/`  
- 本机下载的图集、登录态  

公开仓库前请脱敏群号与账号。
