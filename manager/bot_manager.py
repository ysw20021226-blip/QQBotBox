"""
QQ 机器人启动器 / 控制台。

支持选择协议链路（SnowLuma / NapCat）、勾选功能（JM / 鸣潮），
一键启动对应服务并监控状态。
"""

from __future__ import annotations

import hashlib
import json
import os
import queue
import re
import secrets as pysecrets
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
import urllib.error
import urllib.request
import webbrowser
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, ttk

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = Path(__file__).resolve().parent / "config.json"
SECRETS_PATH = Path(__file__).resolve().parent / "secrets.json"
LOG_DIR = Path(__file__).resolve().parent / "logs"
SWITCHES_PATH = ROOT / "bot" / "data" / "service_switches.json"

# 拉不到账号群列表时的兜底（正常走 OneBot get_group_list；勿写死本机群号）。
GROUP_SWITCH_LABELS: dict[str, str] = {}
GROUP_SWITCH_DEFAULTS: dict[str, bool] = {}

from ui_theme import (
    COLORS,
    button as theme_button,
    bind_window_memory,
    center_window,
    place_window,
    font as theme_font,
    mono as theme_mono,
    panel as theme_panel,
    style_window,
)


def load_config() -> dict:
    """读取配置。"""
    with CONFIG_PATH.open(encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        return {}
    data.setdefault("protocol", "snowluma")
    feats = data.get("features")
    if not isinstance(feats, dict):
        feats = {}
    feats.setdefault("jm", True)
    feats.setdefault("ww", True)
    data["features"] = feats
    data.setdefault("auto_start_on_open", False)
    data.setdefault(
        "snowluma",
        {
            "homeDir": r"D:\SnowLuma",
            "launcher": "launcher.bat",
            "webuiPort": 5099,
            "httpPort": 3000,
            "wsPort": 3001,
        },
    )
    return data


def save_config(cfg: dict) -> None:
    """写回 manager/config.json。"""
    CONFIG_PATH.write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def load_secrets() -> dict:
    """
    读取本机密钥（QQ 密码等），文件不存在则空字典。

    仅放本机 manager/secrets.json，勿提交仓库。
    """
    if not SECRETS_PATH.exists():
        return {}
    try:
        data = json.loads(SECRETS_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_secrets(data: dict) -> None:
    """写回 manager/secrets.json（本机专用，勿提交）。"""
    SECRETS_PATH.parent.mkdir(parents=True, exist_ok=True)
    SECRETS_PATH.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _snowluma_password_ok(password: str) -> bool:
    """SnowLuma WebUI 密码强度规则（与官方一致）。"""
    if len(password) < 10 or " " in password:
        return False
    if not re.search(r"[a-z]", password):
        return False
    if not re.search(r"[A-Z]", password):
        return False
    if not re.search(r"[^A-Za-z0-9\s]", password):
        return False
    return True


def ensure_snowluma_webui_password() -> str:
    """
    启动器托管的 SnowLuma WebUI 密码：存在 secrets 且合格则复用，否则自动生成并写入。
    别人换机也会各自生成一份，打开登录页时可自动带 token 进入。
    """
    data = load_secrets()
    pwd = str(data.get("snowluma_webui_password") or "").strip()
    if _snowluma_password_ok(pwd):
        return pwd
    pwd = f"Aa!{pysecrets.token_hex(6)}"
    data["snowluma_webui_password"] = pwd
    save_secrets(data)
    return pwd


def write_snowluma_webui_auth(home: Path, password: str) -> None:
    """把托管密码写入 SnowLuma config/webui.json（scrypt，与官方一致）。"""
    conf = home / "config" / "webui.json"
    conf.parent.mkdir(parents=True, exist_ok=True)
    generated_at = None
    if conf.exists():
        try:
            old = json.loads(conf.read_text(encoding="utf-8"))
            generated_at = old.get("generatedAt")
        except Exception:
            pass
    salt = os.urandom(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=16384,
        r=8,
        p=1,
        dklen=64,
    )
    now = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
    payload = {
        "passwordHash": digest.hex(),
        "passwordSalt": salt.hex(),
        "mustChangePassword": False,
        "generatedAt": generated_at or now,
        "updatedAt": now,
    }
    conf.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def snowluma_api_login(port: int, password: str, *, timeout: float = 5.0) -> str | None:
    """POST /api/login，成功返回 session token。"""
    body = json.dumps({"password": password}).encode("utf-8")
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/login",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if data.get("success") and data.get("token"):
            return str(data["token"])
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError, ValueError):
        return None
    return None


def kill_snowluma_processes(home: Path | None = None) -> None:
    """结束本机 SnowLuma 的 node 进程（用于改密后重启生效）。"""
    if sys.platform != "win32":
        return
    home = home or Path(r"D:\SnowLuma")
    home_s = str(home.resolve()).lower().replace("'", "''")
    cmd = (
        "Get-CimInstance Win32_Process -Filter \"Name='node.exe'\" | "
        "Where-Object { $_.ExecutablePath -and $_.ExecutablePath.ToLower().StartsWith('"
        + home_s
        + "') } | "
        "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
    )
    flags = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", cmd],
            capture_output=True,
            text=True,
            creationflags=flags,
        )
    except Exception:
        pass


def _copy_text_clipboard(text: str) -> bool:
    """Windows 剪贴板；失败则 False。"""
    if sys.platform != "win32":
        return False
    flags = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
    try:
        p = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value $input"],
            input=text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            creationflags=flags,
        )
        return p.returncode == 0
    except Exception:
        return False


def snowluma_api_json(
    port: int,
    session_token: str,
    method: str,
    path: str,
    body: dict | None = None,
    *,
    timeout: float = 12.0,
) -> dict | None:
    """带 Bearer 调 SnowLuma WebUI JSON API。"""
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=data,
        headers={
            "Authorization": f"Bearer {session_token}",
            "Content-Type": "application/json",
        },
        method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError, ValueError):
        return None


def snowluma_list_qq_processes(port: int, password: str) -> list[dict]:
    """
    列出本机可被 SnowLuma 看到的 QQ 进程（供向导选择）。
    每项含 uin/nickname/pid/status/injected/label。
    """
    session = snowluma_api_login(port, password)
    if not session:
        return []
    data = snowluma_api_json(port, session, "GET", "/api/processes")
    out: list[dict] = []
    for p in list((data or {}).get("list") or []):
        if not isinstance(p, dict):
            continue
        acc = p.get("account") if isinstance(p.get("account"), dict) else {}
        uin = str(acc.get("uin") or "").strip()
        live = str(p.get("uin") or "").strip()
        if live and live != "0":
            uin = live
        if uin in ("0",):
            uin = ""
        nick = str(acc.get("nickname") or "").strip()
        pid = int(p.get("pid") or 0)
        status = str(p.get("status") or "")
        injected = bool(p.get("injected"))
        if nick and uin:
            label = f"{nick}（{uin}）"
        elif uin:
            label = uin
        else:
            label = f"QQ 进程 PID {pid}"
        mark = ""
        if injected or status in ("online", "connecting"):
            mark = " · 已加载"
        elif status == "available":
            mark = " · 可加载"
        out.append(
            {
                "pid": pid,
                "uin": uin,
                "nickname": nick,
                "status": status,
                "injected": injected,
                "label": label + mark,
            }
        )
    return out


def snowluma_auto_load_accounts(
    port: int,
    password: str,
    *,
    prefer_uin: str | None = None,
    only_selected: bool = False,
) -> tuple[bool, str]:
    """
    自动「加载账号」：对可注入的 QQ.exe 调 POST /api/processes/:pid/load。
    only_selected=True 时必须指定 prefer_uin，只加载该账号。
    """
    session = snowluma_api_login(port, password)
    if not session:
        return False, "无法登录 WebUI API，跳过自动加载"
    data = snowluma_api_json(port, session, "GET", "/api/processes")
    procs = list((data or {}).get("list") or [])
    if not procs:
        return False, "未检测到本机 QQ 进程（请先打开 QQ）"

    prefer = str(prefer_uin or "").strip()
    if only_selected and not prefer:
        return False, "未选择要加载的 QQ 账号"

    def _uin_of(p: dict) -> str:
        acc = p.get("account") if isinstance(p.get("account"), dict) else {}
        live = str(p.get("uin") or "").strip()
        if live and live != "0":
            return live
        return str(acc.get("uin") or "").strip()

    already = [p for p in procs if p.get("injected") or p.get("status") in ("online", "connecting")]
    candidates = [
        p
        for p in procs
        if not p.get("injected") and str(p.get("status") or "") in ("available", "offline", "")
    ]

    if prefer:
        if any(_uin_of(p) == prefer for p in already):
            return True, f"QQ {prefer} 已在线，无需重复加载"
        preferred = [p for p in candidates if _uin_of(p) == prefer]
        if preferred:
            candidates = preferred
        elif only_selected:
            # 列表里完全没有该号
            if not any(_uin_of(p) == prefer for p in procs):
                return False, f"未找到 QQ {prefer} 的进程，请先在本机登录该号"
            return False, f"QQ {prefer} 当前不可加载，请到「进程注入」页查看"
        # 非 only_selected：找不到匹配则退回加载全部候选

    if only_selected:
        # 严格只加载选中账号
        candidates = [p for p in candidates if _uin_of(p) == prefer]

    if not candidates:
        if already and not only_selected:
            uins = ", ".join(_uin_of(p) or "?" for p in already)
            return True, f"账号已加载：{uins}"
        return False, "有 QQ 进程但当前不可加载，请到「进程注入」页手动点加载"

    loaded: list[str] = []
    errors: list[str] = []
    for p in candidates:
        pid = int(p.get("pid") or 0)
        if pid <= 0:
            continue
        res = snowluma_api_json(port, session, "POST", f"/api/processes/{pid}/load", {})
        label = _uin_of(p) or str(pid)
        if res and res.get("success"):
            loaded.append(label)
        else:
            errors.append(label)

    if loaded:
        msg = f"已自动加载：{', '.join(loaded)}"
        if errors:
            msg += f"；失败：{', '.join(errors)}"
        return True, msg
    return False, f"自动加载失败：{', '.join(errors) or '未知'}"


