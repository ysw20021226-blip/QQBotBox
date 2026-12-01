"""
启动器统一视觉：黑客终端 / 高科技（三页共用）。
黑底 + 霓虹绿描边 + 等宽感排版。
"""

from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path

ASSETS = Path(__file__).resolve().parent / "assets"
ICON = ASSETS / "app.ico"
ICON_PNG = ASSETS / "app.png"
APP_USER_MODEL_ID = "Anna.QQBotBox.Launcher"

# 终端黑客风：近黑底 + 矩阵绿
COLORS = {
    "bg": "#050806",
    "bg_soft": "#080c09",
    "panel": "#0a110c",
    "panel2": "#0e1811",
    "panel_hi": "#132218",
    "border": "#1a4d2a",
    "border_soft": "#143820",
    "text": "#b6ffc8",
    "muted": "#5f9a6e",
    "faint": "#3a6344",
    "ok": "#33ff88",
    "bad": "#ff3b5c",
    "warn": "#ffd84d",
    "accent": "#00ff6a",
    "accent_dim": "#00c853",
    "accent_ink": "#021408",
    "btn": "#0c1a10",
    "btn_active": "#163820",
    "log_bg": "#020403",
    "chip": "#0f2416",
}

# 中文仍用雅黑可读；数字/英文感靠 Cascadia
FONT_UI = "Microsoft YaHei UI"
FONT_UI_FALLBACK = "Consolas"
FONT_MONO = "Cascadia Mono"


def font(size: int = 10, *, bold: bool = False) -> tuple:
    weight = "bold" if bold else "normal"
    return (FONT_UI, size, weight) if bold else (FONT_UI, size)


def mono(size: int = 9) -> tuple:
    return (FONT_MONO, size)


