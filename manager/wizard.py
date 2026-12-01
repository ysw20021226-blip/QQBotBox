"""
启动向导：弹窗1（链路+功能）→ 准备配置/依赖 → 弹窗2（登录）→ 交还给正式控制台。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import messagebox

from bot_manager import (
    COLORS,
    ROOT,
    ensure_snowluma_webui_password,
    load_config,
    open_snowluma_webui_autologin,
    port_open,
    save_config,
    snowluma_list_qq_processes,
    write_snowluma_webui_auth,
)
from ui_theme import (
    bind_window_memory,
    button as _btn,
    font as _font,
    label as _label,
    mono as _mono,
    page_header,
    panel as _panel_frame,
    place_window,
    section_title,
    status_banner,
    step_bar,
    style_window as _style_window,
)


def _bring_front(win: tk.Misc) -> None:
    """把窗口拉到前台（修复 withdraw/pythonw 导致「没反应」）。"""
    try:
        win.deiconify()
        win.lift()
        win.attributes("-topmost", True)
        win.after(200, lambda: win.attributes("-topmost", False))
        win.focus_force()
    except Exception:
        pass


def _clear_master(master: tk.Tk) -> None:
    """清掉主窗口上的上一页控件，避免两页叠在一起。"""
    for w in list(master.winfo_children()):
        try:
            w.destroy()
        except Exception:
            pass


class Step1Dialog:
    """弹窗1：选链路 + 功能（画在主窗口上，保证一定看得见）。"""

    def __init__(self, master: tk.Tk) -> None:
        self.master = master
        self.result: dict | None = None
        self._done = False

        for w in master.winfo_children():
            w.destroy()

        master.title("QQ机器人盒子 · 选择")
        master.resizable(False, False)
        master.configure(bg=COLORS["bg"])
        _style_window(master)
        place_window(master, 540, 460, key="wizard")
        bind_window_memory(master, key="wizard")
        master.protocol("WM_DELETE_WINDOW", self._cancel)
        _bring_front(master)

        cfg = load_config()
        box = tk.Frame(master, bg=COLORS["bg"])
        box.pack(fill="both", expand=True, padx=28, pady=22)
        step_bar(box, 1)
        page_header(box, "选择启动方式", "PROTOCOL + MODULES · 决定链路与功能")

        shell = tk.Frame(
            box, bg=COLORS["panel"], highlightbackground=COLORS["border"], highlightthickness=1
        )
        shell.pack(fill="both", expand=True, pady=(8, 14))
        inner = tk.Frame(shell, bg=COLORS["panel"])
        inner.pack(fill="both", expand=True, padx=18, pady=16)

        section_title(inner, "启动链路").pack(anchor="w")
        self.protocol_var = tk.StringVar(value=str(cfg.get("protocol") or "snowluma"))
        for val, text, hint in (
            ("snowluma", "SnowLuma", "推荐 · 本机协议网关"),
            ("napcat", "NapCat", "备选"),
        ):
            row = tk.Frame(inner, bg=COLORS["panel2"], highlightbackground=COLORS["border"], highlightthickness=1)
            row.pack(fill="x", pady=5)
            tk.Radiobutton(
                row,
                text=f"  {text}",
                value=val,
                variable=self.protocol_var,
                font=_font(11, bold=True),
                fg=COLORS["text"],
                bg=COLORS["panel2"],
                activebackground=COLORS["panel2"],
                selectcolor=COLORS["panel"],
                highlightthickness=0,
                anchor="w",
            ).pack(side="left", padx=(8, 0), pady=8)
            _label(row, hint, size=9, muted=True).pack(side="right", padx=12)

        section_title(inner, "需要的功能").pack(anchor="w", pady=(14, 0))
        feats = cfg.get("features") or {}
        self.jm_var = tk.BooleanVar(value=bool(feats.get("jm", True)))
        self.ww_var = tk.BooleanVar(value=bool(feats.get("ww", True)))
        feat_row = tk.Frame(inner, bg=COLORS["panel"])
        feat_row.pack(fill="x", pady=(6, 0))
        for var, text in ((self.jm_var, "JM 禁漫"), (self.ww_var, "鸣潮")):
            chip = tk.Frame(
                feat_row, bg=COLORS["panel2"], highlightbackground=COLORS["border"], highlightthickness=1
            )
            chip.pack(side="left", padx=(0, 10))
            tk.Checkbutton(
                chip,
                text=f"  {text}  ",
                variable=var,
                font=_font(10, bold=True),
                fg=COLORS["text"],
                bg=COLORS["panel2"],
                activebackground=COLORS["panel2"],
                selectcolor=COLORS["panel"],
                highlightthickness=0,
                padx=8,
                pady=8,
            ).pack()

        actions = tk.Frame(box, bg=COLORS["bg"])
        actions.pack(fill="x")
        _btn(actions, "取消", self._cancel, ghost=True).pack(side="left")
        _btn(actions, "下一步", self._next, accent=True).pack(side="right")

        master.bind("<Return>", lambda _e: self._next())
        master.wait_variable(self._wait_var())

    def _wait_var(self) -> tk.BooleanVar:
        if not hasattr(self, "_waiter"):
            self._waiter = tk.BooleanVar(master=self.master, value=False)
        return self._waiter

    def _finish(self) -> None:
        self._done = True
        self._wait_var().set(True)

    def _cancel(self) -> None:
        self.result = None
        self._finish()

    def _next(self) -> None:
        proto = str(self.protocol_var.get() or "snowluma").strip().lower()
        if proto not in ("snowluma", "napcat"):
            proto = "snowluma"
        jm = bool(self.jm_var.get())
        ww = bool(self.ww_var.get())
        if not jm and not ww:
            messagebox.showwarning("功能", "请至少勾选 JM 或 鸣潮。", parent=self.master)
            return
        self.result = {"protocol": proto, "jm": jm, "ww": ww}
        self._finish()


class PrepareDialog(tk.Toplevel):
    """按选择下载/生成配置（带实时日志与进度条）。"""

    def __init__(self, master: tk.Tk, choice: dict) -> None:
        super().__init__(master)
        self.choice = choice
        self.ok = False
        self.title("QQ机器人盒子 · 准备中")
        self.resizable(False, False)
        self.configure(bg=COLORS["bg"])
        # 主窗口此时已 withdraw，不要 transient，否则本窗可能一起被藏
        self.grab_set()
        _style_window(self)
        # 跟主窗口同位置；首次无记忆时居中
        place_window(self, 560, 440, key="wizard")
        bind_window_memory(self, key="wizard")
        self.protocol("WM_DELETE_WINDOW", lambda: None)
        _bring_front(self)

        box = tk.Frame(self, bg=COLORS["bg"])
        box.pack(fill="both", expand=True, padx=28, pady=24)
        page_header(box, "正在准备环境", "首次会联网下载，下方会滚动显示进度")
        self.status = tk.StringVar(value="正在启动准备任务…")
        status_banner(box, self.status, kind="ok").pack(fill="x", pady=(0, 8))

        from tkinter import ttk

        self.bar = ttk.Progressbar(box, mode="indeterminate", length=480)
        self.bar.pack(fill="x", pady=(0, 10))
        try:
            self.bar.start(12)
        except Exception:
            pass

        self.log = tk.Text(
            box,
            height=12,
            wrap="word",
            bg=COLORS["panel"],
            fg=COLORS["text"],
            insertbackground=COLORS["text"],
            font=_mono(9),
            relief="flat",
            highlightbackground=COLORS["border"],
            highlightthickness=1,
            padx=10,
            pady=10,
        )
        self.log.pack(fill="both", expand=True)
        self._cmd_alive = False
        self._cmd_t0 = 0.0
        self._cmd_title = ""
        self._append("准备开始：请保持网络畅通，下载过程可能需要几分钟…")
        self.after(80, self._start)
        self.wait_window(self)

    def _append(self, line: str) -> None:
        self.log.insert("end", line + "\n")
        self.log.see("end")

    def _set(self, text: str, *, log: bool = True) -> None:
        self.status.set(text)
        if log:
            self._append(text)

    def _start(self) -> None:
        threading.Thread(target=self._worker, daemon=True).start()

    def _worker(self) -> None:
        try:
            self._run_prepare()
            self.ok = True
            self.after(0, self._finish_ok)
        except Exception as e:
            self.after(0, lambda: self._fail(str(e)))

    def _finish_ok(self) -> None:
        try:
            self.bar.stop()
        except Exception:
            pass
        self.destroy()

    def _fail(self, err: str) -> None:
        try:
            self.bar.stop()
        except Exception:
            pass
        self._set(f"失败：{err}")
        messagebox.showerror("准备失败", err, parent=self)
        self.ok = False
        self.destroy()

    def _heartbeat(self) -> None:
        """下载长时间无输出时，状态栏仍显示「还在跑」。"""
        if not self._cmd_alive:
            return
        try:
            import time

            elapsed = max(0, int(time.time() - self._cmd_t0))
            title = self._cmd_title or "准备中"
            self.status.set(f"{title}（已等待 {elapsed}s，请稍候）")
        except Exception:
            pass
        self.after(1000, self._heartbeat)

    def _run_cmd(self, args: list[str], *, cwd: Path | None = None, title: str = "") -> int:
        """跑子进程并把 stdout/stderr 实时刷到日志。"""
        import time

        if title:
            self.after(0, lambda t=title: self._set(t))
        flags = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"
        env["GIT_TERMINAL_PROMPT"] = "0"
        # PowerShell 管道下 Write-Host 容易丢；统一走 -File，脚本已改为 Write-Output
        proc = subprocess.Popen(
            args,
            cwd=str(cwd) if cwd else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=env,
            creationflags=flags,
        )
        self._cmd_alive = True
        self._cmd_t0 = time.time()
        self._cmd_title = title or "执行中"
        self.after(0, self._heartbeat)
        assert proc.stdout is not None
        try:
            for raw in proc.stdout:
                line = raw.rstrip("\r\n")
                if not line:
                    continue
                short = line if len(line) <= 72 else (line[:69] + "…")
                self.after(0, lambda L=line, S=short: (self._append(L), self.status.set(S)))
            return int(proc.wait())
        finally:
            self._cmd_alive = False

    def _run_prepare(self) -> None:
        choice = self.choice
        proto = choice["protocol"]
        ww = choice["ww"]

        def ui(msg: str) -> None:
            self.after(0, lambda m=msg: self._set(m))

        ui("① 写入 manager/config.json …")
        apply_choice_fast(choice)

        env_prod = ROOT / "bot" / ".env.prod"
        env_ex = ROOT / "bot" / ".env.example"
        if not env_prod.exists() and env_ex.exists():
            ui("② 生成 bot/.env.prod …")
            env_prod.write_text(env_ex.read_text(encoding="utf-8"), encoding="utf-8")

        sec = ROOT / "manager" / "secrets.json"
        sec_ex = ROOT / "manager" / "secrets.example.json"
        if not sec.exists() and sec_ex.exists():
            ui("② 生成 manager/secrets.json 模板 …")
            sec.write_text(sec_ex.read_text(encoding="utf-8"), encoding="utf-8")

        # 缺依赖时走 setup_deps（含 SnowLuma / 鸣潮），实时刷日志
        cfg = load_config()
        need_setup = False
        if proto == "snowluma":
            home0 = Path(str((cfg.get("snowluma") or {}).get("homeDir") or r"D:\SnowLuma"))
            if not home0.exists():
                need_setup = True
        if ww:
            core0 = ROOT / "gsuid_core"
            if not ((core0 / "pyproject.toml").exists() or (core0 / ".git").exists()):
                need_setup = True
        bot_venv = ROOT / "bot" / ".venv" / "Scripts" / "python.exe"
        if not bot_venv.exists():
            need_setup = True

        setup_ps1 = ROOT / "scripts" / "setup_deps.ps1"
        if need_setup and setup_ps1.exists():
            ui("③ 正在安装/更新依赖（需联网，请耐心等待）…")
            code = self._run_cmd(
                [
                    "powershell",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(setup_ps1),
                ],
                cwd=ROOT,
                title="③ 下载依赖中（进度见下方日志）…",
            )
            if code != 0:
                raise RuntimeError(f"依赖安装失败（退出码 {code}），请看上方日志或检查网络/代理。")
            cfg = load_config()
        elif ww:
            ui("③ 检查早柚 gsuid_core（鸣潮需要）…")
            core = ROOT / "gsuid_core"
            ready = (core / "pyproject.toml").exists() or (core / ".git").exists()
            if not ready:
                ui("克隆 gsuid_core（首次较慢，需联网）…")
                if core.exists():
                    shutil.rmtree(core)
                code = self._run_cmd(
                    [
                        "git",
                        "clone",
                        "--progress",
                        "--depth",
                        "1",
                        "https://github.com/GenshinUID/gsuid_core.git",
                        str(core),
                    ],
                    title="克隆 gsuid_core…",
                )
                if code != 0:
                    raise RuntimeError("克隆 gsuid_core 失败")
                ui("uv sync gsuid_core …")
                code2 = self._run_cmd(["uv", "sync"], cwd=core, title="uv sync …")
                if code2 != 0:
                    raise RuntimeError("uv sync 失败")
            else:
                ui("gsuid_core 已就绪")
        else:
            ui("③ 未勾选鸣潮，跳过早柚")

        if not (ROOT / "bot" / ".venv" / "Scripts" / "python.exe").exists():
            ui("④ 创建 bot/.venv …")
            self._run_cmd(
                ["python", "-m", "venv", str(ROOT / "bot" / ".venv")],
                title="创建虚拟环境…",
            )
            pip = ROOT / "bot" / ".venv" / "Scripts" / "pip.exe"
            if pip.exists():
                self._run_cmd(
                    [str(pip), "install", "-e", str(ROOT / "bot")],
                    title="安装 bot 包…",
                )

        cfg = load_config()
        if proto == "snowluma":
            ui("⑤ 检查 SnowLuma，并预写已有账号的反向 WS …")
            home = Path(str((cfg.get("snowluma") or {}).get("homeDir") or r"D:\SnowLuma"))
            if not home.exists():
                # 再试 LOCALAPPDATA
                alt = Path(os.environ.get("LOCALAPPDATA") or "") / "SnowLuma"
                if alt.exists():
                    home = alt
                    cfg.setdefault("snowluma", {})["homeDir"] = str(home)
                    save_config(cfg)
            if not home.exists():
                raise RuntimeError(
                    f"未找到 SnowLuma 目录：{home}\n"
                    "请重新运行安装包/scripts\\setup_deps.ps1，或在 config.json 填写 snowluma.homeDir"
                )
            n = ensure_snowluma_ws_for_home(home, nonebot_port=int(cfg["ports"]["nonebot"]))
            ui(f"SnowLuma 就绪（已处理 {n} 个 onebot 配置）")
        else:
            ui("⑤ 检查 NapCat 目录 …")
            napcat = ROOT / cfg["paths"]["napcat"]
            if not napcat.exists():
                raise RuntimeError(
                    "未找到 NapCat。请按 napcat/README.md 下载解压到项目 napcat 目录后再试。"
                )
            ui("NapCat 目录已找到")

        ui("✓ 准备完成，即将进入登录页…")


def ensure_snowluma_ws_for_home(home: Path, *, nonebot_port: int = 18080) -> int:
    """给 SnowLuma config 下已有 onebot_*.json 都写上反向 WS；返回处理文件数。"""
    conf_dir = home / "config"
    conf_dir.mkdir(parents=True, exist_ok=True)
    files = list(conf_dir.glob("onebot_*.json"))
    if not files:
        return 0
    for conf in files:
        ensure_snowluma_ws_client(conf, nonebot_port=nonebot_port)
    return len(files)


def _snowluma_access_token(cfg: dict) -> str:
    """从已有 onebot_*.json 里读 accessToken（若有）。"""
    home = Path(str((cfg.get("snowluma") or {}).get("homeDir") or r"D:\SnowLuma"))
    conf_dir = home / "config"
    if not conf_dir.exists():
        return ""
    for conf in conf_dir.glob("onebot_*.json"):
        try:
            data = json.loads(conf.read_text(encoding="utf-8"))
            nets = data.get("networks") or {}
            for key in ("httpServers", "wsServers"):
                for item in nets.get(key) or []:
                    if isinstance(item, dict) and str(item.get("accessToken") or "").strip():
                        return str(item.get("accessToken")).strip()
        except Exception:
            continue
    return ""


def detect_logged_in_qq(protocol: str, cfg: dict) -> str | None:
    """登录后从协议端读取当前 QQ 号。"""
    import urllib.error
    import urllib.request

    try:
        if protocol != "snowluma":
            return None
        port = int((cfg.get("snowluma") or {}).get("httpPort") or 3000)
        url = f"http://127.0.0.1:{port}/get_login_info"
        headers = {"Content-Type": "application/json"}
        token = _snowluma_access_token(cfg)
        if token:
            headers["Authorization"] = f"Bearer {token}"
        req = urllib.request.Request(url, data=b"{}", headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=3) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        if data.get("status") == "ok" or data.get("retcode") == 0:
            uid = (data.get("data") or {}).get("user_id")
            if uid is not None and str(uid).isdigit():
                return str(uid)
    except Exception:
        return None
    return None


def bind_bot_qq(qq: str, *, protocol: str) -> None:
    """把识别到的机器人 QQ 写入配置，并补 SnowLuma 反向 WS。"""
    cfg = load_config()
    cfg["bot_qq"] = qq
    save_config(cfg)
    if protocol == "snowluma":
        home = Path(str((cfg.get("snowluma") or {}).get("homeDir") or r"D:\SnowLuma"))
        conf = home / "config" / f"onebot_{qq}.json"
        ensure_snowluma_ws_client(conf, nonebot_port=int(cfg["ports"]["nonebot"]))


def protocol_check_port(protocol: str, cfg: dict | None = None) -> int:
    """协议端「可打开登录页」的探测端口（SnowLuma 登录前只有 WebUI，没有 3000）。"""
    cfg = cfg or load_config()
    if protocol == "snowluma":
        return int((cfg.get("snowluma") or {}).get("webuiPort") or 5099)
    return int(cfg["ports"]["napcat_webui"])


def protocol_is_up(protocol: str, cfg: dict | None = None) -> bool:
    """协议端是否已在跑（SnowLuma：WebUI 或 OneBot HTTP 任一开即可）。"""
    cfg = cfg or load_config()
    if protocol == "snowluma":
        sl = cfg.get("snowluma") or {}
        return port_open(int(sl.get("webuiPort") or 5099)) or port_open(
            int(sl.get("httpPort") or 3000)
        )
    return port_open(int(cfg["ports"]["napcat_webui"]))


def protocol_login_url(protocol: str, cfg: dict | None = None) -> str:
    cfg = cfg or load_config()
    if protocol == "snowluma":
        port = int((cfg.get("snowluma") or {}).get("webuiPort") or 5099)
        return f"http://127.0.0.1:{port}/"
    port = int(cfg["ports"]["napcat_webui"])
    token = ""
    try:
        webui = (ROOT / cfg["paths"]["napcat"] / "config" / "webui.json")
        if webui.exists():
            token = str(json.loads(webui.read_text(encoding="utf-8")).get("token") or "").strip()
    except Exception:
        token = ""
    url = f"http://127.0.0.1:{port}/webui"
    return f"{url}?token={token}" if token else url


def start_protocol_silent(protocol: str) -> tuple[bool, str]:
    """
    无黑窗启动协议端。已在运行则直接成功（勿重复拉起，否则会抢端口）。
    @returns (ok, message)
    """
    cfg = load_config()
    name = "SnowLuma" if protocol == "snowluma" else "NapCat"
    if protocol_is_up(protocol, cfg):
        return True, f"{name} 已在运行"
    flags = 0
    if hasattr(subprocess, "CREATE_NO_WINDOW"):
        flags = subprocess.CREATE_NO_WINDOW
    try:
        if protocol == "snowluma":
            sl = cfg.get("snowluma") or {}
            home = Path(str(sl.get("homeDir") or r"D:\SnowLuma"))
            bat = home / str(sl.get("launcher") or "launcher.bat")
            # 启动器托管 WebUI 密码，打开登录页时可自动带 token
            pwd = ensure_snowluma_webui_password()
            write_snowluma_webui_auth(home, pwd)
            env = os.environ.copy()
            env["SNOWLUMA_WEBUI_BOOTSTRAP_PASSWORD"] = pwd
            # 优先无窗直接跑 node，避免 launcher.bat 弹黑窗
            node = home / "node.exe"
            index = home / "index.mjs"
            if node.exists() and index.exists():
                subprocess.Popen(
                    [str(node), str(index)],
                    cwd=str(home),
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=flags,
                    env=env,
                )
            elif bat.exists():
                subprocess.Popen(
                    ["cmd.exe", "/c", str(bat)],
                    cwd=str(home),
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=flags,
                    env=env,
                )
            else:
                return False, f"找不到 SnowLuma：{home}"
        else:
            napcat_dir = ROOT / cfg["paths"]["napcat"]
            bat = napcat_dir / cfg.get("napcat_launcher", "launcher-user.bat")
            if not bat.exists():
                bat = napcat_dir / "launcher.bat"
            if not bat.exists():
                return False, f"找不到 NapCat 启动脚本：{napcat_dir}"
            subprocess.Popen(
                ["cmd.exe", "/c", str(bat)],
                cwd=str(napcat_dir),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=flags,
            )
        return True, f"已静默启动 {name}"
    except Exception as e:
        return False, f"启动失败：{e}"


def ensure_snowluma_ws_client(conf_path: Path, *, nonebot_port: int = 18080) -> None:
    """确保 SnowLuma onebot 配置里有指向 NoneBot 的 wsClients。"""
    conf_path.parent.mkdir(parents=True, exist_ok=True)
    data: dict
    if conf_path.exists():
        data = json.loads(conf_path.read_text(encoding="utf-8"))
    else:
        data = {
            "mode": "snapshot",
            "networks": {
                "httpServers": [
                    {
                        "name": "http-default",
                        "accessToken": "",
                        "messageFormat": "array",
                        "reportSelfMessage": False,
                        "host": "127.0.0.1",
                        "port": 3000,
                        "path": "/",
                        "enableWebSocket": False,
                    }
                ],
                "httpClients": [],
                "wsServers": [
                    {
                        "name": "ws-default",
                        "accessToken": "",
                        "messageFormat": "array",
                        "reportSelfMessage": False,
                        "host": "127.0.0.1",
                        "port": 3001,
                        "path": "/",
                        "role": "Universal",
                    }
                ],
                "wsClients": [],
            },
        }
    networks = data.setdefault("networks", {})
    clients = networks.setdefault("wsClients", [])
    url = f"ws://127.0.0.1:{nonebot_port}/onebot/v11/ws"
    found = False
    for c in clients:
        if not isinstance(c, dict):
            continue
        if str(c.get("url") or "") == url or str(c.get("name") or "") == "nonebot-jm":
            c["enabled"] = True
            c["url"] = url
            c["name"] = c.get("name") or "nonebot-jm"
            c.setdefault("role", "Universal")
            c.setdefault("reconnectIntervalMs", 5000)
            found = True
            break
    if not found:
        clients.append(
            {
                "name": "nonebot-jm",
                "enabled": True,
                "url": url,
                "role": "Universal",
                "reconnectIntervalMs": 5000,
            }
        )
    conf_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class Step2LoginDialog:
    """弹窗2：画在主窗口上（替换第1页），协议端已在上一步静默启动；失败才给重试。"""

    def __init__(self, master: tk.Tk, choice: dict) -> None:
        self.master = master
        self.choice = choice
        self.ok = False
        self.detected_qq: str | None = None
        self._alive = True
        self._account_sig = ""
        self._accounts: list[dict] = []

        _clear_master(master)
        master.title("QQ机器人盒子 · 登录")
        master.resizable(False, False)
        master.configure(bg=COLORS["bg"])
        _style_window(master)
        place_window(master, 560, 520, key="wizard")
        bind_window_memory(master, key="wizard")
        master.protocol("WM_DELETE_WINDOW", self._cancel)
        _bring_front(master)

        proto = choice["protocol"]
        self.proto_name = "SnowLuma" if proto == "snowluma" else "NapCat"
        self.check_port = protocol_check_port(proto)
        self.login_url = protocol_login_url(proto)
        self.is_snowluma = proto == "snowluma"
        cfg = load_config()
        default_uin = str(choice.get("bot_qq") or cfg.get("bot_qq") or "").strip()
        self.selected_uin = tk.StringVar(value=default_uin)

        box = tk.Frame(master, bg=COLORS["bg"])
        box.pack(fill="both", expand=True, padx=28, pady=22)
        step_bar(box, 2)
        tip = (
            f"{self.proto_name} 已在后台启动。先选要加载的 QQ，再打开登录页。"
            if self.is_snowluma
            else f"{self.proto_name} 已在后台启动。就绪后打开登录页扫码/登录。"
        )
        page_header(box, "登录机器人 QQ", tip if tip else "AUTH · LOAD QQ")

        self.status = tk.StringVar(value="正在等待协议端就绪…")
        self.status_lbl = status_banner(box, self.status, kind="warn")
        self.status_lbl.pack(fill="x", pady=(4, 12))

        if self.is_snowluma:
            head = tk.Frame(box, bg=COLORS["bg"])
            head.pack(fill="x")
            section_title(head, "选择要加载的 QQ").pack(side="left")
            self.btn_refresh = _btn(head, "刷新列表", self._refresh_accounts, small=True)
            self.btn_refresh.pack(side="right")

            panel = tk.Frame(
                box,
                bg=COLORS["panel"],
                highlightbackground=COLORS["border"],
                highlightthickness=1,
            )
            panel.pack(fill="both", expand=True, pady=(8, 12))
            self.account_list = tk.Frame(panel, bg=COLORS["panel"])
            self.account_list.pack(fill="both", expand=True, padx=14, pady=12)
            self.account_hint = tk.StringVar(value="等待协议端就绪后扫描本机 QQ…")
            tk.Label(
                self.account_list,
                textvariable=self.account_hint,
                font=_font(10),
                fg=COLORS["muted"],
                bg=COLORS["panel"],
                anchor="w",
                justify="left",
                wraplength=460,
            ).pack(anchor="w")

        row = tk.Frame(box, bg=COLORS["bg"])
        row.pack(fill="x")
        self.btn_login = _btn(row, "打开登录页", self._open_login, accent=True)
        self.btn_login.pack(side="left")
        self.btn_login.configure(state="disabled")
        self.btn_retry = _btn(row, "重试启动", self._retry_start, accent=False)
        # 默认隐藏，失败才显示
        self._retry_visible = False

        bottom = tk.Frame(box, bg=COLORS["bg"])
        bottom.pack(fill="x", side="bottom", pady=(14, 0))
        _btn(bottom, "返回", self._cancel, ghost=True).pack(side="left")
        _btn(bottom, "我已登录，进入控制台", self._finish, accent=True).pack(side="right")

        start_info = choice.get("_protocol_start") or {}
        if start_info.get("ok") is False:
            self._set_status(str(start_info.get("msg") or "协议端启动失败"), "bad")
            self._show_retry()
        elif not port_open(self.check_port):
            # 上一步已触发启动，这里只等；超时后给重试
            master.after(12000, self._maybe_fail_waiting)

        master.after(400, self._poll)
        master.wait_variable(self._wait_var())

    def _wait_var(self) -> tk.BooleanVar:
        if not hasattr(self, "_waiter"):
            self._waiter = tk.BooleanVar(master=self.master, value=False)
        return self._waiter

    def _done(self) -> None:
        self._alive = False
        self._wait_var().set(True)

    def _show_retry(self) -> None:
        if self._retry_visible:
            return
        self._retry_visible = True
        self.btn_retry.pack(side="left", padx=(10, 0))

    def _hide_retry(self) -> None:
        if not self._retry_visible:
            return
        self._retry_visible = False
        self.btn_retry.pack_forget()

    def _set_status(self, text: str, kind: str = "warn") -> None:
        self.status.set(text)
        fg = {
            "ok": COLORS["ok"],
            "bad": COLORS["bad"],
            "warn": COLORS["warn"],
            "muted": COLORS["muted"],
        }.get(kind, COLORS["warn"])
        try:
            self.status_lbl.configure(fg=fg)
        except Exception:
            pass

    def _set_login_enabled(self, enabled: bool) -> None:
        try:
            self.btn_login.configure(state="normal" if enabled else "disabled")
            if enabled:
                self.btn_login.configure(bg=COLORS["accent"], fg=COLORS["accent_ink"])
                self._hide_retry()
            else:
                self.btn_login.configure(bg=COLORS["btn"], fg=COLORS["muted"])
        except Exception:
            pass

    def _maybe_fail_waiting(self) -> None:
        if not self._alive:
            return
        if not port_open(self.check_port):
            self._set_status(f"{self.proto_name} 仍未就绪，可点「重试启动」", "bad")
            self._show_retry()

    def _refresh_accounts(self) -> None:
        if not self.is_snowluma or not self._alive:
            return
        if not port_open(self.check_port):
            self.account_hint.set("协议端未就绪，稍后再刷新")
            return
        cfg = load_config()
        port = int((cfg.get("snowluma") or {}).get("webuiPort") or 5099)
        try:
            pwd = ensure_snowluma_webui_password()
            accounts = snowluma_list_qq_processes(port, pwd)
        except Exception as e:
            self.account_hint.set(f"扫描失败：{e}")
            return
        self._render_accounts(accounts)

    def _render_accounts(self, accounts: list[dict]) -> None:
        sig = "|".join(
            f"{a.get('uin')}:{a.get('pid')}:{a.get('status')}:{a.get('injected')}"
            for a in accounts
        )
        if sig == self._account_sig and self._accounts:
            return
        self._account_sig = sig
        self._accounts = accounts

        for w in self.account_list.winfo_children():
            w.destroy()

        if not accounts:
            self.account_hint = tk.StringVar(value="未检测到本机 QQ。请先登录机器人 QQ，再点「刷新列表」。")
            tk.Label(
                self.account_list,
                textvariable=self.account_hint,
                font=_font(10),
                fg=COLORS["muted"],
                bg=COLORS["panel"],
                anchor="w",
                justify="left",
                wraplength=460,
            ).pack(anchor="w")
            return

        cur = self.selected_uin.get().strip()
        uins = [str(a.get("uin") or "") for a in accounts if a.get("uin")]
        if cur not in uins:
            prefer = str(load_config().get("bot_qq") or "").strip()
            self.selected_uin.set(prefer if prefer in uins else (uins[0] if uins else ""))

        for a in accounts:
            uin = str(a.get("uin") or "")
            value = uin or f"pid:{a.get('pid')}"
            text = str(a.get("label") or value)
            row = tk.Frame(
                self.account_list,
                bg=COLORS["panel2"],
                highlightbackground=COLORS["border"],
                highlightthickness=1,
            )
            row.pack(fill="x", pady=4)
            tk.Radiobutton(
                row,
                text=f"  {text}",
                value=uin if uin else value,
                variable=self.selected_uin,
                font=_font(10, bold=True),
                fg=COLORS["text"],
                bg=COLORS["panel2"],
                activebackground=COLORS["panel2"],
                selectcolor=COLORS["panel"],
                highlightthickness=0,
                anchor="w",
            ).pack(fill="x", padx=6, pady=6)

    def _open_login(self) -> None:
        if not port_open(self.check_port):
            self._set_status(f"{self.proto_name} 未就绪", "bad")
            self._show_retry()
            return
        if self.choice["protocol"] == "snowluma":
            uin = self.selected_uin.get().strip()
            if not uin or uin.startswith("pid:"):
                messagebox.showwarning(
                    "选择账号",
                    "请先在列表里选中要加载的 QQ 账号。\n若列表为空，请先打开该 QQ 再点「刷新列表」。",
                    parent=self.master,
                )
                return
            cfg = load_config()
            sl = cfg.get("snowluma") or {}
            home = Path(str(sl.get("homeDir") or r"D:\SnowLuma"))
            port = int(sl.get("webuiPort") or 5099)
            self.choice["bot_qq"] = uin
            self.detected_qq = uin
            ok, msg = open_snowluma_webui_autologin(
                home=home,
                webui_port=port,
                start_fn=lambda: start_protocol_silent("snowluma"),
                prefer_uin=uin,
            )
            self._set_status(msg, "ok" if ok else "warn")
            self._refresh_accounts()
            if not ok:
                self._show_retry()
            return
        webbrowser.open(self.login_url)

    def _retry_start(self) -> None:
        ok, msg = start_protocol_silent(self.choice["protocol"])
        self._set_status(msg if ok else f"重试失败：{msg}", "ok" if ok else "bad")
        if ok and port_open(self.check_port):
            self._set_login_enabled(True)
            self._set_status(f"{self.proto_name} 已就绪，请选择 QQ 后打开登录页", "ok")
            if self.is_snowluma:
                self._refresh_accounts()
        elif not ok:
            self._show_retry()

    def _poll(self) -> None:
        if not self._alive:
            return
        if port_open(self.check_port):
            self._set_login_enabled(True)
            if self.is_snowluma:
                self._refresh_accounts()
                sel = self.selected_uin.get().strip()
                if sel and not sel.startswith("pid:"):
                    self._set_status(f"{self.proto_name} 已就绪。已选 QQ：{sel}", "ok")
                else:
                    self._set_status(f"{self.proto_name} 已就绪，请选择要加载的 QQ", "ok")
            else:
                qq = detect_logged_in_qq(self.choice["protocol"], load_config())
                if qq:
                    self.detected_qq = qq
                    self._set_status(f"已登录，识别到机器人 QQ：{qq}", "ok")
                else:
                    self._set_status(f"{self.proto_name} 已就绪，请打开登录页", "ok")
        else:
            self._set_login_enabled(False)
            if not self._retry_visible:
                self._set_status(f"正在等待 {self.proto_name} 启动…", "warn")
        self.master.after(2000, self._poll)

    def _cancel(self) -> None:
        self.ok = False
        self._done()

    def _finish(self) -> None:
        if not port_open(self.check_port):
            if not messagebox.askyesno(
                "尚未检测到在线",
                f"端口 :{self.check_port} 似乎未开。仍要进入控制台吗？",
                parent=self.master,
            ):
                return
        qq = self.detected_qq or detect_logged_in_qq(self.choice["protocol"], load_config())
        if qq:
            try:
                bind_bot_qq(qq, protocol=self.choice["protocol"])
                self.choice["bot_qq"] = qq
            except Exception as e:
                messagebox.showerror("写入配置失败", str(e), parent=self.master)
                return
        else:
            if self.choice["protocol"] == "snowluma":
                if not messagebox.askyesno(
                    "未识别到 QQ",
                    f"还没读到已登录的 QQ 号。确认已在 {self.proto_name} 登录？\n仍要进入控制台吗？",
                    parent=self.master,
                ):
                    return
            self.choice["bot_qq"] = str((load_config().get("bot_qq") or "")).strip()
        self.ok = True
        self._done()


def deps_ready(choice: dict) -> bool:
    """本机依赖是否已齐（齐则跳过慢速准备窗）。"""
    cfg = load_config()
    if choice.get("ww"):
        core = ROOT / "gsuid_core"
        if not ((core / "pyproject.toml").exists() or (core / ".git").exists()):
            return False
    bot_venv = ROOT / "bot" / ".venv" / "Scripts" / "python.exe"
    if not bot_venv.exists():
        return False
    if choice.get("protocol") == "snowluma":
        home = Path(str((cfg.get("snowluma") or {}).get("homeDir") or r"D:\SnowLuma"))
        if not home.exists():
            return False
    else:
        napcat = ROOT / cfg["paths"]["napcat"]
        if not napcat.exists():
            return False
    return True


def apply_choice_fast(choice: dict) -> None:
    """只写链路/功能配置（秒级）；QQ 号等登录后再绑定；并静默拉起协议端。"""
    proto = choice["protocol"]
    jm = choice["jm"]
    ww = choice["ww"]
    cfg = load_config()
    cfg["protocol"] = proto
    cfg["features"] = {"jm": jm, "ww": ww}
    cfg["auto_start_on_open"] = False
    save_config(cfg)
    if proto == "snowluma":
        home = Path(str((cfg.get("snowluma") or {}).get("homeDir") or r"D:\SnowLuma"))
        if home.exists():
            ensure_snowluma_ws_for_home(home, nonebot_port=int(cfg["ports"]["nonebot"]))
    ok, msg = start_protocol_silent(proto)
    choice["_protocol_start"] = {"ok": ok, "msg": msg}


def run_wizard(master: tk.Tk) -> dict | None:
    """
    跑完向导。成功返回 choice 字典；取消返回 None。
    """
    step1 = Step1Dialog(master)
    if not step1.result:
        return None
    choice = step1.result
    # 第1页画在主窗口上：下一步后立刻清掉，避免和第2页叠在一起
    _clear_master(master)
    if deps_ready(choice):
        try:
            apply_choice_fast(choice)
        except Exception as e:
            messagebox.showerror("配置失败", str(e), parent=master)
            return None
    else:
        # 准备窗是独立弹窗：先藏主窗口，避免空壳第1页还在
        try:
            master.withdraw()
        except Exception:
            pass
        prep = PrepareDialog(master, choice)
        if not prep.ok:
            return None
        try:
            master.deiconify()
        except Exception:
            pass
    step2 = Step2LoginDialog(master, choice)
    if not step2.ok:
        return None
    return choice
