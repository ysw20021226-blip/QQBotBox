"""
QQ 机器人安装向导（打包成 Setup.exe 后给公开 Release 用）。

职责：解压程序包 → 自动装 JM/鸣潮/SnowLuma 依赖 → 桌面快捷方式 → 可选启动。
不含 AI 人设/本机密钥；PC QQ 客户端仍需用户自行安装登录。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import tkinter as tk
import zipfile
from pathlib import Path
from tkinter import filedialog, messagebox

COLORS = {
    "bg": "#12151a",
    "panel": "#1a1f27",
    "border": "#2e3642",
    "text": "#e8edf4",
    "muted": "#8b95a5",
    "accent": "#5eead4",
    "btn": "#2a3340",
    "warn": "#f5a524",
}


def _app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent


def _default_install_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(base) / "QQ机器人"


def _find_payload() -> Path:
    here = _app_dir()
    for p in (here / "payload.zip", here.parent / "dist" / "payload.zip"):
        if p.exists():
            return p
    raise FileNotFoundError("找不到 payload.zip（请先运行 scripts/prepare_release_payload.ps1）")


class InstallerApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("QQ机器人盒子 - 安装")
        self.resizable(False, False)
        self.configure(bg=COLORS["bg"])
        self.install_dir = tk.StringVar(value=str(_default_install_dir()))
        self.status = tk.StringVar(value="选择安装目录后点「开始安装」。")
        self._busy = False
        self._build()
        self.update_idletasks()
        w, h = 560, 460
        x = max(0, (self.winfo_screenwidth() - w) // 2)
        y = max(0, (self.winfo_screenheight() - h) // 2)
        self.geometry(f"{w}x{h}+{x}+{y}")

    def _build(self) -> None:
        box = tk.Frame(self, bg=COLORS["bg"])
        box.pack(fill="both", expand=True, padx=28, pady=24)

        tk.Label(
            box,
            text="安装 QQ机器人盒子",
            font=("Segoe UI Semibold", 16),
            fg=COLORS["text"],
            bg=COLORS["bg"],
        ).pack(anchor="w")
        tk.Label(
            box,
            text="QQ 群机器人启动器：禁漫 JM + 鸣潮。\n将自动安装启动器、JM、鸣潮插件、SnowLuma。\n请本机已装 Git、Python 3.10–3.12；PC QQ 需自行安装并登录机器人号。",
            font=("Segoe UI", 10),
            fg=COLORS["muted"],
            bg=COLORS["bg"],
            justify="left",
            anchor="w",
        ).pack(anchor="w", pady=(8, 16))

        row = tk.Frame(box, bg=COLORS["bg"])
        row.pack(fill="x")
        tk.Entry(
            row,
            textvariable=self.install_dir,
            font=("Segoe UI", 10),
            bg=COLORS["panel"],
            fg=COLORS["text"],
            insertbackground=COLORS["text"],
            relief="flat",
        ).pack(side="left", fill="x", expand=True, ipady=6)
        tk.Button(
            row,
            text="浏览…",
            command=self._browse,
            font=("Segoe UI", 9),
            fg=COLORS["text"],
            bg=COLORS["btn"],
            relief="flat",
            padx=12,
            pady=6,
            cursor="hand2",
        ).pack(side="left", padx=(8, 0))

        tk.Label(
            box,
            textvariable=self.status,
            font=("Segoe UI", 10),
            fg=COLORS["warn"],
            bg=COLORS["bg"],
            wraplength=480,
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(18, 12))

        self.log = tk.Text(
            box,
            height=9,
            wrap="word",
            bg="#0e1116",
            fg=COLORS["text"],
            font=("Cascadia Mono", 9),
            relief="flat",
            padx=8,
            pady=8,
        )
        self.log.pack(fill="both", expand=True)

        actions = tk.Frame(box, bg=COLORS["bg"])
        actions.pack(fill="x", pady=(12, 0))
        self.btn = tk.Button(
            actions,
            text="开始安装",
            command=self._start,
            font=("Segoe UI Semibold", 10),
            fg="#0b1a12",
            bg=COLORS["accent"],
            relief="flat",
            padx=18,
            pady=8,
            cursor="hand2",
        )
        self.btn.pack(side="right")

    def _browse(self) -> None:
        path = filedialog.askdirectory(initialdir=self.install_dir.get())
        if path:
            self.install_dir.set(path)

    def _append(self, line: str) -> None:
        self.log.insert("end", line + "\n")
        self.log.see("end")

    def _start(self) -> None:
        if self._busy:
            return
        target = Path(self.install_dir.get().strip())
        if not target:
            messagebox.showwarning("目录", "请填写安装目录")
            return
        self._busy = True
        self.btn.configure(state="disabled")
        self.status.set("安装中…")
        threading.Thread(target=self._worker, args=(target,), daemon=True).start()

    def _worker(self, target: Path) -> None:
        try:
            payload = _find_payload()
            self.after(0, lambda: self._append(f"解压到 {target}"))
            target.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(payload, "r") as zf:
                zf.extractall(target)

            # 模板 → 本机配置（不覆盖已有）
            pairs = [
                (target / "manager" / "config.example.json", target / "manager" / "config.json"),
                (target / "manager" / "secrets.example.json", target / "manager" / "secrets.json"),
                (target / "bot" / ".env.example", target / "bot" / ".env.prod"),
            ]
            for src, dst in pairs:
                if src.exists() and not dst.exists():
                    shutil.copy2(src, dst)
                    self.after(0, lambda d=dst: self._append(f"生成 {d.name}"))

            setup = target / "scripts" / "setup_deps.ps1"
            if setup.exists():
                self.after(0, lambda: self._append("运行依赖安装（需联网，下方会滚动显示进度）…"))
                self.after(0, lambda: self.status.set("正在下载/安装依赖，请稍候…"))
                flags = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
                env = os.environ.copy()
                env["PYTHONUNBUFFERED"] = "1"
                proc = subprocess.Popen(
                    [
                        "powershell",
                        "-NoProfile",
                        "-ExecutionPolicy",
                        "Bypass",
                        "-File",
                        str(setup),
                    ],
                    cwd=str(target),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    env=env,
                    creationflags=flags,
                )
                assert proc.stdout is not None
                for raw in proc.stdout:
                    line = raw.rstrip("\r\n")
                    if line:
                        short = line if len(line) <= 60 else (line[:57] + "…")
                        self.after(0, lambda L=line: self._append(L))
                        self.after(0, lambda S=short: self.status.set(S))
                code = proc.wait()
                if code != 0:
                    self.after(0, lambda c=code: self._append(f"依赖安装告警：退出码 {c}"))

            shortcut = target / "scripts" / "create_desktop_shortcut.ps1"
            if shortcut.exists():
                subprocess.run(
                    [
                        "powershell",
                        "-NoProfile",
                        "-ExecutionPolicy",
                        "Bypass",
                        "-File",
                        str(shortcut),
                    ],
                    cwd=str(target),
                    capture_output=True,
                    creationflags=subprocess.CREATE_NO_WINDOW
                    if hasattr(subprocess, "CREATE_NO_WINDOW")
                    else 0,
                )
                self.after(0, lambda: self._append("已创建桌面快捷方式「QQ机器人」"))

            self.after(
                0,
                lambda: self._done(
                    target,
                    True,
                    "安装完成。请确认 PC QQ 已登录机器人号，然后打开「QQ机器人」向导。",
                ),
            )
        except Exception as e:
            self.after(0, lambda: self._done(target, False, f"安装失败：{e}"))

    def _done(self, target: Path, ok: bool, msg: str) -> None:
        self._busy = False
        self.btn.configure(state="normal")
        self.status.set(msg)
        self._append(msg)
        if ok:
            if messagebox.askyesno("完成", f"{msg}\n\n现在启动向导吗？"):
                vbs = target / "start_launcher.vbs"
                if vbs.exists():
                    os.startfile(str(vbs))  # noqa: S606
        else:
            messagebox.showerror("安装失败", msg)


def main() -> None:
    app = InstallerApp()
    app.mainloop()


if __name__ == "__main__":
    main()