def open_snowluma_webui_autologin(
    *,
    home: Path,
    webui_port: int,
    start_fn=None,
    prefer_uin: str | None = None,
    open_processes: bool = True,
) -> tuple[bool, str]:
    """
    打开 SnowLuma：自动填密登录，并尽量自动加载 QQ 账号。

    注意：SnowLuma 前端的 ?token= 参数实际是「当作密码去调 /api/login」，
    不是 session token（和 NapCat 不同）。因此这里必须塞托管密码。
    """
    from urllib.parse import quote

    pwd = ensure_snowluma_webui_password()
    _copy_text_clipboard(pwd)

    # 先确认当前进程认这份密码；不认则改写配置并重启
    if port_open(webui_port):
        if not snowluma_api_login(webui_port, pwd):
            write_snowluma_webui_auth(home, pwd)
            kill_snowluma_processes(home)
            for _ in range(20):
                if not port_open(webui_port):
                    break
                time.sleep(0.2)
            time.sleep(0.3)
            if start_fn:
                start_fn()
            else:
                node = home / "node.exe"
                index = home / "index.mjs"
                flags = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
                env = os.environ.copy()
                env["SNOWLUMA_WEBUI_BOOTSTRAP_PASSWORD"] = pwd
                if node.exists() and index.exists():
                    subprocess.Popen(
                        [str(node), str(index)],
                        cwd=str(home),
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        creationflags=flags,
                        env=env,
                    )
            for _ in range(40):
                if port_open(webui_port):
                    break
                time.sleep(0.25)
            time.sleep(0.4)
            if not snowluma_api_login(webui_port, pwd):
                webbrowser.open(f"http://127.0.0.1:{webui_port}/")
                return False, "自动登录失败；密码已复制，粘贴后点进入（勿用浏览器旧密码）"
    else:
        write_snowluma_webui_auth(home, pwd)
        if start_fn:
            start_fn()
        for _ in range(40):
            if port_open(webui_port):
                break
            time.sleep(0.25)
        time.sleep(0.4)

    if prefer_uin is None:
        prefer_uin = str(load_config().get("bot_qq") or "").strip() or None

    load_ok, load_msg = snowluma_auto_load_accounts(
        webui_port,
        pwd,
        prefer_uin=prefer_uin,
        only_selected=bool(prefer_uin),
    )

    # 直接进「进程注入」页；?token= 仍是密码，前端会自动 login
    path = "/processes" if open_processes else "/"
    webbrowser.open(
        f"http://127.0.0.1:{webui_port}{path}?token={quote(pwd, safe='')}&_={int(time.time())}"
    )
    if load_ok:
        return True, f"已自动登录并打开进程页；{load_msg}"
    return True, f"已自动登录并打开进程页；{load_msg}"


def resolve_qq_password_md5(secrets: dict) -> str | None:
    """
    从 secrets 得到 QQ 密码 MD5（32 位小写）。

    优先 qq_password_md5；否则对 qq_password 做 md5。
    """
    raw_md5 = str(secrets.get("qq_password_md5") or "").strip().lower()
    if len(raw_md5) == 32 and all(c in "0123456789abcdef" for c in raw_md5):
        return raw_md5
    pwd = str(secrets.get("qq_password") or "")
    if not pwd:
        return None
    return hashlib.md5(pwd.encode("utf-8")).hexdigest()


def load_service_switches() -> dict:
    """读取服务开关。"""
    default = {
        "private": True,
        "groups": dict(GROUP_SWITCH_DEFAULTS),
        "always_on_users": [],
        "xp_privileged_users": [],
        "jm_roast_users": [],
    }
    if not SWITCHES_PATH.exists():
        return default
    try:
        data = json.loads(SWITCHES_PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return default
        groups = dict(default["groups"])
        groups.update({str(k): bool(v) for k, v in (data.get("groups") or {}).items()})
        return {
            "private": bool(data.get("private", True)),
            "groups": groups,
            "always_on_users": list(data.get("always_on_users") or []),
            "xp_privileged_users": list(data.get("xp_privileged_users") or []),
            "jm_roast_users": list(data.get("jm_roast_users") or []),
        }
    except Exception:
        return default


def save_service_switches(data: dict) -> None:
    """写入服务开关。"""
    SWITCHES_PATH.parent.mkdir(parents=True, exist_ok=True)
    SWITCHES_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def read_snowluma_http_access_token(home: Path, bot_qq: str) -> str | None:
    """读 SnowLuma onebot_{qq}.json 里 HTTP accessToken。"""
    qq = str(bot_qq or "").strip()
    if not qq:
        return None
    path = home / "config" / f"onebot_{qq}.json"
    if not path.exists():
        # 兜底：扫任意 onebot_*.json
        conf_dir = home / "config"
        if conf_dir.is_dir():
            for p in sorted(conf_dir.glob("onebot_*.json")):
                path = p
                break
        else:
            return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        servers = ((data.get("networks") or {}).get("httpServers") or [])
        for s in servers:
            if isinstance(s, dict):
                tok = str(s.get("accessToken") or "").strip()
                if tok:
                    return tok
    except Exception:
        return None
    return None


def _parse_group_list_payload(payload: object) -> list[tuple[str, str]]:
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return []
    out: list[tuple[str, str]] = []
    for g in rows:
        if not isinstance(g, dict):
            continue
        gid = str(g.get("group_id") or "").strip()
        if not gid:
            continue
        name = str(g.get("group_name") or g.get("group_remark") or gid).strip() or gid
        out.append((gid, name))
    out.sort(key=lambda x: x[1])
    return out


def fetch_bot_group_list(cfg: dict | None = None) -> list[tuple[str, str]] | None:
    """
    从已登录机器人拉群列表 [(群号, 群名), ...]。
    成功返回列表（可为空）；失败返回 None（不要当成「0 个群」去清本地开关）。
    """
    cfg = cfg or load_config()
    proto = str(cfg.get("protocol") or "snowluma").strip().lower()
    bot_qq = str(cfg.get("bot_qq") or "").strip()
    if proto != "snowluma":
        return None

    sl = cfg.get("snowluma") or {}
    home = Path(str(sl.get("homeDir") or r"D:\SnowLuma"))
    port = int(sl.get("httpPort") or 3000)
    if not port_open(port):
        return None

    tokens: list[str] = []
    primary = read_snowluma_http_access_token(home, bot_qq)
    if primary:
        tokens.append(primary)
    conf_dir = home / "config"
    if conf_dir.is_dir():
        for p in sorted(conf_dir.glob("onebot_*.json")):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                for s in (data.get("networks") or {}).get("httpServers") or []:
                    if isinstance(s, dict):
                        tok = str(s.get("accessToken") or "").strip()
                        if tok and tok not in tokens:
                            tokens.append(tok)
            except Exception:
                continue

    # no_cache：尽量避开退群后仍返回旧列表
    body = json.dumps({"no_cache": True}).encode("utf-8")
    for token in tokens:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/get_group_list",
            data=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=6.0) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            if isinstance(payload, dict) and payload.get("status") == "ok":
                return _parse_group_list_payload(payload)
        except Exception:
            continue
    return None