def center_window(win: tk.Misc, width: int | None = None, height: int | None = None) -> None:
    """把窗口放到屏幕中央（仅用于首次/无记忆位置）。"""
    try:
        win.update_idletasks()  # type: ignore[attr-defined]
        if width is None or height is None:
            w = width or max(int(win.winfo_width()), int(win.winfo_reqwidth()), 1)  # type: ignore[attr-defined]
            h = height or max(int(win.winfo_height()), int(win.winfo_reqheight()), 1)  # type: ignore[attr-defined]
        else:
            w, h = width, height
        sw = int(win.winfo_screenwidth())  # type: ignore[attr-defined]
        sh = int(win.winfo_screenheight())  # type: ignore[attr-defined]
        x = max(0, (sw - w) // 2)
        y = max(0, (sh - h) // 2)
        win.geometry(f"{w}x{h}+{x}+{y}")  # type: ignore[attr-defined]
    except Exception:
        pass


def _ui_state_path() -> Path:
    return Path(__file__).resolve().parent / "ui_state.json"


def load_ui_state() -> dict:
    path = _ui_state_path()
    if not path.exists():
        return {}
    try:
        import json

        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_ui_state(data: dict) -> None:
    try:
        import json

        _ui_state_path().write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    except Exception:
        pass


def place_window(
    win: tk.Misc,
    width: int,
    height: int,
    *,
    key: str = "main",
) -> None:
    """第一次居中；之后恢复用户拖到的位置（尺寸仍用本次请求值）。"""
    try:
        win.update_idletasks()  # type: ignore[attr-defined]
        geo = (load_ui_state().get("windows") or {}).get(key)
        if isinstance(geo, dict) and "x" in geo and "y" in geo:
            sw = int(win.winfo_screenwidth())  # type: ignore[attr-defined]
            sh = int(win.winfo_screenheight())  # type: ignore[attr-defined]
            x = int(geo["x"])
            y = int(geo["y"])
            # 防止完全拖出屏幕
            x = max(0, min(x, max(0, sw - 80)))
            y = max(0, min(y, max(0, sh - 80)))
            win.geometry(f"{width}x{height}+{x}+{y}")  # type: ignore[attr-defined]
        else:
            center_window(win, width, height)
    except Exception:
        center_window(win, width, height)


def bind_window_memory(win: tk.Misc, *, key: str = "main") -> None:
    """拖动/关闭时记住窗口位置，下次 place_window 复用。"""
    after_id: dict[str, str | None] = {"id": None}

    def persist(_event: object | None = None) -> None:
        try:
            if str(win.winfo_exists()) == "0":  # type: ignore[attr-defined]
                return
            win.update_idletasks()  # type: ignore[attr-defined]
            if int(win.winfo_viewable()) == 0:  # type: ignore[attr-defined]
                return
            x = int(win.winfo_x())  # type: ignore[attr-defined]
            y = int(win.winfo_y())  # type: ignore[attr-defined]
            w = int(win.winfo_width())  # type: ignore[attr-defined]
            h = int(win.winfo_height())  # type: ignore[attr-defined]
            if w < 50 or h < 50:
                return
            state = load_ui_state()
            wins = state.setdefault("windows", {})
            if not isinstance(wins, dict):
                wins = {}
                state["windows"] = wins
            wins[key] = {"x": x, "y": y, "w": w, "h": h}
            save_ui_state(state)
        except Exception:
            pass

    def on_configure(event: object) -> None:
        widget = getattr(event, "widget", None)
        if widget is not win:
            return
        old = after_id.get("id")
        if old:
            try:
                win.after_cancel(old)  # type: ignore[attr-defined]
            except Exception:
                pass
        after_id["id"] = win.after(280, persist)  # type: ignore[attr-defined]

    def on_destroy(event: object) -> None:
        if getattr(event, "widget", None) is win:
            persist()

    try:
        win.bind("<Configure>", on_configure, add="+")  # type: ignore[attr-defined]
        win.bind("<Destroy>", on_destroy, add="+")  # type: ignore[attr-defined]
    except Exception:
        pass


def _hwnd(win: tk.Misc) -> int:
    try:
        win.update_idletasks()  # type: ignore[attr-defined]
        return int(win.winfo_id())  # type: ignore[attr-defined]
    except Exception:
        return 0


def apply_dark_titlebar(win: tk.Misc) -> None:
    """Windows 10/11：标题栏改暗色，去掉顶栏白边。"""
    hwnd = _hwnd(win)
    if not hwnd:
        return
    try:
        import ctypes

        dwm = ctypes.windll.dwmapi
        val = ctypes.c_int(1)
        # 20 = DWMWA_USE_IMMERSIVE_DARK_MODE（Win10 1903+ / Win11）
        # 19 = 旧版同名属性
        for attr in (20, 19):
            try:
                dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(val), ctypes.sizeof(val))
            except Exception:
                pass
        # 标题栏/边框颜色贴近纯黑（Win11）
        # 34 = DWMWA_CAPTION_COLOR, 35 = DWMWA_BORDER_COLOR, 36 = DWMWA_TEXT_COLOR
        try:
            # COLORREF: 0x00BBGGRR
            black = ctypes.c_int(0x00000000)
            green = ctypes.c_int(0x006AFF00)
            dwm.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(black), ctypes.sizeof(black))
            dwm.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(black), ctypes.sizeof(black))
            dwm.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(green), ctypes.sizeof(green))
        except Exception:
            pass
    except Exception:
        pass


