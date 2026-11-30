"""
彻底卸载：停止相关进程后，删除安装目录、协议端目录、本机缓存、桌面快捷方式与运行记录。

因启动器自身位于安装目录内，实际删目录会通过临时脚本在进程退出后执行。
"""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path


def collect_uninstall_targets(root: Path, cfg: dict | None = None) -> list[Path]:
    """汇总将被删除的路径（去重、仅保留存在的）。"""
    cfg = cfg or {}
    targets: list[Path] = []

    root = root.resolve()
    targets.append(root)

    sl = cfg.get("snowluma") if isinstance(cfg.get("snowluma"), dict) else {}
    home = Path(str(sl.get("homeDir") or "").strip() or r"D:\SnowLuma")
    if home.exists():
        targets.append(home.resolve())

    local = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    for name in ("QQBotBox", "QQBot", "InkTide", "QQ机器人"):
        p = local / name
        if p.exists():
            targets.append(p.resolve())

    # 常见 SnowLuma 默认安装位（配置写错时兜底）
    for p in (local / "SnowLuma", Path(r"D:\SnowLuma")):
        if p.exists():
            targets.append(p.resolve())

    # 去重，保持顺序
    seen: set[str] = set()
    out: list[Path] = []
    for t in targets:
        key = str(t).lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(t)
    return out


def desktop_shortcut_paths() -> list[Path]:
    """桌面上可能留下的快捷方式。"""
    desktop = Path(os.environ.get("USERPROFILE") or Path.home()) / "Desktop"
    # 也扫 Public Desktop
    public = Path(os.environ.get("PUBLIC") or r"C:\Users\Public") / "Desktop"
    names = (
        "QQ机器人盒子.lnk",
        "QQ机器人.lnk",
        "QQBot.lnk",
        "InkTide.lnk",
        "QQBOT启动器.lnk",
        "QQ-Bot.lnk",
    )
    found: list[Path] = []
    for base in (desktop, public):
        if not base.exists():
            continue
        for name in names:
            p = base / name
            if p.exists():
                found.append(p)
        # 模糊：名字里带机器人盒子 / QQBotBox
        try:
            for p in base.glob("*.lnk"):
                n = p.name.lower()
                if "qqbot" in n or "inktude" in n or "inktide" in n:
                    found.append(p)
                if "机器人盒子" in p.name or "inktide" in n:
                    found.append(p)
        except Exception:
            pass
    # 去重
    seen: set[str] = set()
    out: list[Path] = []
    for p in found:
        k = str(p).lower()
        if k in seen:
            continue
        seen.add(k)
        out.append(p)
    return out


def format_plan(targets: list[Path], shortcuts: list[Path]) -> str:
    """给人看的卸载清单。"""
    lines = ["将删除下列内容（不可恢复）：", ""]
    lines.append("【目录】")
    for t in targets:
        lines.append(f"  · {t}")
    if not targets:
        lines.append("  （无）")
    lines.append("")
    lines.append("【桌面快捷方式】")
    for s in shortcuts:
        lines.append(f"  · {s}")
    if not shortcuts:
        lines.append("  （无）")
    lines.append("")
    lines.append("含：程序、依赖、下载缓存、XP/开关等运行记录、SnowLuma 目录（若存在）。")
    lines.append("不会动 PC QQ 客户端本身。")
    return "\n".join(lines)


def _ps_quote(path: Path) -> str:
    return "'" + str(path).replace("'", "''") + "'"


def schedule_uninstall_after_exit(
    *,
    root: Path,
    cfg: dict | None,
    delay_sec: float = 2.5,
) -> Path:
    """
    写出临时卸载脚本并后台启动；调用方应尽快退出进程。
    返回脚本路径。
    """
    targets = collect_uninstall_targets(root, cfg)
    shortcuts = desktop_shortcut_paths()

    # 临时脚本放在 TEMP，避免装在即将删除的目录里
    script = Path(tempfile.gettempdir()) / f"qqbotbox_uninstall_{os.getpid()}.ps1"
    target_lines = ",\n  ".join(_ps_quote(t) for t in targets) or _ps_quote(root)
    shortcut_lines = ",\n  ".join(_ps_quote(s) for s in shortcuts)

    body = f"""$ErrorActionPreference = 'SilentlyContinue'
Start-Sleep -Seconds {delay_sec}

# 只结束「命令行含安装目录 / SnowLuma 目录」的进程，避免误杀其它 Python
$roots = @(
  {target_lines}
)
try {{
  Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | ForEach-Object {{
    $cmd = $_.CommandLine
    if (-not $cmd) {{ return }}
    foreach ($r in $roots) {{
      if ($r -and ($cmd -like ("*" + $r + "*"))) {{
        try {{ Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }} catch {{}}
        break
      }}
    }}
  }}
}} catch {{}}
Start-Sleep -Seconds 1

$dirs = @(
  {target_lines}
)
foreach ($d in $dirs) {{
  if (Test-Path -LiteralPath $d) {{
    try {{ Remove-Item -LiteralPath $d -Recurse -Force -ErrorAction SilentlyContinue }} catch {{}}
  }}
}}

$links = @(
  {shortcut_lines if shortcut_lines else "''"}
)
foreach ($l in $links) {{
  if ($l -and (Test-Path -LiteralPath $l)) {{
    try {{ Remove-Item -LiteralPath $l -Force -ErrorAction SilentlyContinue }} catch {{}}
  }}
}}

# 再扫一遍桌面残留
$desktops = @(
  [Environment]::GetFolderPath('Desktop'),
  (Join-Path $env:PUBLIC 'Desktop')
)
foreach ($desk in $desktops) {{
  if (-not $desk) {{ continue }}
  Get-ChildItem -LiteralPath $desk -Filter '*.lnk' -ErrorAction SilentlyContinue | ForEach-Object {{
    $n = $_.Name
    if ($n -match 'QQBot|InkTide|机器人盒子|QQ机器人') {{
      try {{ Remove-Item -LiteralPath $_.FullName -Force -ErrorAction SilentlyContinue }} catch {{}}
    }}
  }}
}}

Remove-Item -LiteralPath $MyInvocation.MyCommand.Path -Force -ErrorAction SilentlyContinue
"""
    script.write_text(body, encoding="utf-8")

    flags = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
    subprocess.Popen(
        [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-WindowStyle",
            "Hidden",
            "-File",
            str(script),
        ],
        cwd=str(tempfile.gettempdir()),
        creationflags=flags,
        close_fds=True,
    )
    return script