def port_open(port: int, host: str = "127.0.0.1") -> bool:
    """检测端口是否监听。"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.35)
        return s.connect_ex((host, port)) == 0


def ws_connected(port: int = 8080) -> bool:
    """检测某端口是否有 ESTABLISHED 连接（用 netstat，避免 PowerShell 卡 UI）。"""
    try:
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        r = subprocess.run(
            ["netstat", "-ano"],
            capture_output=True,
            text=True,
            timeout=2,
            creationflags=flags,
        )
        needle = f":{port} "
        for line in (r.stdout or "").splitlines():
            if "ESTABLISHED" not in line.upper():
                continue
            if needle in line or line.rstrip().endswith(f":{port}"):
                return True
        return False
    except Exception:
        return False


def _webui_password_hash(token: str) -> str:
    """NapCat WebUI：sha256(token + '.napcat')。"""
    return hashlib.sha256(f"{token}.napcat".encode("utf-8")).hexdigest()


def set_prevent_sleep(enabled: bool) -> None:
    """
    阻止 / 恢复系统休眠（不影响显示器关闭策略）。

    @param enabled True=请求系统保持清醒
    """
    if sys.platform != "win32":
        return
    try:
        import ctypes

        es_continuous = 0x80000000
        es_system_required = 0x00000001
        if enabled:
            ctypes.windll.kernel32.SetThreadExecutionState(es_continuous | es_system_required)
        else:
            ctypes.windll.kernel32.SetThreadExecutionState(es_continuous)
    except Exception:
        pass


class LogPipe(threading.Thread):
    """把子进程 stdout 读入队列，供界面展示。"""

    def __init__(self, proc: subprocess.Popen, name: str, q: queue.Queue):
        super().__init__(daemon=True)
        self.proc = proc
        self.name = name
        self.q = q

    def run(self) -> None:
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            text = line.rstrip("\r\n")
            if text:
                self.q.put((self.name, text))
        self.q.put((self.name, f"[进程已结束 exit={self.proc.poll()}]"))


class BotConsole(tk.Tk):
    """主窗口。"""

    def __init__(self) -> None:
        super().__init__()
        self.cfg = load_config()
        self.secrets = load_secrets()
        self.procs: dict[str, subprocess.Popen] = {}
        self.log_q: queue.Queue = queue.Queue()
        self._stopping = False
        self._busy_lock = threading.Lock()
        self._ws_down_since: float | None = None
        self._ws_auto_restart_cooldown_until: float = 0.0
        self._qq_login_ok: bool | None = None
        self._qq_login_error: str = ""
        self._webui_credential: str | None = None
        self._webui_token: str | None = None
        self._login_check_at: float = 0.0
        self._kick_alerted: bool = False
        self._relogin_cooldown_until: float = 0.0
        self._relogin_busy = False
        self._last_dedupe_at: float = 0.0

        LOG_DIR.mkdir(parents=True, exist_ok=True)

        self.title("QQ机器人盒子")
        self.minsize(880, 680)
        self.configure(bg=COLORS["bg"])
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        style_window(self)
        place_window(self, 1020, 800, key="console")
        bind_window_memory(self, key="console")

        if bool(self.cfg.get("prevent_sleep", True)):
            set_prevent_sleep(True)

        self._build_ui()
        self.after(200, self._poll_logs)
        self.after(800, self._tick_status)
        # 协议端稍后就绪时自动再刷一次群列表
        self.after(6000, self._refresh_groups_when_ready)
        if bool(self.cfg.get("auto_start_on_open", False)):
            self.after(500, self.start_all)

    def _refresh_groups_when_ready(self) -> None:
        """OneBot 起来后补刷群开关；已有实时列表则跳过。"""
        if self._stopping:
            return
        live = fetch_bot_group_list(self.cfg)
        if live is None:
            return
        # 与当前展示不一致才重建（含退群后变少）
        current = {
            k.split(":", 1)[1]
            for k in (self._switch_vars or {})
            if k.startswith("group:")
        }
        incoming = {gid for gid, _ in live}
        if current != incoming:
            self._rebuild_channel_switches()
            self.append_log("napcat", f"已同步账号群列表（{len(live)} 个）", "ok")

    def _protocol(self) -> str:
        """当前协议：snowluma | napcat。"""
        p = str(self.cfg.get("protocol") or "snowluma").strip().lower()
        return "napcat" if p == "napcat" else "snowluma"

    def _feat(self, name: str) -> bool:
        """功能开关。"""
        feats = self.cfg.get("features") or {}
        return bool(feats.get(name, True))

    def _snowluma_cfg(self) -> dict:
        """SnowLuma 配置段。"""
        raw = self.cfg.get("snowluma")
        return raw if isinstance(raw, dict) else {}

    def _build_ui(self) -> None:
        """构建界面。"""
        header = tk.Frame(self, bg=COLORS["bg"])
        header.pack(fill="x", padx=22, pady=(18, 8))
        accent = tk.Frame(header, bg=COLORS["accent"], width=4)
        accent.pack(side="left", fill="y", padx=(0, 12))
        titles = tk.Frame(header, bg=COLORS["bg"])
        titles.pack(side="left", fill="x", expand=True)
        tk.Label(
            titles,
            text=">> 控制台",
            font=theme_font(15, bold=True),
            fg=COLORS["accent"],
            bg=COLORS["bg"],
        ).pack(anchor="w")
        qq = str(self.cfg.get("bot_qq") or "").strip() or "未绑定"
        jm = "ON" if self._feat("jm") else "OFF"
        ww = "ON" if self._feat("ww") else "OFF"
        tk.Label(
            titles,
            text=f"// BOT {qq}  ·  JM={jm}  ·  WW={ww}",
            font=theme_font(9),
            fg=COLORS["muted"],
            bg=COLORS["bg"],
        ).pack(anchor="w", pady=(2, 0))
        right = tk.Frame(header, bg=COLORS["bg"])
        right.pack(side="right", anchor="n")
        self.time_lbl = tk.Label(
            right, text="", font=theme_mono(9), fg=COLORS["faint"], bg=COLORS["bg"]
        )
        self.time_lbl.pack(anchor="e")
        self._btn(right, "⚙ 设置", self._open_settings, small=True).pack(anchor="e", pady=(6, 0))

        # 服务状态：紧凑单行，不再用大卡片
        svc = tk.Frame(
            self, bg=COLORS["panel"], highlightbackground=COLORS["border"], highlightthickness=1
        )
        svc.pack(fill="x", padx=18, pady=(4, 8))
        svc_head = tk.Frame(svc, bg=COLORS["panel"])
        svc_head.pack(fill="x", padx=14, pady=(10, 4))
        tk.Frame(svc_head, bg=COLORS["accent"], width=3, height=14).pack(side="left", padx=(0, 8))
        tk.Label(
            svc_head,
            text="// SERVICES",
            font=theme_font(11, bold=True),
            fg=COLORS["accent"],
            bg=COLORS["panel"],
        ).pack(side="left")
        self._btn(svc_head, "登录页", self._open_login_ui, accent=True, small=True).pack(
            side="right"
        )

        rows = tk.Frame(svc, bg=COLORS["panel"])
        rows.pack(fill="x", padx=10, pady=(0, 10))
        self.status_vars: dict[str, tk.StringVar] = {}
        self.dot_labels: dict[str, tk.Label] = {}

        specs = [
            ("gsuid_core", "早柚/鸣潮", self.cfg["ports"]["gsuid_core"], True),
            ("nonebot", "NoneBot/JM", self.cfg["ports"]["nonebot"], True),
        ]
        for key, title, port, can_restart in specs:
            self._make_service_row(rows, key, title, port, can_restart)

        self._build_channel_switches()

        log_outer = tk.Frame(
            self, bg=COLORS["panel"], highlightbackground=COLORS["border"], highlightthickness=1
        )
        log_outer.pack(fill="both", expand=True, padx=18, pady=(0, 16))

        log_head = tk.Frame(log_outer, bg=COLORS["panel"])
        log_head.pack(fill="x", padx=14, pady=(12, 4))
        tk.Frame(log_head, bg=COLORS["accent"], width=3, height=14).pack(side="left", padx=(0, 8))
        tk.Label(
            log_head,
            text="// SYSLOG",
            font=theme_font(11, bold=True),
            fg=COLORS["accent"],
            bg=COLORS["panel"],
        ).pack(side="left")

        body = tk.Frame(log_outer, bg=COLORS["panel"])
        body.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        text = tk.Text(
            body,
            wrap="word",
            bg=COLORS["log_bg"],
            fg=COLORS["text"],
            insertbackground=COLORS["text"],
            font=theme_mono(9),
            relief="flat",
            borderwidth=0,
            padx=10,
            pady=10,
        )
        scroll = ttk.Scrollbar(body, command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        text.pack(side="left", fill="both", expand=True)
        text.tag_configure("meta", foreground=COLORS["muted"])
        text.tag_configure("ok", foreground=COLORS["ok"])
        text.tag_configure("bad", foreground=COLORS["bad"])
        text.tag_configure("warn", foreground=COLORS["warn"])
        self.log_widgets: dict[str, tk.Text] = {"all": text}

    def _build_setup_panel(self) -> None:
        """链路 / 功能 / 登录。"""
        box = tk.Frame(self, bg=COLORS["panel"], highlightbackground=COLORS["border"], highlightthickness=1)
        box.pack(fill="x", padx=18, pady=(0, 10))

        head = tk.Frame(box, bg=COLORS["panel"])
        head.pack(fill="x", padx=12, pady=(10, 4))
        tk.Frame(head, bg=COLORS["accent"], width=3, height=14).pack(side="left", padx=(0, 8))
        tk.Label(
            head,
            text="启动设置",
            font=theme_font(11, bold=True),
            fg=COLORS["text"],
            bg=COLORS["panel"],
        ).pack(side="left")

        row1 = tk.Frame(box, bg=COLORS["panel"])
        row1.pack(fill="x", padx=12, pady=(0, 4))
        tk.Label(row1, text="链路", font=theme_font(9), fg=COLORS["muted"], bg=COLORS["panel"]).pack(
            side="left", padx=(0, 10)
        )
        self._protocol_var = tk.StringVar(value=self._protocol())
        for value, label in (("snowluma", "SnowLuma（推荐）"), ("napcat", "NapCat")):
            tk.Radiobutton(
                row1,
                text=label,
                value=value,
                variable=self._protocol_var,
                command=self._on_setup_changed,
                font=theme_font(9),
                fg=COLORS["text"],
                bg=COLORS["panel"],
                activebackground=COLORS["panel"],
                activeforeground=COLORS["text"],
                selectcolor=COLORS["panel2"],
                highlightthickness=0,
            ).pack(side="left", padx=(0, 14))

        row2 = tk.Frame(box, bg=COLORS["panel"])
        row2.pack(fill="x", padx=12, pady=(0, 8))
        tk.Label(row2, text="功能", font=theme_font(9), fg=COLORS["muted"], bg=COLORS["panel"]).pack(
            side="left", padx=(0, 10)
        )
        self._feat_jm_var = tk.BooleanVar(value=self._feat("jm"))
        self._feat_ww_var = tk.BooleanVar(value=self._feat("ww"))
        for var, label in ((self._feat_jm_var, "JM 禁漫"), (self._feat_ww_var, "鸣潮")):
            tk.Checkbutton(
                row2,
                text=label,
                variable=var,
                command=self._on_setup_changed,
                font=theme_font(9),
                fg=COLORS["text"],
                bg=COLORS["panel"],
                activebackground=COLORS["panel"],
                activeforeground=COLORS["text"],
                selectcolor=COLORS["panel2"],
                highlightthickness=0,
            ).pack(side="left", padx=(0, 14))

        self._btn(row2, "打开登录页", self._open_login_ui, small=True).pack(side="right", padx=(8, 0))

    def _on_setup_changed(self) -> None:
        """保存链路与功能勾选。"""
        proto = str(self._protocol_var.get() or "snowluma").strip().lower()
        if proto not in ("snowluma", "napcat"):
            proto = "snowluma"
        jm = bool(self._feat_jm_var.get())
        ww = bool(self._feat_ww_var.get())
        if not jm and not ww:
            messagebox.showwarning("功能", "至少勾选 JM 或 鸣潮 之一。")
            self._feat_jm_var.set(True)
            jm = True
        self.cfg["protocol"] = proto
        self.cfg["features"] = {"jm": jm, "ww": ww}
        try:
            save_config(self.cfg)
            self.append_log(
                "napcat",
                f"启动设置已保存：链路={proto} JM={'开' if jm else '关'} 鸣潮={'开' if ww else '关'}",
                "ok",
            )
        except Exception as e:
            self.append_log("napcat", f"保存启动设置失败: {e}", "bad")

    def _open_login_ui(self) -> None:
        """打开当前协议的登录界面（SnowLuma：自动填密 + 自动加载账号）。"""
        if self._protocol() == "snowluma":
            sl = self._snowluma_cfg()
            home = Path(str(sl.get("homeDir") or r"D:\SnowLuma"))
            port = int(sl.get("webuiPort") or 5099)
            prefer = str(self.cfg.get("bot_qq") or "").strip() or None
            ok, msg = open_snowluma_webui_autologin(
                home=home, webui_port=port, prefer_uin=prefer
            )
            self.append_log("napcat", msg, "ok" if ok else "warn")
        else:
            self._open_napcat_webui()

    def _build_channel_switches(self) -> None:
        """群 / 私聊工作开关：优先从机器人账号实时拉群。"""
        self._switch_box = tk.Frame(
            self, bg=COLORS["panel"], highlightbackground=COLORS["border"], highlightthickness=1
        )
        self._switch_box.pack(fill="x", padx=18, pady=(0, 10))
        self._switch_vars: dict[str, tk.BooleanVar] = {}
        self._group_labels: dict[str, str] = {}
        self._rebuild_channel_switches()

    def _rebuild_channel_switches(self) -> None:
        """按账号群列表重建开关（保留已有勾选）。"""
        box = self._switch_box
        for w in box.winfo_children():
            w.destroy()
        self._switch_vars = {}

        head = tk.Frame(box, bg=COLORS["panel"])
        head.pack(fill="x", padx=14, pady=(12, 6))
        tk.Frame(head, bg=COLORS["accent"], width=3, height=14).pack(side="left", padx=(0, 8))
        tk.Label(
            head,
            text="// CHANNELS",
            font=theme_font(11, bold=True),
            fg=COLORS["accent"],
            bg=COLORS["panel"],
        ).pack(side="left")
        tk.Label(
            head,
            text="LIVE",
            font=theme_mono(8),
            fg=COLORS["ok"],
            bg=COLORS["panel"],
        ).pack(side="left", padx=(8, 0))
        self._btn(head, "刷新", self._rebuild_channel_switches, small=True).pack(
            side="right", padx=(8, 0)
        )
        always = (load_service_switches().get("always_on_users") or [])[:1]
        if always:
            tk.Label(
                head,
                text=f"{always[0]} 永远放行",
                font=theme_font(8),
                fg=COLORS["ok"],
                bg=COLORS["panel"],
            ).pack(side="right")

        body = tk.Frame(box, bg=COLORS["panel"])
        body.pack(fill="x", padx=10, pady=(0, 10))

        sw = load_service_switches()
        saved = dict(sw.get("groups") or {})
        # None = 拉失败；[] = 账号当前确实 0 个群
        try:
            live = fetch_bot_group_list(self.cfg)
        except Exception:
            live = None

        if live is not None:
            items = live
            self._group_labels = {gid: name for gid, name in live}
            # 按实况裁剪开关文件：退群的不再保留
            pruned = {
                gid: bool(saved.get(gid, GROUP_SWITCH_DEFAULTS.get(gid, True)))
                for gid, _ in live
            }
            if pruned != saved:
                sw["groups"] = pruned
                try:
                    save_service_switches(sw)
                except Exception:
                    pass
            saved = pruned
            source = f"已从机器人账号读取（{len(live)} 个群，已同步退群）"
        else:
            # OneBot 未就绪：用已保存开关 + 兜底名
            ids = list(saved.keys()) or list(GROUP_SWITCH_LABELS.keys())
            items = [
                (gid, GROUP_SWITCH_LABELS.get(gid, self._group_labels.get(gid, gid)))
                for gid in ids
            ]
            self._group_labels = {gid: name for gid, name in items}
            source = "协议未就绪，显示已保存群（登录后点刷新才会删掉已退群）"

        tk.Label(
            body,
            text=source,
            font=theme_font(8),
            fg=COLORS["muted"],
            bg=COLORS["panel"],
            anchor="w",
        ).pack(fill="x", pady=(0, 6))

        def add_toggle(parent: tk.Frame, key: str, label: str, initial: bool) -> None:
            var = tk.BooleanVar(value=initial)
            self._switch_vars[key] = var
            chip = tk.Frame(
                parent,
                bg=COLORS["panel2"],
                highlightbackground=COLORS["border"],
                highlightthickness=1,
            )
            chip.pack(side="left", padx=(0, 8), pady=3)
            cb = tk.Checkbutton(
                chip,
                text=label,
                variable=var,
                command=self._on_switch_changed,
                font=theme_font(9),
                fg=COLORS["text"],
                bg=COLORS["panel2"],
                activebackground=COLORS["panel2"],
                activeforeground=COLORS["text"],
                selectcolor=COLORS["panel"],
                highlightthickness=0,
                padx=6,
                pady=4,
            )
            cb.pack()

        # 每行最多 3 个，避免挤爆
        chunk: list[tuple[str, str]] = []
        lines: list[list[tuple[str, str]]] = []
        for item in items:
            chunk.append(item)
            if len(chunk) >= 3:
                lines.append(chunk)
                chunk = []
        if chunk:
            lines.append(chunk)
        if not lines:
            lines = [[]]

        for i, line_items in enumerate(lines):
            line = tk.Frame(body, bg=COLORS["panel"])
            line.pack(fill="x")
            for gid, name in line_items:
                initial = bool(saved.get(gid, GROUP_SWITCH_DEFAULTS.get(gid, True)))
                add_toggle(line, f"group:{gid}", name, initial)
            if i == len(lines) - 1:
                add_toggle(line, "private", "私聊", bool(sw.get("private", True)))

    def _on_switch_changed(self) -> None:
        """勾选变化时写入开关文件（只保留当前列表里的群，避免退群后阴魂不散）。"""
        data = load_service_switches()
        groups: dict[str, bool] = {}
        for key, var in self._switch_vars.items():
            if key == "private":
                data["private"] = bool(var.get())
            elif key.startswith("group:"):
                groups[key.split(":", 1)[1]] = bool(var.get())
        data["groups"] = groups
        data["always_on_users"] = list(data.get("always_on_users") or [])
        try:
            save_service_switches(data)
            on_names = [
                self._group_labels.get(g, GROUP_SWITCH_LABELS.get(g, g))
                for g, v in groups.items()
                if v
            ]
            priv = "开" if data["private"] else "关"
            self.append_log(
                "napcat",
                f"服务开关已更新：群[{'、'.join(on_names) or '无'}] 私聊={priv}",
                "ok",
            )
        except Exception as e:
            self.append_log("napcat", f"写入服务开关失败: {e}", "bad")

    def _make_service_row(
        self, parent: tk.Frame, key: str, title: str, port: int, can_restart: bool
    ) -> None:
        """服务状态单行：圆点 + 名称 + 状态 + 端口 + 小按钮。"""
        row = tk.Frame(
            parent,
            bg=COLORS["panel2"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
        )
        row.pack(fill="x", pady=3)

        inner = tk.Frame(row, bg=COLORS["panel2"])
        inner.pack(fill="x", padx=10, pady=6)

        dot = tk.Label(inner, text="●", font=theme_font(10), fg=COLORS["muted"], bg=COLORS["panel2"])
        dot.pack(side="left")
        self.dot_labels[key] = dot

        tk.Label(
            inner, text=title, font=theme_font(10, bold=True), fg=COLORS["text"], bg=COLORS["panel2"]
        ).pack(side="left", padx=(8, 12))

        var = tk.StringVar(value="检测中…")
        self.status_vars[key] = var
        tk.Label(
            inner,
            textvariable=var,
            font=theme_font(9),
            fg=COLORS["muted"],
            bg=COLORS["panel2"],
        ).pack(side="left")

        tk.Label(
            inner,
            text=f":{port}",
            font=theme_font(8),
            fg=COLORS["faint"],
            bg=COLORS["panel2"],
        ).pack(side="left", padx=(10, 0))

        if can_restart:
            restart_key = key
            if key == "protocol":
                restart_key = "snowluma" if self._protocol() == "snowluma" else "napcat"
            self._btn(inner, "停止", lambda k=restart_key: self.stop_one(k), small=True).pack(
                side="right", padx=(6, 0)
            )
            self._btn(inner, "重启", lambda k=restart_key: self.restart_one(k), small=True).pack(
                side="right"
            )

    def _btn(
        self,
        parent: tk.Frame,
        text: str,
        command,
        accent: bool = False,
        small: bool = False,
        ghost: bool = False,
    ):
        """操作按钮（圆角）。"""
        return theme_button(parent, text, command, accent=accent, small=small, ghost=ghost)

    def append_log(self, channel: str, line: str, tag: str = "") -> None:
        """追加到统一运行日志（channel 仅作来源标记）。"""
        stamp = datetime.now().strftime("%H:%M:%S")
        src = str(channel or "").strip()
        prefix = f"[{stamp}]"
        if src and src != "all":
            prefix = f"[{stamp}/{src}]"
        msg = f"{prefix} {line}\n"
        w = self.log_widgets.get("all")
        if not w:
            return
        w.insert("end", msg, tag or ())
        if float(w.index("end-1c").split(".")[0]) > 3000:
            w.delete("1.0", "500.0")
        w.see("end")

    def _poll_logs(self) -> None:
        """从队列刷日志到界面。"""
        try:
            while True:
                name, line = self.log_q.get_nowait()
                self.append_log(name, line)
        except queue.Empty:
            pass
        if not self._stopping:
            self.after(120, self._poll_logs)

    def _open_napcat_webui(self) -> None:
        """打开 NapCat WebUI（自动带 token，免重复输入）。"""
        port = int(self.cfg["ports"]["napcat_webui"])
        token = self._read_webui_token() or ""
        url = f"http://127.0.0.1:{port}/webui"
        if token:
            url += f"?token={token}"
        webbrowser.open(url)

    def _set_card(self, key: str, ok: bool, text: str) -> None:
        """更新卡片状态（卡片已移除时静默跳过）。"""
        if key not in self.status_vars or key not in self.dot_labels:
            return
        self.dot_labels[key].configure(fg=COLORS["ok"] if ok else COLORS["bad"])
        self.status_vars[key].set(text)

    def _read_webui_token(self) -> str | None:
        """读取 NapCat WebUI token。"""
        if self._webui_token:
            return self._webui_token
        path = ROOT / self.cfg["paths"]["napcat"] / "config" / "webui.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            token = str(data.get("token") or "").strip()
            if token:
                self._webui_token = token
                return token
        except Exception:
            pass
        return None

    def _webui_post(
        self,
        api: str,
        body: dict | None = None,
        *,
        auth: bool = True,
        timeout: float = 4.0,
    ) -> dict | None:
        """调用 NapCat WebUI JSON API。"""
        port = int(self.cfg["ports"]["napcat_webui"])
        url = f"http://127.0.0.1:{port}/api{api}"
        data = json.dumps(body or {}).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if auth and self._webui_credential:
            headers["Authorization"] = f"Bearer {self._webui_credential}"
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
        except Exception:
            return None

    def _ensure_webui_credential(self) -> bool:
        """登录 WebUI 拿到 Credential。"""
        if self._webui_credential:
            return True
        token = self._read_webui_token()
        if not token:
            return False
        r = self._webui_post(
            "/auth/login",
            {"hash": _webui_password_hash(token)},
            auth=False,
            timeout=6.0,
        )
        if not r or r.get("code") != 0:
            return False
        cred = (r.get("data") or {}).get("Credential")
        if not cred:
            return False
        self._webui_credential = str(cred)
        return True

    def _try_auto_relogin(self, reason: str) -> None:
        """
        掉线后尝试：快捷登录 →（若配置了密码）密码登录。

        需验证码/新设备时无法全自动，再弹窗让你处理。
        """
        if not bool(self.cfg.get("auto_relogin", True)):
            return
        if self._relogin_busy:
            return
        now = time.time()
        if now < self._relogin_cooldown_until:
            return
        uin = str(self.cfg.get("bot_qq") or "").strip()
        if not uin:
            return

        self._relogin_busy = True
        self._relogin_cooldown_until = now + 90
        self.append_log("napcat", f"尝试自动重登（{reason}）…", "warn")

        def _worker() -> None:
            need_human = False
            human_msg = ""
            try:
                if not self._ensure_webui_credential():
                    need_human = True
                    human_msg = "WebUI 鉴权失败，无法自动重登"
                    return

                # 假在线：WebUI 可能残留「账号已登录，无法重复登录」，先刷新二维码清状态
                if "无法重复登录" in (reason or "") or "已登录" in (reason or ""):
                    self._webui_post("/QQLogin/RefreshQRcode", {}, timeout=8.0)
                    time.sleep(1.2)

                # 1) 仅当本机快捷列表里真有这个 QQ 时才走快捷登录
                quick = self._webui_post("/QQLogin/GetQuickLoginListNew", {}, timeout=8.0)
                items = (quick or {}).get("data") if quick else None
                can_quick = False
                if isinstance(items, list):
                    for item in items:
                        if isinstance(item, dict):
                            if str(item.get("uin") or "") == uin and bool(item.get("isQuickLogin", True)):
                                can_quick = True
                                break
                        elif str(item) == uin:
                            can_quick = True
                            break
                if not can_quick:
                    old = self._webui_post("/QQLogin/GetQuickLoginList", {}, timeout=8.0)
                    old_list = (old or {}).get("data") if old else None
                    if isinstance(old_list, list) and uin in {str(x) for x in old_list}:
                        can_quick = True

                if can_quick:
                    q = self._webui_post(
                        "/QQLogin/SetQuickLogin",
                        {"uin": uin},
                        timeout=45.0,
                    )
                    if q and q.get("code") == 0:
                        self.append_log("napcat", "快捷登录成功", "ok")
                        self._kick_alerted = False
                        return
                    qmsg = (q or {}).get("message") if q else "无响应"
                    self.append_log("napcat", f"快捷登录失败：{qmsg}", "warn")
                else:
                    self.append_log(
                        "napcat",
                        f"本机快捷列表没有 {uin}（常见于被踢后票据失效），改走密码回退",
                        "warn",
                    )

                # 2) 密码回退（需本机 secrets.json）
                self.secrets = load_secrets()
                md5 = resolve_qq_password_md5(self.secrets)
                if not md5:
                    need_human = True
                    human_msg = (
                        "快捷登录失败，且未配置密码回退。\n"
                        "请复制 manager/secrets.example.json 为 secrets.json，"
                        "填入 qq_password 后重启控制台。"
                    )
                    return

                p = self._webui_post(
                    "/QQLogin/PasswordLogin",
                    {"uin": uin, "passwordMd5": md5},
                    timeout=45.0,
                )
                if not p:
                    need_human = True
                    human_msg = "密码登录无响应"
                    return
                if p.get("code") == 0:
                    data = p.get("data") or {}
                    if data.get("needCaptcha"):
                        need_human = True
                        human_msg = "密码登录需要验证码，请打开 NapCat 完成验证"
                        return
                    if data.get("needNewDevice"):
                        need_human = True
                        human_msg = "密码登录需要新设备验证，请打开 NapCat 完成"
                        return
                    self.append_log("napcat", "密码回退登录成功", "ok")
                    self._kick_alerted = False
                    return

                need_human = True
                human_msg = f"密码登录失败：{p.get('message') or '未知错误'}"
            except Exception as e:
                need_human = True
                human_msg = f"自动重登异常：{e}"
            finally:
                self._relogin_busy = False
                if need_human:
                    self.append_log("napcat", human_msg, "bad")
                    self.after(0, lambda: self._alert_relogin_human(human_msg))

        threading.Thread(target=_worker, daemon=True).start()

    def _alert_relogin_human(self, tip: str) -> None:
        """自动重登失败时提示人工。"""
        if self._kick_alerted:
            return
        self._kick_alerted = True
        token = self._read_webui_token() or ""
        url = f"http://127.0.0.1:{self.cfg['ports']['napcat_webui']}/webui"
        if token:
            url += f"?token={token}"
        if messagebox.askyesno(
            "需要手动登录",
            f"{tip}\n\n是否打开 NapCat WebUI？",
        ):
            webbrowser.open(url)

    def _refresh_qq_login_status(self) -> None:
        """轮询机器人 QQ 是否仍在线；掉线则尝试自动重登（仅 NapCat）。"""
        if not bool(self.cfg.get("monitor_qq_login", True)):
            return
        if self._protocol() == "snowluma":
            http_port = int(self._snowluma_cfg().get("httpPort") or 3000)
            if not port_open(http_port):
                self._qq_login_ok = False
                self._qq_login_error = "SnowLuma OneBot 未开（请先登录）"
                return
            # OneBot 起来通常表示已挂上号；细粒度踢线检测交给 SnowLuma
            self._qq_login_ok = True
            self._qq_login_error = ""
            self._kick_alerted = False
            return

        if not port_open(self.cfg["ports"]["napcat_webui"]):
            self._qq_login_ok = None
            self._qq_login_error = "WebUI 未开"
            return
        if not self._ensure_webui_credential():
            self._webui_credential = None
            self._qq_login_ok = None
            self._qq_login_error = "WebUI 鉴权失败"
            return
        st = self._webui_post("/QQLogin/CheckLoginStatus", {})
        if not st or st.get("code") != 0:
            self._webui_credential = None
            self._qq_login_ok = None
            self._qq_login_error = "登录状态查询失败"
            return
        data = st.get("data") or {}
        is_login = bool(data.get("isLogin"))
        err = str(data.get("loginError") or "").strip()
        # 「账号已登录无法重复登录」但 isLogin=false：假在线，必须当掉线处理
        fake_online = (not is_login) and ("无法重复登录" in err or "已登录" in err)
        self._qq_login_ok = is_login and not fake_online
        self._qq_login_error = err
        if self._qq_login_ok:
            self._kick_alerted = False
            return
        # 未登录 / 假在线：先自动重登
        self._try_auto_relogin(err or "未登录")

    def _tick_status(self) -> None:
        """定时刷新：重活丢后台线程，避免卡死界面。"""
        if self._stopping:
            return
        self.time_lbl.configure(text=datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        threading.Thread(target=self._tick_status_worker, daemon=True).start()
        self.after(2500, self._tick_status)

    def _tick_status_worker(self) -> None:
        """后台采样端口/登录态，再切回主线程更新卡片。"""
        try:
            now = time.time()
            # 去重 bot.py：最多 60s 一次（PowerShell 很慢）
            if now - self._last_dedupe_at >= 60:
                self._last_dedupe_at = now
                try:
                    self._dedupe_bot_py(log=True)
                except Exception:
                    pass

            ports = self.cfg["ports"]
            proto = self._protocol()
            sl = self._snowluma_cfg()
            core_ok = port_open(ports["gsuid_core"])
            nb_ok = port_open(ports["nonebot"])
            if proto == "snowluma":
                proto_ok = port_open(int(sl.get("httpPort") or 3000)) or port_open(
                    int(sl.get("webuiPort") or 5099)
                )
            else:
                proto_ok = port_open(ports["napcat_webui"])
            ws_ok = ws_connected(ports["nonebot"]) if nb_ok else False

            if now - self._login_check_at >= 8:
                self._login_check_at = now
                try:
                    self._refresh_qq_login_status()
                except Exception:
                    pass

            snap = {
                "core_ok": core_ok,
                "nb_ok": nb_ok,
                "proto_ok": proto_ok,
                "ws_ok": ws_ok,
                "proto": proto,
                "ww_on": self._feat("ww"),
                "login_ok": self._qq_login_ok,
                "login_err": self._qq_login_error,
            }
            self.after(0, lambda s=snap: self._apply_status_snap(s))
        except Exception:
            pass

    def _apply_status_snap(self, snap: dict) -> None:
        """主线程更新状态卡片。"""
        if self._stopping:
            return
        ww_on = bool(snap.get("ww_on"))
        core_ok = bool(snap.get("core_ok"))
        nb_ok = bool(snap.get("nb_ok"))
        proto_ok = bool(snap.get("proto_ok"))
        ws_ok = bool(snap.get("ws_ok"))
        proto = str(snap.get("proto") or "snowluma")
        login_ok = snap.get("login_ok")
        login_err = str(snap.get("login_err") or "")

        if ww_on:
            self._set_card("gsuid_core", core_ok, "运行中" if core_ok else "未运行")
        else:
            self._set_card("gsuid_core", True, "已跳过（未勾选鸣潮）")
        self._set_card("nonebot", nb_ok, "运行中" if nb_ok else "未运行")
        # protocol / ws 卡片已从正式界面移除，后台仍可做 NapCat 自动重连
        _ = (proto_ok, login_ok, login_err, ws_ok)
        if proto == "napcat":
            self._maybe_auto_reconnect_ws(nb_ok=nb_ok, ws_ok=ws_ok)

    def _maybe_auto_reconnect_ws(self, *, nb_ok: bool, ws_ok: bool) -> None:
        """
        监控反向 WS：NoneBot 已起来而 NapCat 未连上时，超时自动重启 NapCat。

        机器人 QQ 已掉线时不自动重启（重启也登不回去，只会添乱）。
        """
        if self._stopping:
            return
        if not bool(self.cfg.get("auto_reconnect_ws", True)):
            return
        if self._qq_login_ok is False:
            self._ws_down_since = None
            return

        now = time.time()
        if ws_ok or not nb_ok:
            self._ws_down_since = None
            return

        if self._ws_down_since is None:
            self._ws_down_since = now
            return

        need = float(self.cfg.get("ws_down_restart_sec", 40))
        down_for = now - self._ws_down_since
        if down_for < need:
            left = max(1, int(need - down_for))
            if "ws" in self.status_vars:
                self.status_vars["ws"].set(f"未连接（{left}s 后自动重连 NapCat）")
            return

        if now < self._ws_auto_restart_cooldown_until:
            return
        if self._busy_lock.locked():
            return

        self._ws_auto_restart_cooldown_until = now + 120
        self._ws_down_since = None
        self.append_log(
            "napcat",
            f"检测到 WS 断开超过 {int(need)}s，自动重启 NapCat 快捷登录重连…",
            "warn",
        )
        self.restart_one("napcat")

    def _popen_hidden(self, args: list[str], cwd: Path, name: str) -> subprocess.Popen:
        """后台启动并接管日志。"""
        env = dict(**{k: v for k, v in __import__("os").environ.items()})
        env["PYTHONUTF8"] = ""
        env["PYTHONIOENCODING"] = "utf-8"
        # NoneBot / 早柚：把 bot/.venv\Scripts 放进 PATH，便于找到 jmv
        if name in ("nonebot", "gsuid_core"):
            scripts = (ROOT / "bot" / ".venv" / "Scripts").resolve()
            if scripts.is_dir():
                env["PATH"] = str(scripts) + os.pathsep + str(env.get("PATH") or "")
        # 启动 NapCat 时注入快捷账号 + 密码回退（票据失效时不必扫码）
        if name == "napcat":
            uin = str(self.cfg.get("bot_qq") or "").strip()
            secrets = load_secrets()
            md5 = resolve_qq_password_md5(secrets)
            pwd = str(secrets.get("qq_password") or "")
            if uin:
                env["NAPCAT_QUICK_ACCOUNT"] = uin
            if md5:
                env["NAPCAT_QUICK_PASSWORD_MD5"] = md5
            if pwd:
                env["NAPCAT_QUICK_PASSWORD"] = pwd
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        # 若已有同名进程句柄，先丢掉引用
        old = self.procs.pop(name, None)
        if old and old.poll() is None:
            try:
                old.terminate()
            except Exception:
                pass
        proc = subprocess.Popen(
            args,
            cwd=str(cwd),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=flags,
        )
        LogPipe(proc, name, self.log_q).start()
        self.procs[name] = proc
        return proc

    def _kill_by_cmdline(self, pattern: str) -> None:
        """按命令行匹配结束 python 进程。"""
        if sys.platform != "win32":
            return
        flags = subprocess.CREATE_NO_WINDOW
        ps = (
            "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
            f"Where-Object {{ $_.CommandLine -match '{pattern}' }} | "
            "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
        )
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], creationflags=flags)

    def _list_bot_py(self) -> list[tuple[int, str]]:
        """列出所有命令行含 bot.py 的 python 进程 (pid, cmdline)。"""
        if sys.platform != "win32":
            return []
        flags = subprocess.CREATE_NO_WINDOW
        ps = (
            "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
            "Where-Object { $_.CommandLine -match 'bot\\.py' } | "
            "ForEach-Object { '{0}`t{1}' -f $_.ProcessId, $_.CommandLine }"
        )
        try:
            r = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps],
                capture_output=True,
                text=True,
                timeout=8,
                creationflags=flags,
            )
        except Exception:
            return []
        rows: list[tuple[int, str]] = []
        for line in (r.stdout or "").splitlines():
            line = line.strip()
            if not line or "\t" not in line:
                continue
            pid_s, cmd = line.split("\t", 1)
            try:
                rows.append((int(pid_s), cmd.strip()))
            except ValueError:
                continue
        return rows

    def _python_parent_map(self) -> dict[int, int]:
        """python.exe 的 PID → ParentProcessId。"""
        if sys.platform != "win32":
            return {}
        flags = subprocess.CREATE_NO_WINDOW
        ps = (
            "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
            "ForEach-Object { '{0}`t{1}' -f $_.ProcessId, $_.ParentProcessId }"
        )
        try:
            r = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps],
                capture_output=True,
                text=True,
                timeout=8,
                creationflags=flags,
            )
        except Exception:
            return {}
        out: dict[int, int] = {}
        for line in (r.stdout or "").splitlines():
            line = line.strip()
            if "\t" not in line:
                continue
            a, b = line.split("\t", 1)
            try:
                out[int(a)] = int(b)
            except ValueError:
                continue
        return out

    def _is_descendant(self, pid: int, roots: set[int], parents: dict[int, int]) -> bool:
        """判断 pid 是否为 roots 中某进程的子孙（含自身）。"""
        seen: set[int] = set()
        cur = pid
        while cur and cur not in seen:
            if cur in roots:
                return True
            seen.add(cur)
            cur = parents.get(cur, 0)
        return False

    def _nonebot_python(self) -> Path | None:
        """返回必须使用的 bot/.venv python；不存在则 None（禁止回退系统 Python）。"""
        bot_dir = ROOT / self.cfg["paths"]["bot"]
        py = (bot_dir / ".venv" / "Scripts" / "python.exe").resolve()
        return py if py.exists() else None

    def _is_venv_bot_cmd(self, cmd: str, venv_py: Path) -> bool:
        """判断命令行是否为指定 venv 拉起的 bot.py。"""
        marker = str(venv_py).replace("/", "\\").lower()
        c = cmd.replace("/", "\\").lower()
        return marker in c

    def _kill_pids(self, pids: list[int]) -> list[int]:
        """强制结束给定 PID，返回实际发出 taskkill 的列表。"""
        killed: list[int] = []
        for pid in pids:
            try:
                subprocess.run(
                    ["taskkill", "/F", "/PID", str(pid)],
                    capture_output=True,
                    text=True,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
                killed.append(pid)
            except Exception:
                pass
        return killed

    def _list_napcat_pids(self) -> list[int]:
        """本机 NapCat 启动器进程 PID。"""
        if sys.platform != "win32":
            return []
        flags = subprocess.CREATE_NO_WINDOW
        ps = (
            "Get-Process NapCatWinBootMain -ErrorAction SilentlyContinue | "
            "ForEach-Object { $_.Id }"
        )
        try:
            r = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps],
                capture_output=True,
                text=True,
                timeout=8,
                creationflags=flags,
            )
        except Exception:
            return []
        out: list[int] = []
        for line in (r.stdout or "").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                out.append(int(line))
            except ValueError:
                continue
        return out

    def _kill_port_holders(self, port: int) -> None:
        """结束占用指定监听端口的进程（用于清掉 NapCat 残留 QQ）。"""
        if sys.platform != "win32" or port <= 0:
            return
        flags = subprocess.CREATE_NO_WINDOW
        ps = (
            f"$rows = Get-NetTCPConnection -LocalPort {int(port)} -State Listen "
            "-ErrorAction SilentlyContinue; "
            "$rows | Select-Object -ExpandProperty OwningProcess -Unique | "
            "ForEach-Object { if ($_ -and $_ -ne 0) { "
            "Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue; "
            "Write-Host $_ } }"
        )
        try:
            r = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps],
                capture_output=True,
                text=True,
                timeout=10,
                creationflags=flags,
            )
            pids = ",".join((r.stdout or "").split())
            if pids:
                self.append_log("napcat", f"已清理占用 {port} 的进程: {pids}", "meta")
        except Exception as e:
            self.append_log("napcat", f"清理端口 {port} 失败: {e}", "warn")

    def _dedupe_bot_py(self, *, log: bool = True) -> None:
        """
        清理真正的野路子 bot.py；保留 bot/.venv 启动树。

        Windows 上 venv\\Scripts\\python.exe 常再拉起「系统路径」的 python.exe 子进程
        实际干活；绝不能把这个子进程当野实例杀掉（否则每 2s 掐死 NoneBot）。
        """
        rows = self._list_bot_py()
        if not rows:
            return

        venv_py = self._nonebot_python()
        if venv_py is None:
            if log:
                self.append_log("nonebot", "未找到 bot/.venv，无法校验 bot.py 实例", "bad")
            return

        preferred = [(pid, cmd) for pid, cmd in rows if self._is_venv_bot_cmd(cmd, venv_py)]
        others = [(pid, cmd) for pid, cmd in rows if not self._is_venv_bot_cmd(cmd, venv_py)]
        parents = self._python_parent_map()
        keep_roots = {pid for pid, _ in preferred}

        kill_list: list[int] = []
        if preferred:
            # 只杀与 venv 启动树无关的孤儿（手工用系统 Python 起的）
            for pid, _ in others:
                if not self._is_descendant(pid, keep_roots, parents):
                    kill_list.append(pid)
            if len(preferred) > 1:
                # 多个 venv 根：保留最小 PID 那一棵树
                keep = min(keep_roots)
                for pid, _ in preferred:
                    if pid != keep and not self._is_descendant(pid, {keep}, parents):
                        kill_list.append(pid)
        elif others:
            # 全无 venv：清空，交给后续用 venv 重拉
            kill_list.extend(pid for pid, _ in others)

        # 去重
        kill_list = sorted(set(kill_list))
        if not kill_list:
            return

        killed = self._kill_pids(kill_list)
        if killed and log:
            keep_msg = (
                f"保留 venv 树根 PID={min(keep_roots)}"
                if keep_roots
                else "无合法 venv 实例，已清空"
            )
            self.append_log(
                "nonebot",
                f"清理野 bot.py PID={killed}；{keep_msg}",
                "warn",
            )

    def _stop_service(self, name: str) -> None:
        """停止单个服务（同步，供工作线程调用）。"""
        ports = self.cfg["ports"]
        proc = self.procs.pop(name, None)
        if proc and proc.poll() is None:
            try:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except Exception:
                    proc.kill()
            except Exception as e:
                self.append_log(name, f"terminate 失败: {e}", "bad")

        if name == "gsuid_core":
            self._kill_by_cmdline(r"gsuid_core|uv run core")
            # 等端口释放
            for _ in range(20):
                if not port_open(ports["gsuid_core"]):
                    break
                time.sleep(0.25)
            self.append_log("gsuid_core", "已停止", "meta")
        elif name == "nonebot":
            self._kill_by_cmdline(r"bot\.py")
            for _ in range(20):
                if not port_open(ports["nonebot"]):
                    break
                time.sleep(0.25)
            self.append_log("nonebot", "已停止", "meta")
        elif name == "napcat":
            flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            r = subprocess.run(
                ["taskkill", "/F", "/IM", "NapCatWinBootMain.exe"],
                capture_output=True,
                text=True,
                creationflags=flags,
            )
            if r.returncode == 0:
                self.append_log("napcat", "已结束 NapCatWinBootMain", "ok")
            else:
                self.append_log(
                    "napcat",
                    "无法结束 NapCatWinBootMain（可能未运行或需管理员）",
                    "warn",
                )
            # 6099 常被注入后的 QQ.exe 占着，启动器没了也要清，否则会误判「还在运行」
            self._kill_port_holders(int(ports.get("napcat_webui") or 6099))
            time.sleep(1.5)
        elif name == "snowluma":
            # SnowLuma 常驻，不强制杀进程（避免误伤用户正在用的登录态）
            self.append_log(
                "napcat",
                "SnowLuma 请在其窗口手动退出；启动器不会强杀以免掉登录",
                "warn",
            )

    def _start_service(self, name: str, *, force: bool = False) -> None:
        """启动单个服务（同步）。"""
        ports = self.cfg["ports"]
        core_dir = ROOT / self.cfg["paths"]["gsuid_core"]
        bot_dir = ROOT / self.cfg["paths"]["bot"]
        napcat_dir = ROOT / self.cfg["paths"]["napcat"]
        bot_qq = str(self.cfg.get("bot_qq", "")).strip()
        launcher = self.cfg.get("napcat_launcher", "launcher-user.bat")

        if name == "gsuid_core":
            if port_open(ports["gsuid_core"]) and not force:
                self.append_log("gsuid_core", "已在运行，跳过", "meta")
                return
            if not (core_dir / ".git").exists() and not (core_dir / "pyproject.toml").exists():
                self.append_log(
                    "gsuid_core",
                    "早柚未安装。请运行 scripts/setup_deps.ps1 克隆 gsuid_core",
                    "bad",
                )
                return
            self.append_log("gsuid_core", "启动 uv run core …", "meta")
            self._popen_hidden(["uv", "run", "core"], core_dir, "gsuid_core")
            time.sleep(2)
        elif name == "nonebot":
            bot_dir = ROOT / self.cfg["paths"]["bot"]
            py = self._nonebot_python()
            if py is None:
                self.append_log(
                    "nonebot",
                    f"找不到 {bot_dir / '.venv' / 'Scripts' / 'python.exe'}，拒绝用系统 Python 启动",
                    "bad",
                )
                return

            self._dedupe_bot_py(log=True)
            rows = self._list_bot_py()
            venv_rows = [r for r in rows if self._is_venv_bot_cmd(r[1], py)]
            if (
                not force
                and len(venv_rows) == 1
                and port_open(ports["nonebot"])
            ):
                self.append_log("nonebot", f"已在运行 (PID={venv_rows[0][0]})，跳过", "meta")
                return

            # 干净启动：清掉所有 bot.py 再用 venv 拉起唯一实例
            if rows:
                self._kill_by_cmdline(r"bot\.py")
                for _ in range(20):
                    if not port_open(ports["nonebot"]) and not self._list_bot_py():
                        break
                    time.sleep(0.25)

            self.append_log("nonebot", f"启动 {py} bot.py …", "meta")
            self._popen_hidden([str(py), "bot.py"], bot_dir, "nonebot")
            time.sleep(2.5)
        elif name == "napcat":
            already = port_open(ports["napcat_webui"])
            napcat_alive = bool(self._list_napcat_pids())
            if already and napcat_alive and not force:
                self.append_log("napcat", "已在运行，跳过", "meta")
                return
            if already and not napcat_alive:
                self.append_log(
                    "napcat",
                    "6099 被残留 QQ 占用且 NapCat 未运行，先清理再启动",
                    "warn",
                )
                self._stop_service("napcat")
            bat = napcat_dir / launcher
            if not bat.exists():
                bat = napcat_dir / "launcher.bat"
            env = dict(**{k: v for k, v in __import__("os").environ.items()})
            args = ["cmd.exe", "/c", str(bat)]
            self.secrets = load_secrets()
            if bot_qq:
                args.extend(["-q", bot_qq])
                env["NAPCAT_QUICK_ACCOUNT"] = bot_qq
                md5 = resolve_qq_password_md5(self.secrets)
                pwd = str(self.secrets.get("qq_password") or "")
                if md5:
                    env["NAPCAT_QUICK_PASSWORD_MD5"] = md5
                if pwd:
                    # NapCat 启动时快捷失败会自动密码回退
                    env["NAPCAT_QUICK_PASSWORD"] = pwd
                self.append_log(
                    "napcat",
                    f"启动 NapCat 快捷登录 QQ={bot_qq}"
                    + ("（已配置密码回退）" if md5 or pwd else "（未配置密码回退）"),
                    "meta",
                )
            else:
                self.append_log("napcat", "启动 NapCat（将扫码登录）", "meta")
            proc = subprocess.Popen(
                args,
                cwd=str(napcat_dir),
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NEW_CONSOLE if sys.platform == "win32" else 0,
            )
            self.procs["napcat"] = proc
            self.append_log("napcat", "NapCat 已拉起（QQ 窗口属正常现象）", "ok")
            time.sleep(2)
        elif name == "snowluma":
            sl = self._snowluma_cfg()
            home = Path(str(sl.get("homeDir") or r"D:\SnowLuma"))
            bat_name = str(sl.get("launcher") or "launcher.bat")
            bat = home / bat_name
            http_port = int(sl.get("httpPort") or 3000)
            webui_port = int(sl.get("webuiPort") or 5099)
            if (port_open(http_port) or port_open(webui_port)) and not force:
                self.append_log("napcat", "SnowLuma 已在运行，跳过", "meta")
                return
            if not bat.exists():
                self.append_log(
                    "napcat",
                    f"找不到 SnowLuma 启动脚本：{bat}（请改 manager/config.json → snowluma.homeDir）",
                    "bad",
                )
                return
            self.append_log("napcat", f"启动 SnowLuma：{bat}", "meta")
            proc = subprocess.Popen(
                ["cmd.exe", "/c", str(bat)],
                cwd=str(home),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NEW_CONSOLE if sys.platform == "win32" else 0,
            )
            self.procs["snowluma"] = proc
            self.append_log(
                "napcat",
                f"SnowLuma 已拉起；请在 WebUI http://127.0.0.1:{webui_port}/ 登录机器人号",
                "ok",
            )
            time.sleep(2)

    def start_all(self) -> None:
        """启动全部服务。"""
        threading.Thread(target=self._start_all_worker, daemon=True).start()

    def _start_all_worker(self) -> None:
        """后台启动：按勾选功能 + 协议链路拉起。"""
        if not self._busy_lock.acquire(blocking=False):
            self.append_log("napcat", "已有操作进行中，请稍候", "warn")
            return
        try:
            jm = self._feat("jm")
            ww = self._feat("ww")
            proto = self._protocol()
            self.append_log(
                "napcat",
                f"开始启动… 链路={proto} JM={'开' if jm else '关'} 鸣潮={'开' if ww else '关'}",
                "meta",
            )
            if not jm and not ww:
                self.append_log("napcat", "未勾选任何功能，已取消", "warn")
                return
            if ww:
                self._start_service("gsuid_core")
            else:
                self.append_log("gsuid_core", "跳过早柚（未勾选鸣潮）", "meta")
            # JM / 鸣潮都走 NoneBot
            self._start_service("nonebot")
            if proto == "snowluma":
                self._start_service("snowluma")
            else:
                self._start_service("napcat")
            self.append_log("napcat", "启动流程结束，请确认登录页已登录机器人号", "ok")
        finally:
            self._busy_lock.release()

    def stop_one(self, name: str) -> None:
        """停止单个服务。"""
        threading.Thread(target=self._stop_one_worker, args=(name,), daemon=True).start()

    def _stop_one_worker(self, name: str) -> None:
        if not self._busy_lock.acquire(blocking=False):
            self.append_log(name, "已有操作进行中，请稍候", "warn")
            return
        try:
            self.append_log(name, f"正在停止 {name}…", "meta")
            self._stop_service(name)
        finally:
            self._busy_lock.release()

    def restart_one(self, name: str) -> None:
        """重启单个服务。"""
        threading.Thread(target=self._restart_one_worker, args=(name,), daemon=True).start()

    def _restart_one_worker(self, name: str) -> None:
        if not self._busy_lock.acquire(blocking=False):
            self.append_log(name, "已有操作进行中，请稍候", "warn")
            return
        try:
            self.append_log(name, f"正在重启 {name}…", "meta")
            self._stop_service(name)
            time.sleep(0.8)
            self._start_service(name, force=True)
            self.append_log(name, f"{name} 重启完成", "ok")
        finally:
            self._busy_lock.release()

    def restart_all(self) -> None:
        """全部重启。"""
        if not messagebox.askyesno("确认", "按当前勾选重启服务？"):
            return
        threading.Thread(target=self._restart_all_worker, daemon=True).start()

    def _restart_all_worker(self) -> None:
        if not self._busy_lock.acquire(blocking=False):
            self.append_log("napcat", "已有操作进行中，请稍候", "warn")
            return
        try:
            self.append_log("napcat", "正在全部重启…", "meta")
            for name in ("napcat", "snowluma", "nonebot", "gsuid_core"):
                self._stop_service(name)
            time.sleep(1)
        finally:
            self._busy_lock.release()
        self._start_all_worker()
        self.append_log("napcat", "全部重启流程已触发", "ok")

    def stop_all(self) -> None:
        """停止全部。"""
        if not messagebox.askyesno(
            "确认",
            "停止全部服务？\nNapCat 若杀不掉，请用管理员运行「一键停止.bat」。\nSnowLuma 请在其窗口自行退出。",
        ):
            return
        threading.Thread(target=self._stop_all_worker, daemon=True).start()

    def _stop_all_worker(self) -> None:
        if not self._busy_lock.acquire(blocking=False):
            self.append_log("napcat", "已有操作进行中，请稍候", "warn")
            return
        try:
            self.append_log("napcat", "正在停止全部…", "meta")
            for name in ("napcat", "snowluma", "nonebot", "gsuid_core"):
                self._stop_service(name)
            self.append_log("napcat", "停止流程结束", "meta")
        finally:
            self._busy_lock.release()

    def _open_settings(self) -> None:
        """设置弹窗（卸载等）。"""
        win = tk.Toplevel(self)
        win.title("设置")
        win.resizable(False, False)
        win.configure(bg=COLORS["bg"])
        win.transient(self)
        style_window(win)
        center_window(win, 420, 320)
        try:
            win.grab_set()
        except Exception:
            pass

        box = tk.Frame(win, bg=COLORS["bg"])
        box.pack(fill="both", expand=True, padx=22, pady=18)
        tk.Label(
            box,
            text=">> 设置",
            font=theme_font(14, bold=True),
            fg=COLORS["accent"],
            bg=COLORS["bg"],
        ).pack(anchor="w")
        tk.Label(
            box,
            text="// 卸载会删除本机相关程序、缓存与记录，不可恢复。",
            font=theme_font(9),
            fg=COLORS["muted"],
            bg=COLORS["bg"],
            wraplength=360,
            justify="left",
        ).pack(anchor="w", pady=(6, 16))

        danger = tk.Frame(
            box, bg=COLORS["panel"], highlightbackground=COLORS["border"], highlightthickness=1
        )
        danger.pack(fill="x")
        inner = tk.Frame(danger, bg=COLORS["panel"])
        inner.pack(fill="x", padx=14, pady=12)
        tk.Label(
            inner,
            text="卸载 QQ机器人盒子",
            font=theme_font(11, bold=True),
            fg=COLORS["bad"],
            bg=COLORS["panel"],
        ).pack(anchor="w")
        tk.Label(
            inner,
            text="删除安装目录、下载内容、运行记录、桌面快捷方式，\n以及配置中的 SnowLuma 目录（若存在）。不影响 PC QQ。",
            font=theme_font(9),
            fg=COLORS["muted"],
            bg=COLORS["panel"],
            justify="left",
        ).pack(anchor="w", pady=(6, 10))
        self._btn(inner, "卸载并删除全部数据", self._confirm_uninstall, small=True).pack(
            anchor="w"
        )

        theme_button(box, "关闭", win.destroy, ghost=True).pack(anchor="e", pady=(16, 0))

    def _confirm_uninstall(self) -> None:
        """二次确认后执行彻底卸载。"""
        from uninstall import (
            collect_uninstall_targets,
            desktop_shortcut_paths,
            format_plan,
            schedule_uninstall_after_exit,
        )

        targets = collect_uninstall_targets(ROOT, self.cfg)
        shortcuts = desktop_shortcut_paths()
        plan = format_plan(targets, shortcuts)
        if not messagebox.askyesno(
            "确认卸载",
            plan + "\n\n确定要卸载吗？",
            parent=self,
            icon="warning",
        ):
            return
        if not messagebox.askyesno(
            "最后确认",
            "真的删除以上全部内容？此操作不可撤销。",
            parent=self,
            icon="warning",
        ):
            return

        try:
            # 先停服务（不弹确认框）
            self.append_log("napcat", "卸载：正在停止服务…", "warn")
            for name in ("napcat", "snowluma", "nonebot", "gsuid_core"):
                try:
                    self._stop_service(name)
                except Exception:
                    pass
            set_prevent_sleep(False)
            schedule_uninstall_after_exit(root=ROOT, cfg=self.cfg, delay_sec=2.5)
            messagebox.showinfo(
                "卸载已开始",
                "将在关闭后清理文件。窗口即将退出。",
                parent=self,
            )
            self._stopping = True
            self.destroy()
        except Exception as e:
            messagebox.showerror("卸载失败", str(e), parent=self)

    def on_close(self) -> None:
        """关闭窗口。"""
        if messagebox.askyesno("退出", "退出启动器？"):
            if messagebox.askyesno("停止服务", "是否一并停止已启动的服务？"):
                self._stop_all_worker()
            self._stopping = True
            set_prevent_sleep(False)
            self.destroy()


def main() -> None:
    """入口：向导（选链路/功能 → 准备 → 登录）→ 正式控制台。"""
    import sys as _sys
    import traceback
    from pathlib import Path as _Path

    log_dir = _Path(__file__).resolve().parent / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    crash_log = log_dir / "launcher.log"

    def _log(msg: str) -> None:
        try:
            with crash_log.open("a", encoding="utf-8") as f:
                f.write(f"{datetime.now().isoformat(timespec='seconds')} {msg}\n")
        except Exception:
            pass

    try:
        here = str(_Path(__file__).resolve().parent)
        if here not in _sys.path:
            _sys.path.insert(0, here)

        _log("launcher start")
        root = tk.Tk()
        root.title("QQ机器人盒子")
        root.configure(bg=COLORS["bg"])
        style_window(root)
        place_window(root, 540, 460, key="wizard")
        bind_window_memory(root, key="wizard")
        # 必须先显示主窗口，再开向导（withdraw 会导致「双击没反应」）
        root.deiconify()
        root.lift()
        root.attributes("-topmost", True)
        root.update()
        style_window(root)  # 显示后再刷暗色标题栏 / 任务栏图标
        place_window(root, 540, 460, key="wizard")
        root.after(150, lambda: root.attributes("-topmost", False))

        from wizard import run_wizard

        choice = run_wizard(root)
        if not choice:
            _log("wizard cancelled")
            root.destroy()
            return

        _log(f"wizard ok: {choice}")
        root.destroy()
        app = BotConsole()
        app.after(300, app.start_all)
        app.mainloop()
        _log("console closed")
    except Exception:
        err = traceback.format_exc()
        _log(err)
        try:
            messagebox.showerror("启动器崩溃", f"详情已写入：\n{crash_log}\n\n{err[:800]}")
        except Exception:
            pass
        raise


if __name__ == "__main__":
    main()