def apply_window_icon(win: tk.Misc) -> None:
    """同步窗口 / 任务栏图标（避免显示成 pythonw）。"""
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception:
        pass

    if ICON.exists():
        try:
            win.iconbitmap(default=str(ICON))  # type: ignore[attr-defined]
        except Exception:
            try:
                win.iconbitmap(str(ICON))  # type: ignore[attr-defined]
            except Exception:
                pass

    # iconphoto 对任务栏更稳
    if ICON_PNG.exists():
        try:
            photo = tk.PhotoImage(file=str(ICON_PNG))
            win.iconphoto(True, photo)  # type: ignore[attr-defined]
            setattr(win, "_qqbot_icon_photo", photo)  # 防 GC
        except Exception:
            pass

    hwnd = _hwnd(win)
    if not hwnd or not ICON.exists():
        return
    try:
        import ctypes

        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x0010
        LR_DEFAULTSIZE = 0x0040
        WM_SETICON = 0x0080
        ICON_SMALL = 0
        ICON_BIG = 1
        user32 = ctypes.windll.user32
        path = str(ICON)
        hicon_big = user32.LoadImageW(0, path, IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE)
        hicon_small = user32.LoadImageW(0, path, IMAGE_ICON, 16, 16, LR_LOADFROMFILE)
        if hicon_big:
            user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, hicon_big)
            setattr(win, "_qqbot_hicon_big", hicon_big)
        if hicon_small:
            user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, hicon_small)
            setattr(win, "_qqbot_hicon_small", hicon_small)
    except Exception:
        pass


def style_window(win: tk.Misc) -> None:
    try:
        win.configure(bg=COLORS["bg"])  # type: ignore[attr-defined]
    except Exception:
        pass
    apply_window_icon(win)
    apply_dark_titlebar(win)
    # 映射后再刷一次暗色标题栏（部分系统首次无效）
    try:
        win.after(50, lambda: apply_dark_titlebar(win))  # type: ignore[attr-defined]
        win.after(50, lambda: apply_window_icon(win))  # type: ignore[attr-defined]
    except Exception:
        pass


def label(
    parent: tk.Misc,
    text: str,
    *,
    size: int = 10,
    muted: bool = False,
    bold: bool = False,
    fg: str | None = None,
    wrap: int = 440,
) -> tk.Label:
    try:
        bg = str(parent.cget("bg"))  # type: ignore[attr-defined]
    except Exception:
        bg = COLORS["bg"]
    color = fg or (COLORS["muted"] if muted else COLORS["text"])
    return tk.Label(
        parent,
        text=text,
        font=font(size, bold=bold),
        fg=color,
        bg=bg,
        justify="left",
        wraplength=wrap,
    )


