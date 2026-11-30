# 部署说明

## 架构（推荐）

```
QQ 客户端
  └─ SnowLuma（或 NapCat）
       └─ 反向 WS → NoneBot :18080
            ├─ jm_comic（禁漫）
            └─ GenshinUID → gsuid_core :8766 → 鸣潮
```

AI 陪伴桥（feiyu）默认关闭，本仓库不作为发布内容。

## 新机器步骤

1. 安装 Git、Python 3.10–3.12、PC QQ  
2. 运行 `QQBotBox-Setup.exe`（或源码下执行 `scripts\setup_deps.ps1`）  
   - 自动：bot+jmcomic（JM）、gsuid_core+WutheringWavesUID（鸣潮）、SnowLuma  
3. PC QQ 登录机器人号  
4. 双击桌面「QQ机器人盒子」→ 向导选账号加载 → 进入控制台  

`setup_deps.ps1` 会把 `manager/config.json` 里的 `snowluma.homeDir` 写成实际安装路径（已有 `D:\SnowLuma` 则复用，否则用 `%LOCALAPPDATA%\SnowLuma`）。

## 依赖归属

| 组件 | 是否进本仓库 | 来源 |
|------|--------------|------|
| `bot/src/plugins`、`manager` | 是 | 本项目 |
| `gsuid_core` + 鸣潮插件 | 否（脚本克隆） | 上游 GitHub |
| jmcomic | 否（装进 bot/.venv） | PyPI |
| SnowLuma | 否（脚本下载解压） | GitHub Releases |
| NapCat | 可选 | 官方 Releases |
| PC QQ | 否 | 腾讯官方 |

## 切勿提交

密码、`.env.prod`、下载图集、`gsuid_core/data`、登录态。