def _draw_cyber_btn(
    canvas: tk.Canvas,
    x1: int,
    y1: int,
    x2: int,
    y2: int,
    fill: str,
    outline: str,
    *,
    cut: int = 7,
) -> None:
    """切角矩形按钮（终端感，完整可见）。"""
    c = max(3, min(cut, (x2 - x1) // 4, (y2 - y1) // 4))
    pts = [
        x1 + c,
        y1,
        x2 - c,
        y1,
        x2,
        y1 + c,
        x2,
        y2 - c,
        x2 - c,
        y2,
        x1 + c,
        y2,
        x1,
        y2 - c,
        x1,
        y1 + c,
    ]
    canvas.create_polygon(pts, fill=fill, outline=outline, width=1, smooth=False)
    # 左上角高亮短线
    canvas.create_line(x1 + c, y1 + 1, x1 + c + 10, y1 + 1, fill=outline, width=1)


class SoftButton(tk.Frame):
    """切角霓虹按钮：兼容 pack / configure(state/bg/fg/text)。"""

    def __init__(
        self,
        parent: tk.Misc,
        text: str,
        command,
        *,
        accent: bool = False,
        small: bool = False,
        ghost: bool = False,
    ) -> None:
        try:
            parent_bg = str(parent.cget("bg"))  # type: ignore[attr-defined]
        except Exception:
            parent_bg = COLORS["bg"]
        super().__init__(parent, bg=parent_bg, highlightthickness=0, bd=0)

        self._command = command
        self._accent = accent
        self._ghost = ghost
        self._small = small
        self._text = text
        self._state = "normal"
        self._hover = False
        self._parent_bg = parent_bg

        if accent:
            self._fg, self._bg = COLORS["accent_ink"], COLORS["accent"]
            self._outline = COLORS["accent"]
            self._bg_hover = COLORS["accent_dim"]
            self._outline_hover = COLORS["ok"]
        elif ghost:
            self._fg, self._bg = COLORS["muted"], parent_bg
            self._outline = COLORS["border"]
            self._bg_hover = COLORS["panel2"]
            self._outline_hover = COLORS["accent"]
        else:
            self._fg, self._bg = COLORS["accent"], COLORS["btn"]
            self._outline = COLORS["border"]
            self._bg_hover = COLORS["btn_active"]
            self._outline_hover = COLORS["accent"]

        pad_x = 14 if small else 18
        pad_y = 4 if small else 7
        size = 9 if small else 10
        self._tkfont = tkfont.Font(family=FONT_UI, size=size, weight="bold")
        probe = f"▸ {text}" if accent else (text if ghost else f"› {text}")
        tw = max(self._tkfont.measure(probe), 28)
        th = max(self._tkfont.metrics("linespace"), 14)

        # 勿用 _w/_h：会覆盖 Tk 内部路径
        self._bw = tw + pad_x * 2
        self._bh = th + pad_y * 2

        self._canvas = tk.Canvas(
            self,
            width=self._bw,
            height=self._bh,
            bg=parent_bg,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self._canvas.pack()
        self._redraw()

        for w in (self, self._canvas):
            w.bind("<Enter>", self._on_enter)
            w.bind("<Leave>", self._on_leave)
            w.bind("<Button-1>", self._on_click)

    def _label_text(self) -> str:
        if self._accent:
            return f"▸ {self._text}"
        if self._ghost:
            return self._text
        return f"› {self._text}"

    def _redraw(self) -> None:
        c = self._canvas
        c.delete("all")
        disabled = self._state == "disabled"
        if disabled:
            fill, outline, fg = COLORS["panel2"], COLORS["faint"], COLORS["faint"]
        elif self._hover:
            fill = self._bg_hover
            outline = self._outline_hover
            fg = self._fg if self._accent else COLORS["accent"]
        else:
            fill, outline, fg = self._bg, self._outline, self._fg
        _draw_cyber_btn(c, 1, 1, self._bw - 2, self._bh - 2, fill, outline)
        c.create_text(
            self._bw // 2,
            self._bh // 2,
            text=self._label_text(),
            fill=fg,
            font=self._tkfont,
        )
        c.configure(cursor="" if disabled else "hand2")

    def _on_enter(self, _e=None) -> None:
        self._hover = True
        self._redraw()

    def _on_leave(self, _e=None) -> None:
        self._hover = False
        self._redraw()

    def _on_click(self, _e=None) -> None:
        if self._state == "disabled":
            return
        if callable(self._command):
            self._command()

    def configure(self, cnf=None, **kw):  # type: ignore[override]
        if cnf:
            kw = {**(cnf if isinstance(cnf, dict) else {}), **kw}
        dirty = False
        if "state" in kw:
            self._state = str(kw.pop("state"))
            dirty = True
        if "text" in kw:
            self._text = str(kw.pop("text"))
            dirty = True
        if "bg" in kw:
            self._bg = str(kw.pop("bg"))
            dirty = True
        if "fg" in kw:
            self._fg = str(kw.pop("fg"))
            dirty = True
        if "command" in kw:
            self._command = kw.pop("command")
        if dirty:
            self._redraw()
        if kw:
            return super().configure(**kw)
        return None

    config = configure  # type: ignore[assignment]

    def cget(self, key: str):  # type: ignore[override]
        if key == "state":
            return self._state
        if key == "text":
            return self._text
        if key == "bg":
            return self._bg
        if key == "fg":
            return self._fg
        return super().cget(key)


def button(
    parent: tk.Misc,
    text: str,
    command,
    *,
    accent: bool = False,
    small: bool = False,
    ghost: bool = False,
) -> SoftButton:
    return SoftButton(parent, text, command, accent=accent, small=small, ghost=ghost)


def panel(parent: tk.Misc, *, pad: int = 0) -> tk.Frame:
    f = tk.Frame(
        parent,
        bg=COLORS["panel"],
        highlightbackground=COLORS["border"],
        highlightthickness=1,
    )
    if pad:
        inner = tk.Frame(f, bg=COLORS["panel"])
        inner.pack(fill="both", expand=True, padx=pad, pady=pad)
        return inner
    return f


def divider(parent: tk.Misc) -> tk.Frame:
    line = tk.Frame(parent, bg=COLORS["accent"], height=1)
    line.pack(fill="x", pady=10)
    return line


def step_bar(parent: tk.Misc, current: int, steps: tuple[str, ...] = ("选择", "登录", "控制台")) -> tk.Frame:
    """终端风格步骤：01 SELECT › 02 …"""
    wrap = tk.Frame(parent, bg=COLORS["bg"])
    wrap.pack(fill="x", pady=(0, 12))
    row = tk.Frame(wrap, bg=COLORS["bg"])
    row.pack(anchor="w")

    for i, name in enumerate(steps, start=1):
        active = i == current
        done = i < current
        code = f"{i:02d}"
        if active:
            chip = tk.Label(
                row,
                text=f" {code} ",
                font=mono(9),
                fg=COLORS["accent_ink"],
                bg=COLORS["accent"],
                padx=2,
                pady=1,
            )
            chip.pack(side="left")
            tk.Label(
                row,
                text=f" {name.upper() if name.isascii() else name} ",
                font=font(9, bold=True),
                fg=COLORS["accent"],
                bg=COLORS["bg"],
            ).pack(side="left")
        else:
            mark = "✓" if done else "·"
            fg = COLORS["muted"] if done else COLORS["faint"]
            tk.Label(
                row,
                text=f" {code}{mark}{name} ",
                font=font(9),
                fg=fg,
                bg=COLORS["bg"],
            ).pack(side="left")
        if i < len(steps):
            tk.Label(row, text=" › ", font=mono(9), fg=COLORS["faint"], bg=COLORS["bg"]).pack(
                side="left"
            )
    return wrap


def page_header(parent: tk.Misc, title: str, subtitle: str = "") -> tk.Frame:
    head = tk.Frame(parent, bg=COLORS["bg"])
    head.pack(fill="x", pady=(0, 6))
    bar = tk.Frame(head, bg=COLORS["accent"], width=3)
    bar.pack(side="left", fill="y", padx=(0, 12))
    texts = tk.Frame(head, bg=COLORS["bg"])
    texts.pack(side="left", fill="x", expand=True)
    tk.Label(
        texts,
        text=f">> {title}",
        font=font(14, bold=True),
        fg=COLORS["accent"],
        bg=COLORS["bg"],
        anchor="w",
    ).pack(anchor="w")
    if subtitle:
        tk.Label(
            texts,
            text=f"// {subtitle}",
            font=font(9),
            fg=COLORS["muted"],
            bg=COLORS["bg"],
            anchor="w",
            wraplength=460,
            justify="left",
        ).pack(anchor="w", pady=(4, 0))
    return head


def status_banner(parent: tk.Misc, var: tk.StringVar, *, kind: str = "warn") -> tk.Label:
    fg = {"ok": COLORS["ok"], "bad": COLORS["bad"], "warn": COLORS["warn"], "muted": COLORS["muted"]}.get(
        kind, COLORS["warn"]
    )
    return tk.Label(
        parent,
        textvariable=var,
        font=mono(9),
        fg=fg,
        bg=COLORS["panel2"],
        anchor="w",
        justify="left",
        wraplength=460,
        padx=12,
        pady=8,
        highlightbackground=COLORS["border"],
        highlightthickness=1,
    )


def section_title(parent: tk.Misc, text: str) -> tk.Label:
    return label(parent, f"// {text}", size=9, muted=True, bold=True, fg=COLORS["accent"])
