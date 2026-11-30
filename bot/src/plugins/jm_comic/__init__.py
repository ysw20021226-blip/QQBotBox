"""群内 jmv / jm 触发：执行本机 CLI，下载图集合成长图并 @ 触发者。"""

from __future__ import annotations

import asyncio
import json
import os
import random
import re
import shutil
import subprocess
import tempfile
import time
from datetime import datetime
from pathlib import Path

from nonebot import get_bot, logger, on_fullmatch, on_regex, require
from nonebot.adapters.onebot.v11 import (
    Bot,
    GroupMessageEvent,
    Message,
    MessageEvent,
    MessageSegment,
)
from nonebot.plugin import PluginMetadata
from PIL import Image, ImageDraw, ImageFont

require("nonebot_plugin_apscheduler")
from nonebot_plugin_apscheduler import scheduler  # noqa: E402

from ..group_scope import load_scope, make_jm_rule
from ..group_scope.switches import is_group_enabled

__plugin_meta__ = PluginMetadata(
    name="jm_comic",
    description="jmv 查车详情；jm 下载并拼长图；xp 标签偏好",
    usage="jm帮助 / jmv350234 / jm350234 / xp记录",
    type="application",
)

# 项目根目录（bot 的上一级）：下载产物落在此处
ROOT_DIR = Path(__file__).resolve().parents[4]
WORK_DIR = ROOT_DIR
CACHE_DIR = ROOT_DIR / "bot" / "data" / "jm_comic_cache"
COVER_DIR = CACHE_DIR / "covers"
# NapCat highway 对含中文路径不稳定，发图前拷到纯英文临时目录
SEND_STAGE_ROOT = Path(tempfile.gettempdir()) / "jm_qq_bot"
XP_PATH = ROOT_DIR / "bot" / "data" / "jm_xp.json"
ALBUM_INDEX_PATH = ROOT_DIR / "bot" / "data" / "jm_album_index.json"

# 根目录图集文件夹上限（不含 bot/napcat 等工程目录）
MAX_ALBUM_DIRS = 5
PROTECTED_DIR_NAMES = frozenset(
    {
        "bot",
        "gsuid_core",
        "napcat",
        "manager",
        ".cursor",
        ".git",
        ".vscode",
        ".idea",
        "node_modules",
        "__pycache__",
        "data",
        "logs",
    }
)

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}
# 单张长图上限，避免 QQ / NapCat 拒绝过大文件 / 转发超时
MAX_WIDTH = 1080
MAX_CHUNK_HEIGHT = 8000
JPEG_QUALITY = 72
CMD_TIMEOUT_SEC = 600
# 合并转发：张数上限为主；体积上限放宽，避免「一次只出三四张」
FORWARD_IMAGES_PER_MSG = 12
FORWARD_MAX_BYTES_PER_MSG = 24 * 1024 * 1024
FORWARD_BATCH_GAP_SEC = 1.8
FORWARD_API_TIMEOUT_SEC = 90.0
# 合并转发失败后，普通发图每条最多几张
NATIVE_IMAGES_PER_MSG = 4

_lock = asyncio.Lock()
_busy = False
_busy_since: float = 0.0
# 下载/拼图超时 600s，锁再多留 2 分钟防永久卡死
BUSY_TIMEOUT_SEC = CMD_TIMEOUT_SEC + 120
_xp_lock = asyncio.Lock()

JM_HELP_TEXT = """\
【JM 帮助】
jmv <车号> — 查详情（评论若干；封面稍后单独发）
jm <车号> — 下载该话并转发（连载只下当前话，其他话用章节 id）
jm搜 <关键词> — 按名字搜索（5条）
jm日榜 — 今日排行 Top10（附封面预览拼图）
xp记录 — 看自己的标签偏好
查询群友xp@成员 — 看对方偏好
"""

DAY_RANK_LIMIT = 10
# 日榜预览拼图：5 列 × 2 行
DAY_RANK_PREVIEW_COLS = 5
DAY_RANK_PREVIEW_CELL_W = 216
DAY_RANK_PREVIEW_CELL_H = 300
DAY_RANK_PREVIEW_GAP = 8
DAY_RANK_PREVIEW_JPEG = 78
# 日榜/搜索标题：0 表示不截断（完整显示）
LIST_TITLE_MAX_LEN = 0
JMV_COMMENT_LIMIT = 5
JMV_COMMENT_WAIT_SEC = 20
JMV_COVER_WAIT_SEC = 90
DAY_RANK_OPENERS = (
    "该打起床叫了，今日 Top10 送到：",
    "早啊，先看一眼今天的榜，再决定醒不醒：",
    "日榜热乎的，趁枕头还没吸走你：",
    "早上好，今日车速提醒：",
    "闹钟响了？先刷完这榜再睡回笼：",
)
def _qq_set_from_switches(key: str) -> frozenset[int]:
    """从 bot/data/service_switches.json 读 QQ 集合（发布默认空，本机自行配置）。"""
    try:
        from src.plugins.group_scope.switches import load_switches

        raw = load_switches().get(key) or []
        out: set[int] = set()
        for x in raw:
            s = str(x).strip()
            if s.isdigit():
                out.add(int(s))
        return frozenset(out)
    except Exception:
        return frozenset()


# 高级权限 / 吐槽名单：读 service_switches.json（发布默认空；本机自行配置）
def _xp_privileged_users() -> frozenset[int]:
    return _qq_set_from_switches("xp_privileged_users")


def _jm_roast_users() -> frozenset[int]:
    return _qq_set_from_switches("jm_roast_users")


# 兼容旧引用名（每次取值时热读配置）
class _HotQQSet:
    def __init__(self, loader) -> None:
        self._loader = loader

    def __contains__(self, item) -> bool:  # noqa: ANN001
        return item in self._loader()


XP_PRIVILEGED_USERS = _HotQQSet(_xp_privileged_users)
JM_ROAST_USERS = _HotQQSet(_jm_roast_users)
JM_ROAST_TAG = "巨乳"
JM_ROAST_TONES = ("扫码", "48", "牛福", "春暖")
JM_ROAST_NAMES = ("龚处", "共处", "g8")
JM_ROAST_ACTIONS = (
    "又在看大耐",
    "尼斯栾宁",
    "泥滂里",
    "喜欢吃猪肉",
    "吃肥肉",
    "爱开坦克",
    "看私募大奶",
)

_jm_rule = make_jm_rule()

# 帮助 / xp / 日榜 优先于 jm 正文
jm_help_matcher = on_fullmatch(
    ("jm帮助", "jm 帮助"), priority=-2, block=True, rule=_jm_rule
)
xp_matcher = on_fullmatch(
    ("xp记录", "jm xp", "jmxp"), priority=-2, block=True, rule=_jm_rule
)
query_peer_xp_matcher = on_regex(
    r"^查询群友xp", priority=-2, block=True, rule=_jm_rule
)
day_rank_matcher = on_fullmatch(
    ("jm日榜", "jm 日榜", "jm每日top", "每日top"),
    priority=-2,
    block=True,
    rule=_jm_rule,
)
search_matcher = on_regex(
    r"^jm(?:搜|搜索)\s*(.+)$",
    priority=-2,
    block=True,
    rule=_jm_rule,
)
# jmv / jm 抢在 GenshinUID(priority=0) 之前
jmv_matcher = on_regex(r"^jmv\s*.+$", priority=-1, block=True, rule=_jm_rule)
jm_matcher = on_regex(r"^jm(?!v)\s*.+$", priority=-1, block=True, rule=_jm_rule)


def _plain_text(event: MessageEvent) -> str:
    """取出消息纯文本并去掉首尾空白。"""
    return (event.get_plaintext() or "").strip()


def _event_group_id(event: MessageEvent) -> int:
    """群消息返回群号；私聊返回 0（xp 仍按 QQ 号互通）。"""
    return int(getattr(event, "group_id", 0) or 0)

def _build_jmv_cmd(text: str) -> list[str] | None:
    """
    jmv 触发：与本机 CLI 一致，附加 -y 跳过「按回车关闭」。

    例：群消息 jmv 350234 / jmv350谁还没看过234
    → ["jmv", "-y", "350234"] / ["jmv", "-y", "350谁还没看过234"]

    @param text 群消息纯文本
    @returns argv 列表；不合法时返回 None
    """
    m = re.match(r"^jmv\s*(.+)$", text, flags=re.DOTALL)
    if not m:
        return None
    rest = m.group(1).strip()
    if not rest:
        return None
    # -y 必须带上，否则会卡在「请按回车键关闭窗口」
    return ["jmv", "-y", rest]


def _build_jm_cmd(text: str) -> list[str] | None:
    """
    jm 触发：jmcomic + 从后续内容抽出的纯数字。

    实际下载前会在 _resolve_jm_download_argv 里改成 p{{id}}（按章节下）。

    @param text 群消息纯文本（形如 jm350234）
    @returns argv 列表；无数字时返回 None
    """
    if not text.startswith("jm") or text.startswith("jmv"):
        return None
    # 排除帮助 / xp 指令（应由 fullmatch 处理）
    rest = text[2:].strip()
    if rest.startswith("搜") or rest.startswith("搜索"):
        return None
    if rest in {"帮助", "xp", "XP", "日榜", "每日top"} or text in {
        "jm帮助",
        "jm 帮助",
        "jm xp",
        "jmxp",
        "xp记录",
        "jm日榜",
        "jm 日榜",
        "jm每日top",
        "每日top",
    }:
        return None
    digits = "".join(re.findall(r"\d+", rest))
    if not digits:
        return None
    return ["jmcomic", digits]


def _probe_album_episodes(jm_id: str) -> list[tuple[str, str, str]]:
    """
    查询专辑章节列表。

    @param jm_id 专辑或章节 id
    @returns [(photo_id, index, name), ...]；失败返回空列表
    """
    script = (
        "import json\n"
        "from jmcomic import JmOption\n"
        f"aid = {jm_id!r}\n"
        "cl = JmOption.default().new_jm_client()\n"
        "album = cl.get_album_detail(aid)\n"
        "rows = [[str(pid), str(idx), str(name or '')] for pid, idx, name in album.episode_list]\n"
        # ensure_ascii=True：纯 ASCII JSON，跨 GBK/UTF-8 管道都不烂码
        "print(json.dumps(rows, ensure_ascii=True))\n"
    )
    py = _jmcomic_python()
    proc = subprocess.run(
        [py, "-c", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        cwd=str(WORK_DIR),
        env=_jmcomic_subprocess_env(),
    )
    lines = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
    payload = None
    for ln in reversed(lines):
        if ln.startswith("["):
            payload = ln
            break
    if not payload:
        return []
    try:
        rows = json.loads(payload)
    except json.JSONDecodeError:
        return []
    out: list[tuple[str, str, str]] = []
    for row in rows:
        if not isinstance(row, list) or len(row) < 2:
            continue
        out.append((str(row[0]), str(row[1]), str(row[2]) if len(row) > 2 else ""))
    return out


def _resolve_jm_download_argv(argv: list[str]) -> tuple[list[str], str | None]:
    """
    将 jmcomic 专辑下载改为按章节（photo）下载，避免连载一次拉全部分话却只发出一话。

    @param argv 如 [\"jmcomic\", \"474533\"]
    @returns (实际 argv, 连载提示文案或 None)
    """
    if len(argv) < 2 or argv[0] != "jmcomic":
        return argv, None
    raw = str(argv[1]).strip()
    if raw.lower().startswith("p") and raw[1:].isdigit():
        return argv, None

    jm_id = "".join(re.findall(r"\d+", raw)) or raw
    if not jm_id.isdigit():
        return argv, None

    episodes = _probe_album_episodes(jm_id)
    # 一律按 photo 下，保证只拿当前话
    new_argv = ["jmcomic", f"p{jm_id}"]
    if len(episodes) <= 1:
        return new_argv, None

    cur_i = 1
    cur_name = ""
    for i, (pid, _idx, name) in enumerate(episodes, start=1):
        if pid == jm_id:
            cur_i = i
            cur_name = name
            break
    name_part = f"（{cur_name}）" if cur_name else ""
    tip = f"连载共 {len(episodes)} 话，本次只发第 {cur_i} 话{name_part} id:{jm_id}"
    if cur_i < len(episodes):
        nxt = episodes[cur_i][0]
        tip += f"；下一话可 jm{nxt}"
    tip += "。其他话请用章节 id（见 jmv 目录）"
    return new_argv, tip


def _jmcomic_python() -> str:
    """返回装有 jmcomic 的 Python（优先 bot/.venv，再 PATH 上的 jmv）。"""
    # bot/src/plugins/jm_comic → 仓库 bot/
    bot_root = Path(__file__).resolve().parents[3]
    venv_scripts = bot_root / ".venv" / "Scripts"
    venv_jmv = venv_scripts / ("jmv.exe" if os.name == "nt" else "jmv")
    venv_py = bot_root / ".venv" / ("Scripts" if os.name == "nt" else "bin") / (
        "python.exe" if os.name == "nt" else "python"
    )
    if venv_jmv.exists() and venv_py.exists():
        return str(venv_py)
    jmv = shutil.which("jmv")
    if jmv:
        scripts = Path(jmv).resolve().parent
        for name in ("python.exe", "python"):
            py = scripts.parent / name
            if py.exists():
                return str(py)
    if venv_py.exists():
        return str(venv_py)
    return "python"


def _jmcomic_subprocess_env() -> dict[str, str]:
    """Windows 下强制子进程 UTF-8，避免 rich/jmv 打印 ✓ 时被 GBK 控制台炸掉。"""
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    # 关掉彩色/legacy Win32 控制台渲染，stdout 走普通管道文本
    env["NO_COLOR"] = "1"
    env["TERM"] = "dumb"
    env.pop("WT_SESSION", None)
    return env


def _decode_cli_output(raw: bytes) -> str:
    """解码 CLI 输出：优先 UTF-8，再试 GBK（Windows 控制台常见）。"""
    if not raw:
        return ""
    for enc in ("utf-8", "gbk", "cp936"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _fetch_day_ranking(limit: int = DAY_RANK_LIMIT) -> list[tuple[str, str]]:
    """
    拉取禁漫每日排行。

    @param limit 条数
    @returns [(album_id, title), ...]
    """
    script = (
        "import json\n"
        "from jmcomic import JmOption\n"
        "cl = JmOption.default().new_jm_client()\n"
        "page = cl.day_ranking(1)\n"
        f"lim = {int(limit)}\n"
        "rows = []\n"
        "for aid, title in page:\n"
        "    rows.append([str(aid), str(title)])\n"
        "    if len(rows) >= lim:\n"
        "        break\n"
        "print(json.dumps(rows, ensure_ascii=True))\n"
    )
    py = _jmcomic_python()
    proc = subprocess.run(
        [py, "-c", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
        cwd=str(WORK_DIR),
        env=_jmcomic_subprocess_env(),
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(err[-500:] if err else f"exit={proc.returncode}")
    # stdout 可能混有日志，取最后一行 JSON
    lines = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
    payload = None
    for ln in reversed(lines):
        if ln.startswith("["):
            payload = ln
            break
    if not payload:
        raise RuntimeError("日榜无数据")
    rows = json.loads(payload)
    return [(str(a), str(t)) for a, t in rows]


def _format_list_title(title: str) -> str:
    """日榜/搜索用标题：去换行；可选截断。"""
    t = title.replace("\n", " ").strip()
    if LIST_TITLE_MAX_LEN > 0 and len(t) > LIST_TITLE_MAX_LEN:
        return t[:LIST_TITLE_MAX_LEN] + "…"
    return t


def _format_day_rank(rows: list[tuple[str, str]], *, opener: str | None = None) -> str:
    """格式化日榜文本。"""
    if not rows:
        return "今日排行暂无数据"
    lines: list[str] = []
    if opener:
        lines.append(opener)
    lines.append("【JM 今日排行 Top10】")
    for i, (aid, title) in enumerate(rows, start=1):
        lines.append(f"{i}. {aid} {_format_list_title(title)}")
    lines.append("jmv车号 / jm车号 可查或下")
    return "\n".join(lines)


def _download_day_rank_covers(album_ids: list[str]) -> dict[str, Path]:
    """
    批量下载日榜封面到缓存（已有缓存则复用）。

    @param album_ids 车号列表
    @returns {album_id: cover_path}
    """
    COVER_DIR.mkdir(parents=True, exist_ok=True)
    result: dict[str, Path] = {}
    need: list[str] = []
    for aid in album_ids:
        aid = str(aid).strip()
        if not aid:
            continue
        path = COVER_DIR / f"{aid}.jpg"
        if path.exists() and path.stat().st_size > 0:
            result[aid] = path
        else:
            need.append(aid)
    if not need:
        return result

    # 单次子进程连下，避免 10 次冷启动
    mapping = {aid: str(COVER_DIR / f"{aid}.jpg") for aid in need}
    script = (
        "import json\n"
        "from pathlib import Path\n"
        "from jmcomic import JmOption\n"
        f"mapping = {json.dumps(mapping, ensure_ascii=True)}\n"
        "cl = JmOption.default().new_jm_client()\n"
        "ok = {}\n"
        "for aid, path in mapping.items():\n"
        "    p = Path(path)\n"
        "    p.parent.mkdir(parents=True, exist_ok=True)\n"
        "    try:\n"
        "        cl.download_album_cover(aid, str(p))\n"
        "        ok[aid] = bool(p.exists() and p.stat().st_size > 0)\n"
        "    except Exception as e:\n"
        "        ok[aid] = False\n"
        "print(json.dumps(ok, ensure_ascii=True))\n"
    )
    py = _jmcomic_python()
    try:
        proc = subprocess.run(
            [py, "-c", script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
            cwd=str(WORK_DIR),
            env=_jmcomic_subprocess_env(),
        )
    except Exception as e:
        logger.warning(f"[jm_comic] 日榜封面批量下载异常: {e}")
        return result

    for aid in need:
        path = COVER_DIR / f"{aid}.jpg"
        if path.exists() and path.stat().st_size > 0:
            result[aid] = path
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        logger.warning(f"[jm_comic] 日榜封面下载部分失败: {(err or '')[-200:]}")
    return result


def _rank_preview_font(size: int = 36) -> ImageFont.ImageFont:
    """日榜角标字体（优先微软雅黑）。"""
    for name in ("msyh.ttc", "msyhbd.ttc", "msyh.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _compose_day_rank_preview(
    rows: list[tuple[str, str]], covers: dict[str, Path]
) -> Path | None:
    """
    把日榜封面拼成一张预览图（5×2），角标写名次。

    @returns 暂存目录下的 JPEG 路径；无可拼封面时返回 None
    """
    if not rows:
        return None
    cell_w = DAY_RANK_PREVIEW_CELL_W
    cell_h = DAY_RANK_PREVIEW_CELL_H
    gap = DAY_RANK_PREVIEW_GAP
    cols = DAY_RANK_PREVIEW_COLS
    n = len(rows)
    rows_n = (n + cols - 1) // cols
    canvas_w = cols * cell_w + (cols + 1) * gap
    canvas_h = rows_n * cell_h + (rows_n + 1) * gap
    canvas = Image.new("RGB", (canvas_w, canvas_h), (28, 28, 32))
    draw = ImageDraw.Draw(canvas)
    font = _rank_preview_font(34)
    id_font = _rank_preview_font(18)
    placed = 0

    for i, (aid, _title) in enumerate(rows):
        r, c = divmod(i, cols)
        x0 = gap + c * (cell_w + gap)
        y0 = gap + r * (cell_h + gap)
        cover = covers.get(str(aid))
        cell = Image.new("RGB", (cell_w, cell_h), (48, 48, 54))
        if cover and cover.exists():
            try:
                with Image.open(cover) as im:
                    im = im.convert("RGB")
                    # cover fit：铺满格子，居中裁切
                    scale = max(cell_w / im.width, cell_h / im.height)
                    nw = max(1, int(im.width * scale))
                    nh = max(1, int(im.height * scale))
                    im = im.resize((nw, nh), Image.Resampling.LANCZOS)
                    left = max(0, (nw - cell_w) // 2)
                    top = max(0, (nh - cell_h) // 2)
                    im = im.crop((left, top, left + cell_w, top + cell_h))
                    cell.paste(im, (0, 0))
                    placed += 1
            except Exception as e:
                logger.debug(f"[jm_comic] 日榜封面读失败 {aid}: {e}")
        canvas.paste(cell, (x0, y0))
        # 名次角标
        badge = f"#{i + 1}"
        draw.rectangle((x0, y0, x0 + 56, y0 + 36), fill=(0, 0, 0))
        draw.text((x0 + 6, y0 + 2), badge, fill=(255, 220, 80), font=font)
        # 底部车号条
        bar_y = y0 + cell_h - 28
        draw.rectangle((x0, bar_y, x0 + cell_w, y0 + cell_h), fill=(0, 0, 0))
        draw.text((x0 + 6, bar_y + 4), str(aid), fill=(230, 230, 230), font=id_font)

    if placed == 0:
        return None

    SEND_STAGE_ROOT.mkdir(parents=True, exist_ok=True)
    out = SEND_STAGE_ROOT / f"day_rank_{int(time.time())}.jpg"
    canvas.save(out, format="JPEG", quality=DAY_RANK_PREVIEW_JPEG, optimize=True)
    return out


def _prepare_day_rank_preview(rows: list[tuple[str, str]]) -> Path | None:
    """拉封面并拼预览图（供线程池调用）。"""
    ids = [aid for aid, _ in rows]
    covers = _download_day_rank_covers(ids)
    return _compose_day_rank_preview(rows, covers)


def _fetch_search(keyword: str, limit: int = 5) -> list[tuple[str, str]]:
    """
    按关键词搜索本子。

    @param keyword 名字/关键词
    @param limit 条数
    @returns [(album_id, title), ...]
    """
    kw = keyword.strip()
    if not kw:
        raise ValueError("关键词为空")
    # 交给子进程，避免在 bot venv 里依赖 jmcomic
    script = (
        "import json\n"
        "from jmcomic import JmOption\n"
        f"kw = {kw!r}\n"
        "cl = JmOption.default().new_jm_client()\n"
        "page = cl.search_site(search_query=kw, page=1)\n"
        f"lim = {int(limit)}\n"
        "rows = []\n"
        "for aid, title in page:\n"
        "    rows.append([str(aid), str(title)])\n"
        "    if len(rows) >= lim:\n"
        "        break\n"
        "print(json.dumps(rows, ensure_ascii=True))\n"
    )
    py = _jmcomic_python()
    proc = subprocess.run(
        [py, "-c", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
        cwd=str(WORK_DIR),
        env=_jmcomic_subprocess_env(),
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(err[-500:] if err else f"exit={proc.returncode}")
    lines = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
    payload = None
    for ln in reversed(lines):
        if ln.startswith("["):
            payload = ln
            break
    if not payload:
        raise RuntimeError("搜索无结果")
    rows = json.loads(payload)
    return [(str(a), str(t)) for a, t in rows]


def _format_search(keyword: str, rows: list[tuple[str, str]]) -> str:
    """格式化搜索结果。"""
    if not rows:
        return f"没搜到和「{keyword}」相关的本子"
    lines = [f"【搜索：{keyword}】"]
    for i, (aid, title) in enumerate(rows, start=1):
        lines.append(f"{i}. {aid} {_format_list_title(title)}")
    lines.append("jmv车号 / jm车号 可查或下")
    return "\n".join(lines)


def _load_xp() -> dict:
    """读取 xp 记录 JSON。"""
    if not XP_PATH.exists():
        return {}
    try:
        return json.loads(XP_PATH.read_text(encoding="utf-8"))
    except Exception:
        logger.warning("[jm_comic] xp 文件损坏，将重建")
        return {}


def _save_xp(data: dict) -> None:
    """写入 xp 记录 JSON。"""
    XP_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = XP_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(XP_PATH)


def _extract_jmv_meta(log_text: str) -> dict:
    """
    从 jmv 输出中提取 album_id / 标题 / 标签。

    @param log_text jmv stdout
    @returns {"album_id", "title", "tags"}
    """
    album_id: str | None = None
    title: str | None = None
    tags: list[str] = []

    for raw in log_text.splitlines():
        s = raw.strip()
        if not s:
            continue
        if ("🆔" in s or "ID" in s) and album_id is None:
            m = re.search(r"JM\s*(\d+)", s, flags=re.IGNORECASE)
            if m:
                album_id = m.group(1)
            else:
                m = re.search(r"(\d{3,})", s)
                if m:
                    album_id = m.group(1)
        if "📖" in s and "标题" in s and title is None:
            title = re.split(r"[:：]", s, maxsplit=1)[-1].strip()
        if "🏷️" in s and "标签" in s:
            part = re.split(r"[:：]", s, maxsplit=1)[-1]
            tags = [t.strip() for t in re.split(r"[,，、/|]", part) if t.strip()]

    return {"album_id": album_id, "title": title, "tags": tags}


async def _record_xp(user_id: int, group_id: int, meta: dict) -> None:
    """
    写入成员 xp：按本子去重，累加标签计数。

    @param user_id QQ 号
    @param group_id 群号
    @param meta _extract_jmv_meta 的结果
    """
    album_id = meta.get("album_id")
    tags = meta.get("tags") or []
    if not album_id and not tags:
        return

    async with _xp_lock:
        data = await asyncio.to_thread(_load_xp)
        key = str(user_id)
        user = data.setdefault(
            key,
            {
                "tags": {},
                "seen_albums": [],
                "view_count": 0,
                "last_group": str(group_id),
            },
        )
        seen = list(user.get("seen_albums") or [])
        if album_id and album_id in seen:
            # 同本子不重复计标签，只刷新时间
            user["last_group"] = str(group_id)
            user["updated_at"] = datetime.now().isoformat(timespec="seconds")
            await asyncio.to_thread(_save_xp, data)
            return

        if album_id:
            seen.append(album_id)
            user["seen_albums"] = seen[-500:]
        tag_map: dict[str, int] = dict(user.get("tags") or {})
        for t in tags:
            tag_map[t] = int(tag_map.get(t, 0)) + 1
        user["tags"] = tag_map
        user["view_count"] = int(user.get("view_count", 0)) + 1
        user["last_group"] = str(group_id)
        user["updated_at"] = datetime.now().isoformat(timespec="seconds")
        if meta.get("title"):
            user["last_title"] = meta["title"]
        data[key] = user
        await asyncio.to_thread(_save_xp, data)
        logger.info(
            f"[jm_comic] xp 更新 uid={user_id} album={album_id} tags={tags}"
        )


async def _silent_jmv_and_record(user_id: int, group_id: int, query: str) -> dict:
    """
    静默执行 jmv -y，写入 xp，返回 meta（供趣味吐槽等使用）。

    @returns {"album_id", "title", "tags"}；失败时 tags 可能为空
    """
    meta: dict = {"album_id": None, "title": None, "tags": []}
    try:
        code, log_text = await _run_cli(["jmv", "-y", query])
        if code != 0:
            logger.warning(f"[jm_comic] 静默 jmv 失败 code={code}")
        meta = _extract_jmv_meta(log_text)
        if not meta.get("album_id"):
            digits = "".join(re.findall(r"\d+", query))
            if digits:
                meta["album_id"] = digits
        await _record_xp(user_id, group_id, meta)
    except Exception:
        logger.exception("[jm_comic] 静默 jmv/xp 失败")
    return meta


def _build_jm_roast_line() -> str:
    """生成「语气词+称呼+行为」趣味短句。"""
    return (
        f"{random.choice(JM_ROAST_TONES)}"
        f"{random.choice(JM_ROAST_NAMES)}"
        f"{random.choice(JM_ROAST_ACTIONS)}"
    )


def _maybe_jm_roast(user_id: int, tags: list[str] | None) -> str | None:
    """
    指定账号且标签含巨乳时返回吐槽句，否则 None。

    @param user_id 触发者 QQ
    @param tags 本子标签
    """
    if user_id not in JM_ROAST_USERS:
        return None
    tag_set = {str(t).strip() for t in (tags or []) if t}
    if JM_ROAST_TAG not in tag_set:
        return None
    return _build_jm_roast_line()


def _format_xp(user_id: int, *, title: str | None = None) -> str:
    """生成某人的 xp 文本。"""
    data = _load_xp()
    user = data.get(str(user_id))
    head = title or "【你的 XP 记录】"
    if not user or not user.get("tags"):
        return f"{head}\n暂无记录。"

    tags: dict[str, int] = user.get("tags") or {}
    ranked = sorted(tags.items(), key=lambda x: (-x[1], x[0]))
    top = ranked[:20]
    lines = [
        head,
        f"看过本子：{user.get('view_count', 0)} 部",
        f"标签偏好 Top {len(top)}：",
    ]
    for i, (name, cnt) in enumerate(top, start=1):
        lines.append(f"  {i}. {name} ×{cnt}")
    if len(ranked) > 20:
        lines.append(f"  …其余 {len(ranked) - 20} 个标签已省略")
    return "\n".join(lines)


def _extract_at_qq(event: MessageEvent) -> int | None:
    """从消息中取出第一个 @ 的 QQ（忽略 @全体）。"""
    for seg in event.get_message():
        if seg.type != "at":
            continue
        qq = str(seg.data.get("qq", "")).strip()
        if not qq or qq.lower() == "all":
            continue
        try:
            return int(qq)
        except ValueError:
            continue
    return None


def _snapshot_dirs(base: Path) -> dict[str, float]:
    """记录根目录下一级目录名及其 mtime。"""
    result: dict[str, float] = {}
    if not base.is_dir():
        return result
    for p in base.iterdir():
        if p.is_dir():
            try:
                result[p.name] = p.stat().st_mtime
            except OSError:
                continue
    return result


def _find_new_album_dir(base: Path, before: dict[str, float], since: float) -> Path | None:
    """
    在命令执行后定位新产生（或明显更新）且含图片的目录。

    优先新建目录；否则取 since 之后 mtime 更新且含图的目录。
    """
    after = _snapshot_dirs(base)
    candidates: list[tuple[float, Path]] = []

    for name, mtime in after.items():
        path = base / name
        if name not in before:
            if _collect_images(path):
                candidates.append((mtime, path))
        elif mtime > since - 1 and mtime > before.get(name, 0):
            if _collect_images(path):
                candidates.append((mtime, path))

    if not candidates:
        # 兜底：扫描一级目录里，命令开始后新建/更新的含图目录
        for path in base.iterdir():
            if not path.is_dir():
                continue
            try:
                mtime = path.stat().st_mtime
            except OSError:
                continue
            if mtime >= since - 2 and _collect_images(path):
                candidates.append((mtime, path))

    if not candidates:
        return None
    candidates.sort(key=lambda x: x[0], reverse=True)
    return candidates[0][1]


def _load_album_index() -> dict:
    """读取车号 → 本机目录索引。"""
    if not ALBUM_INDEX_PATH.exists():
        return {}
    try:
        data = json.loads(ALBUM_INDEX_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_album_index(data: dict) -> None:
    """写入车号目录索引。"""
    ALBUM_INDEX_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = ALBUM_INDEX_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(ALBUM_INDEX_PATH)


def _remember_album_dir(jm_id: str | None, album_dir: Path) -> None:
    """记下某车号对应的本机文件夹，供下次命中缓存时复用。"""
    if not jm_id:
        return
    try:
        data = _load_album_index()
        data[str(jm_id)] = str(album_dir.resolve())
        _save_album_index(data)
        os.utime(album_dir, None)
    except Exception:
        logger.warning(f"[jm_comic] 记录图集索引失败 id={jm_id}")


def _lookup_indexed_album_dir(jm_id: str) -> Path | None:
    """按车号查索引；目录仍在且含图才算命中。"""
    if not jm_id:
        return None
    data = _load_album_index()
    raw = data.get(str(jm_id))
    if not raw:
        return None
    path = Path(str(raw))
    try:
        if path.is_dir() and _collect_images(path):
            return path
    except OSError:
        return None
    return None


def _album_dir_from_cli_log(log_text: str) -> Path | None:
    """
    从 jmcomic 日志抽出已存在/刚下完的图片路径，定位图集目录。

    缓存命中时日志形如：图片已存在: … ← [C:/.../00001.webp]
    """
    if not log_text:
        return None
    found: list[Path] = []
    for raw in re.findall(
        r"[\[【]([A-Za-z]:[^\]\n】]+\.(?:jpg|jpeg|png|webp|gif|bmp))[\]】]",
        log_text,
        flags=re.IGNORECASE,
    ):
        p = Path(raw.strip())
        if p.is_file() and p.suffix.lower() in IMAGE_EXTS:
            found.append(p)
    if not found:
        return None

    root = WORK_DIR.resolve()
    for img in reversed(found):
        try:
            rel = img.resolve().relative_to(root)
        except ValueError:
            parent = img.parent
            if parent.is_dir() and _collect_images(parent):
                return parent
            continue
        top = WORK_DIR / rel.parts[0]
        if top.name in PROTECTED_DIR_NAMES or top.name.startswith("."):
            continue
        if top.is_dir() and _collect_images(top):
            return top
    return None


def _find_existing_album_dir(jm_id: str, title: str | None = None) -> Path | None:
    """
    复用本机已下载图集：索引 → 目录名含车号 → 标题模糊匹配。

    @param jm_id 专辑/章节纯数字 id
    @param title jmv 标题（可选）
    """
    indexed = _lookup_indexed_album_dir(jm_id)
    if indexed is not None:
        return indexed

    albums = _list_album_dirs(WORK_DIR)
    if jm_id:
        for p in albums:
            if jm_id in p.name:
                return p

    title_s = (title or "").replace("\n", " ").strip()
    if title_s:
        for p in albums:
            name = p.name.strip()
            if not name:
                continue
            if name in title_s or title_s in name:
                return p
            if len(name) >= 8 and (title_s.startswith(name[:12]) or name.startswith(title_s[:12])):
                return p
    return None


def _natural_key(name: str) -> list:
    """文件名自然排序键。"""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]


def _collect_images(folder: Path) -> list[Path]:
    """
    收集目录内图片（含子目录），按路径自然排序。

    @param folder 图集根目录
    """
    files: list[Path] = []
    if not folder.is_dir():
        return files
    for p in folder.rglob("*"):
        if p.is_file() and p.suffix.lower() in IMAGE_EXTS:
            files.append(p)
    files.sort(key=lambda p: _natural_key(str(p.relative_to(folder)).replace("\\", "/")))
    return files


def _list_album_dirs(base: Path) -> list[Path]:
    """列出根目录下疑似 jm 下载图集的文件夹（含图片、非工程目录）。"""
    result: list[Path] = []
    if not base.is_dir():
        return result
    for p in base.iterdir():
        if not p.is_dir():
            continue
        name = p.name
        if name in PROTECTED_DIR_NAMES or name.startswith("."):
            continue
        try:
            if _collect_images(p):
                result.append(p)
        except OSError:
            continue
    return result


def _cleanup_album_dirs(keep: int = MAX_ALBUM_DIRS, prefer: Path | None = None) -> list[str]:
    """
    根目录图集超过上限时删除最旧的，始终保留 prefer（本次下载）。

    @param keep 最多保留几个文件夹
    @param prefer 优先保留的目录
    @returns 已删除的目录名列表
    """
    albums = _list_album_dirs(WORK_DIR)
    if not albums:
        return []

    ranked: list[tuple[float, Path]] = []
    for p in albums:
        try:
            ranked.append((p.stat().st_mtime, p))
        except OSError:
            continue
    ranked.sort(key=lambda x: x[0], reverse=True)

    keep_set: set[Path] = set()
    if prefer is not None:
        try:
            keep_set.add(prefer.resolve())
        except OSError:
            pass

    for _, p in ranked:
        if len(keep_set) >= keep:
            break
        try:
            keep_set.add(p.resolve())
        except OSError:
            continue

    deleted: list[str] = []
    for _, p in ranked:
        try:
            resolved = p.resolve()
        except OSError:
            continue
        if resolved in keep_set:
            continue
        try:
            shutil.rmtree(p, ignore_errors=True)
            deleted.append(p.name)
            logger.info(f"[jm_comic] 清理旧图集: {p.name}")
        except Exception as e:
            logger.warning(f"[jm_comic] 删除失败 {p}: {e}")
    return deleted


def _open_rgb(path: Path) -> Image.Image:
    """打开图片并转为可拼 JPEG 的 RGB。"""
    img = Image.open(path)
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.split()[-1])
        img.close()
        return bg
    if img.mode != "RGB":
        converted = img.convert("RGB")
        img.close()
        return converted
    return img


def _stitch_long_images(image_paths: list[Path], out_dir: Path) -> list[Path]:
    """
    将多张图（含 webp）纵向拼成一张或多张长图 JPEG。

    @param image_paths 源图路径列表
    @param out_dir 输出目录
    @returns 生成的长图路径列表
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    opened: list[Image.Image] = []
    try:
        for path in image_paths:
            img = _open_rgb(path)
            if img.width > MAX_WIDTH:
                ratio = MAX_WIDTH / img.width
                img = img.resize(
                    (MAX_WIDTH, max(1, int(img.height * ratio))),
                    Image.Resampling.LANCZOS,
                )
            opened.append(img)

        if not opened:
            return []

        width = max(im.width for im in opened)
        chunks: list[list[Image.Image]] = []
        current: list[Image.Image] = []
        cur_h = 0
        for im in opened:
            if current and cur_h + im.height > MAX_CHUNK_HEIGHT:
                chunks.append(current)
                current = []
                cur_h = 0
            current.append(im)
            cur_h += im.height
        if current:
            chunks.append(current)

        results: list[Path] = []
        for idx, part in enumerate(chunks, start=1):
            total_h = sum(im.height for im in part)
            canvas = Image.new("RGB", (width, total_h), (255, 255, 255))
            y = 0
            for im in part:
                x = (width - im.width) // 2
                canvas.paste(im, (x, y))
                y += im.height
            out_path = out_dir / f"long_{idx:03d}.jpg"
            canvas.save(out_path, "JPEG", quality=JPEG_QUALITY, optimize=True)
            canvas.close()
            results.append(out_path)
        return results
    finally:
        for im in opened:
            try:
                im.close()
            except Exception:
                pass


async def _run_cli(argv: list[str]) -> tuple[int, str]:
    """
    在项目根目录执行 CLI（不走 shell，避免注入）。

    @param argv 如 ["jmcomic", "350234"] 或 ["jmv", "-y", "350234"]
    """
    exe = shutil.which(argv[0])
    if not exe:
        return 127, f"找不到命令: {argv[0]}（请确认已加入 PATH）"

    # Windows 下 pip 脚本常是 .cmd/.bat，需经 cmd /c 启动
    if exe.lower().endswith((".cmd", ".bat")):
        real_argv = ["cmd.exe", "/c", exe, *argv[1:]]
    else:
        real_argv = [exe, *argv[1:]]
    logger.info(f"[jm_comic] 执行: {' '.join(argv)} cwd={WORK_DIR}")

    # Windows：无控制台窗口 + UTF-8 环境，避免 jmv/rich 的 ✓ 触发 GBK UnicodeEncodeError
    popen_kwargs: dict = {
        "cwd": str(WORK_DIR),
        "stdin": asyncio.subprocess.DEVNULL,
        "stdout": asyncio.subprocess.PIPE,
        "stderr": asyncio.subprocess.STDOUT,
        "env": _jmcomic_subprocess_env(),
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW

    proc = await asyncio.create_subprocess_exec(*real_argv, **popen_kwargs)
    try:
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=CMD_TIMEOUT_SEC)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.communicate()
        return 124, f"命令超时（>{CMD_TIMEOUT_SEC}s）"

    text = _decode_cli_output(stdout or b"")
    code = proc.returncode if proc.returncode is not None else 1
    return code, text


def _parse_jmv_output(log_text: str) -> str:
    """
    筛选 jmv 输出：去掉调试日志 / 链接 / 封面行 / 无用日期。

    封面改为另下另发，此处仍过滤 jmv 自带封面行。

    @param log_text jmv 原始 stdout
    @returns 发群文本
    """
    lines: list[str] = []

    for raw in log_text.splitlines():
        line = raw.rstrip()
        if not line.strip():
            if lines and lines[-1] != "":
                lines.append("")
            continue

        stripped = line.strip()

        # 调试 / 运行提示整行丢弃
        if re.match(r"^\[\d{4}-\d{2}-\d{2}", stripped):
            continue
        if "MainThread" in stripped or "【api" in stripped or "【jmv】" in stripped:
            continue
        if "请按回车" in stripped or "运行结束" in stripped:
            continue

        # 链接不发；封面行丢弃（后面单独下图发送）
        if "🔗" in stripped and "链接" in stripped:
            continue
        if "🎨" in stripped and "封面" in stripped:
            continue

        # 发布/更新日期不发
        if "📅" in stripped and ("发布日期" in stripped or "更新日期" in stripped):
            continue

        # 长分隔线压成短横，方便手机阅读
        if re.fullmatch(r"[─\-—=~]{6,}", stripped):
            if lines and lines[-1] == "────":
                continue
            lines.append("────")
            continue

        lines.append(line)

    text = "\n".join(lines).strip()
    text = re.sub(r"\n{3,}", "\n\n", text)
    if len(text) > 3500:
        text = text[:3500] + "\n…(已截断)"
    return text or "(无详情)"


def _album_id_from_jmv(argv: list[str], log_text: str) -> str | None:
    """从 jmv 输出或参数里提取车号。"""
    meta = _extract_jmv_meta(log_text)
    if meta.get("album_id"):
        return str(meta["album_id"])
    query = argv[-1] if argv else ""
    digits = "".join(re.findall(r"\d+", query))
    return digits or None


def _fetch_cover_and_comments(album_id: str, cover_path: Path, limit: int) -> dict:
    """
    用系统 Python + jmcomic：下载封面并拉第一页评论。

    @param album_id 车号
    @param cover_path 封面保存路径
    @param limit 评论条数
    @returns {"cover_ok", "comments", "comment_total", ...}
    """
    cover_path = Path(cover_path)
    script = (
        "import json\n"
        "from pathlib import Path\n"
        "from jmcomic import JmOption\n"
        f"aid = {album_id!r}\n"
        f"cover = Path({str(cover_path)!r})\n"
        f"limit = {int(limit)}\n"
        "cover.parent.mkdir(parents=True, exist_ok=True)\n"
        "cl = JmOption.default().new_jm_client()\n"
        "out = {'comments': [], 'cover_ok': False, 'comment_total': None}\n"
        "try:\n"
        "    cl.download_album_cover(aid, str(cover))\n"
        "    out['cover_ok'] = cover.exists() and cover.stat().st_size > 0\n"
        "except Exception as e:\n"
        "    out['cover_error'] = str(e)\n"
        "try:\n"
        "    page = cl.album_pagination(aid, page=1)\n"
        "    out['comment_total'] = page.total\n"
        "    for i, c in enumerate(page):\n"
        "        if i >= limit:\n"
        "            break\n"
        "        text = (c.content or '').replace('\\n', ' ').strip()\n"
        "        if len(text) > 80:\n"
        "            text = text[:80] + '…'\n"
        "        out['comments'].append({\n"
        "            'author': (c.nickname or c.username or '?'),\n"
        "            'content': text,\n"
        "            'spoiler': bool(c.is_spoiler),\n"
        "            'likes': c.likes,\n"
        "        })\n"
        "except Exception as e:\n"
        "    out['comment_error'] = str(e)\n"
        "print(json.dumps(out, ensure_ascii=True))\n"
    )
    py = _jmcomic_python()
    proc = subprocess.run(
        [py, "-c", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        cwd=str(WORK_DIR),
        env=_jmcomic_subprocess_env(),
    )
    lines = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
    payload = None
    for ln in reversed(lines):
        if ln.startswith("{"):
            payload = ln
            break
    if not payload:
        err = (proc.stderr or proc.stdout or "").strip()
        return {
            "cover_ok": False,
            "comments": [],
            "error": err[-300:] if err else f"exit={proc.returncode}",
        }
    try:
        data = json.loads(payload)
    except json.JSONDecodeError:
        return {"cover_ok": False, "comments": [], "error": "comments json 解析失败"}
    if not isinstance(data, dict):
        return {"cover_ok": False, "comments": [], "error": "comments 数据异常"}
    return data


def _format_jmv_comments(extras: dict, *, limit: int = JMV_COMMENT_LIMIT) -> str:
    """把评论拼进详情文案。"""
    comments = extras.get("comments") or []
    if not comments:
        if extras.get("comment_error"):
            return "【评论】暂时拉不到"
        return "【评论】暂无"
    total = extras.get("comment_total")
    head = "【评论】"
    if total is not None:
        head += f"共 {total} 条，展示前 {min(limit, len(comments))}："
    else:
        head += f"展示 {len(comments)} 条："
    lines = [head]
    for i, c in enumerate(comments[:limit], start=1):
        author = str(c.get("author") or "?").replace("\n", " ")
        if len(author) > 12:
            author = author[:12] + "…"
        content = str(c.get("content") or "").strip() or "(空)"
        tag = "（剧透）" if c.get("spoiler") else ""
        likes = c.get("likes")
        like_s = f" ·👍{likes}" if isinstance(likes, int) else ""
        lines.append(f"{i}. {author}{tag}{like_s}：{content}")
    return "\n".join(lines)


async def _handle_jmv(bot: Bot, event: MessageEvent, argv: list[str]) -> None:
    """
    执行 jmv -y …：先发详情+评论，封面另下另发（不记 xp）。

    封面下载较慢，故与正文分开发送，避免拖住详情。
    """
    uid = event.user_id
    if not await _acquire_busy(bot, event):
        return
    cover_path: Path | None = None
    extras_task: asyncio.Task | None = None
    try:
        await _safe_send(
            bot,
            event,
            Message([MessageSegment.at(uid), MessageSegment.text(f" 查询中：jmv {argv[-1]}")]),
        )

        # 先猜车号开下封面/评论；jmv 跑完后再用精确 id 校正（多数情况一致）
        guess_id = "".join(re.findall(r"\d+", argv[-1] if argv else ""))
        if guess_id:
            cover_path = COVER_DIR / f"{guess_id}.jpg"
            extras_task = asyncio.create_task(
                asyncio.to_thread(
                    _fetch_cover_and_comments, guess_id, cover_path, JMV_COMMENT_LIMIT
                )
            )

        code, log_text = await _run_cli(argv)
        body = _parse_jmv_output(log_text)
        album_id = _album_id_from_jmv(argv, log_text) or guess_id

        # 若真实 id 与猜测不同，重新拉一遍
        if album_id and album_id != guess_id:
            if extras_task and not extras_task.done():
                extras_task.cancel()
                try:
                    await extras_task
                except (asyncio.CancelledError, Exception):
                    pass
            cover_path = COVER_DIR / f"{album_id}.jpg"
            extras_task = asyncio.create_task(
                asyncio.to_thread(
                    _fetch_cover_and_comments, album_id, cover_path, JMV_COMMENT_LIMIT
                )
            )

        extras: dict = {}
        if extras_task is not None:
            try:
                extras = await asyncio.wait_for(extras_task, timeout=JMV_COMMENT_WAIT_SEC)
            except asyncio.TimeoutError:
                # 评论超时先发正文；封面任务若还在跑，下面继续等
                logger.warning("[jm_comic] jmv 评论等待超时，先发详情")
                extras = {}
            except Exception:
                logger.exception("[jm_comic] jmv 评论/封面任务失败")
                extras = {}

        comment_block = ""
        if extras:
            comment_block = "\n\n" + _format_jmv_comments(extras)
        elif album_id:
            comment_block = "\n\n【评论】加载中…"

        prefix = "" if code == 0 else f"执行结束 (code={code})\n"
        await _safe_send(
            bot,
            event,
            Message(
                [
                    MessageSegment.at(uid),
                    MessageSegment.text(f"\n{prefix}{body}{comment_block}"),
                ]
            ),
        )

        # 封面单独发：正文已出，再等封面（可能还在下载）
        if cover_path is None and album_id:
            cover_path = COVER_DIR / f"{album_id}.jpg"
        if cover_path is not None:
            cover_ok = bool(extras.get("cover_ok")) and cover_path.exists()
            if not cover_ok and extras_task is not None and not extras_task.done():
                try:
                    extras2 = await asyncio.wait_for(
                        extras_task, timeout=JMV_COVER_WAIT_SEC
                    )
                    cover_ok = bool(extras2.get("cover_ok")) and cover_path.exists()
                    # 若正文只写了「加载中」，评论其实已到，补发一波评论（可选省略）
                    if comment_block.endswith("加载中…") and extras2.get("comments"):
                        await _safe_send(
                            bot,
                            event,
                            Message(
                                [
                                    MessageSegment.at(uid),
                                    MessageSegment.text(
                                        "\n" + _format_jmv_comments(extras2)
                                    ),
                                ]
                            ),
                        )
                except Exception:
                    logger.warning("[jm_comic] 等待封面超时/失败")
            elif not cover_ok and album_id:
                # extras 已结束但没封面：再单独试下封面
                try:
                    late = await asyncio.to_thread(
                        _fetch_cover_and_comments, album_id, cover_path, 0
                    )
                    cover_ok = bool(late.get("cover_ok")) and cover_path.exists()
                except Exception:
                    cover_ok = False

            if cover_ok and cover_path.exists():
                await _safe_send(
                    bot,
                    event,
                    Message(
                        [
                            MessageSegment.at(uid),
                            MessageSegment.text(f" 封面 {album_id or ''}"),
                            _image_file_seg(cover_path),
                        ]
                    ),
                )
            else:
                await _safe_send(
                    bot,
                    event,
                    Message(
                        [
                            MessageSegment.at(uid),
                            MessageSegment.text(" 封面暂时下不到"),
                        ]
                    ),
                )
    finally:
        if extras_task is not None and not extras_task.done():
            extras_task.cancel()
        _release_busy()


async def _safe_send(bot: Bot, event: MessageEvent, message: Message) -> bool:
    """发送消息；失败只打日志，不中断后续。"""
    try:
        await bot.send(event, message)
        return True
    except Exception as e:
        logger.warning(f"[jm_comic] 发送失败: {e}")
        return False


def _image_file_seg(path: Path) -> MessageSegment:
    """
    用 file:/// 引用本机图片。

    暂存目录为纯英文时 highway 能正确解码；不要只传裸盘符路径。

    @param path 本地图片路径
    """
    return MessageSegment.image(path.resolve().as_uri())


def _stage_images_for_send(paths: list[Path]) -> Path:
    """
    把长图拷到临时英文目录，返回该目录。

    @param paths 源长图
    """
    dest = SEND_STAGE_ROOT / str(int(time.time() * 1000))
    dest.mkdir(parents=True, exist_ok=True)
    for i, src in enumerate(paths, 1):
        shutil.copy2(src, dest / f"long_{i:03d}{src.suffix.lower() or '.jpg'}")
    return dest


def _staged_longs(stage_dir: Path) -> list[Path]:
    """按文件名排序读取暂存长图。"""
    return sorted(
        p for p in stage_dir.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTS
    )


async def _wait_bot_api(bot: Bot, timeout: float = 25.0) -> bool:
    """WS 断线后等待重新可用（get_login_info 探针）。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            await asyncio.wait_for(bot.get_login_info(), timeout=4)
            return True
        except Exception:
            await asyncio.sleep(1.2)
    return False


def _is_forward_hard_fail(err: Exception) -> bool:
    """是否为超时或资源上传失败（同一包再试无意义）。"""
    text = str(err)
    low = text.lower()
    return (
        "timeout" in low
        or "上传转发消息资源失败" in text
        or "retcode=1200" in text
        or "AggregateError" in text
    )


async def _call_forward_api(bot: Bot, api: str, **kwargs) -> bool:
    """
    调用合并转发 API。

    超时 / 12 张资源全失败时不拿同一包重试。
    仅断线类错误才等 WS 后重试一次。

    @returns 是否成功
    """
    last_err: Exception | None = None
    for attempt in range(2):
        try:
            await bot.call_api(api, **kwargs)
            return True
        except Exception as e:
            last_err = e
            logger.warning(f"[jm_comic] {api} 失败(attempt={attempt + 1}): {e}")
            if _is_forward_hard_fail(e):
                break
            await _wait_bot_api(bot, timeout=25.0)
    if last_err:
        logger.warning(f"[jm_comic] {api} 最终失败: {last_err}")
    return False


def _build_forward_nodes(
    *,
    self_id: int,
    album_name: str,
    page_count: int,
    batch: list[Path],
    batch_idx: int,
    batch_total: int,
    image_offset: int,
    image_total: int,
) -> list[MessageSegment]:
    """构造一批合并转发节点（标题 + 若干长图）。"""
    nick = "JM图集"
    title = f"📚 {album_name}\n共 {page_count} 页，长图 {image_total} 张"
    if batch_total > 1:
        title += f"\n第 {batch_idx}/{batch_total} 包"
    nodes: list[MessageSegment] = [
        MessageSegment.node_custom(
            user_id=self_id,
            nickname=nick,
            content=Message(title),
        )
    ]
    for i, path in enumerate(batch):
        n = image_offset + i + 1
        nodes.append(
            MessageSegment.node_custom(
                user_id=self_id,
                nickname=f"{nick} {n}/{image_total}",
                content=Message(_image_file_seg(path)),
            )
        )
    return nodes


async def _acquire_busy(bot: Bot, event: MessageEvent) -> bool:
    """尝试占用任务锁；忙则 @ 提示并返回 False。"""
    global _busy, _busy_since
    uid = event.user_id
    async with _lock:
        if _busy:
            if _busy_since and time.time() - _busy_since > BUSY_TIMEOUT_SEC:
                logger.warning("[jm_comic] 任务锁超时，自动释放")
                _busy = False
                _busy_since = 0.0
            else:
                await bot.send(
                    event,
                    Message(
                        [
                            MessageSegment.at(uid),
                            MessageSegment.text(" 已有任务在跑，请稍后再试"),
                        ]
                    ),
                )
                return False
        _busy = True
        _busy_since = time.time()
        return True


def _release_busy() -> None:
    """释放任务锁。"""
    global _busy, _busy_since
    _busy = False
    _busy_since = 0.0


def _split_forward_batches(
    longs: list[Path], *, max_images: int | None = None
) -> list[list[Path]]:
    """
    按张数上限与体积上限拆成多包。

    @param longs 长图路径
    @param max_images 本包最多张数；默认 FORWARD_IMAGES_PER_MSG
    @returns 批次列表
    """
    limit = max(1, max_images or FORWARD_IMAGES_PER_MSG)
    batches: list[list[Path]] = []
    cur: list[Path] = []
    cur_sz = 0
    for path in longs:
        try:
            sz = path.stat().st_size
        except OSError:
            sz = FORWARD_MAX_BYTES_PER_MSG
        too_many = len(cur) >= limit
        too_heavy = cur and cur_sz + sz > FORWARD_MAX_BYTES_PER_MSG
        if too_many or too_heavy:
            batches.append(cur)
            cur = []
            cur_sz = 0
        cur.append(path)
        cur_sz += sz
    if cur:
        batches.append(cur)
    return batches


def _take_forward_pack(remain: list[Path], cap: int) -> list[Path]:
    """从剩余队列取出一包（张数 + 约 24MB 体积上限）。"""
    batches = _split_forward_batches(remain, max_images=max(1, cap))
    return batches[0] if batches else []


async def _send_private_images(bot: Bot, uid: int, paths: list[Path]) -> int:
    """私聊普通发图（不走伪造合并转发）。返回成功张数。"""
    sent = 0
    remain = list(paths)
    while remain:
        pack = remain[:NATIVE_IMAGES_PER_MSG]
        msg = Message([_image_file_seg(p) for p in pack])
        try:
            await bot.send_private_msg(user_id=uid, message=msg)
            sent += len(pack)
            remain = remain[len(pack) :]
            if remain:
                await asyncio.sleep(0.6)
            continue
        except Exception as e:
            logger.warning(f"[jm_comic] 私聊打包发图失败({len(pack)}张): {e}")
        pack_sent = 0
        for path in pack:
            try:
                await bot.send_private_msg(
                    user_id=uid,
                    message=Message(_image_file_seg(path)),
                )
                sent += 1
                pack_sent += 1
                await asyncio.sleep(0.45)
            except Exception as e:
                logger.warning(f"[jm_comic] 私聊发图失败: {e}")
                await _wait_bot_api(bot, timeout=12.0)
                break
        if pack_sent == 0:
            break
        remain = remain[pack_sent:]
        if pack_sent < len(pack):
            break
    return sent


async def _send_longs_as_forward(
    bot: Bot,
    event: MessageEvent,
    *,
    album_name: str,
    page_count: int,
    longs: list[Path],
) -> str:
    """
    将多张长图分批合并转发。

    顺序：群合并转发 → 私聊合并转发 → 最后才私聊普通发图。
    群里只允许合并转发，不发散图。

    @returns 结果说明文案
    """
    uid = event.user_id
    self_id = int(bot.self_id)
    total = len(longs)

    async def _send_pack(
        api: str,
        pack: list[Path],
        *,
        image_offset: int,
        **base_kw,
    ) -> bool:
        nodes = _build_forward_nodes(
            self_id=self_id,
            album_name=album_name,
            page_count=page_count,
            batch=pack,
            batch_idx=1,
            batch_total=1,
            image_offset=image_offset,
            image_total=total,
        )
        return await _call_forward_api(bot, api, messages=nodes, **base_kw)

    async def _send_adaptive(
        api: str,
        paths: list[Path],
        *,
        image_offset: int,
        **base_kw,
    ) -> int:
        """尽量按 12 张发；资源上传失败则缩小包再试。返回成功张数（从前缀计）。"""
        done = 0
        remain = list(paths)
        cap = FORWARD_IMAGES_PER_MSG
        while remain:
            pack = _take_forward_pack(remain, cap)
            if await _send_pack(api, pack, image_offset=image_offset + done, **base_kw):
                done += len(pack)
                remain = remain[len(pack) :]
                cap = FORWARD_IMAGES_PER_MSG
                if remain:
                    await asyncio.sleep(FORWARD_BATCH_GAP_SEC)
                continue
            if len(pack) <= 1:
                break
            cap = max(1, len(pack) // 2)
            logger.warning(
                f"[jm_comic] {api} {len(pack)} 张失败，下次改发 {cap} 张"
            )
        return done

    forwarded = 0
    is_group = isinstance(event, GroupMessageEvent)
    if is_group:
        forwarded = await _send_adaptive(
            "send_group_forward_msg",
            longs,
            image_offset=0,
            group_id=event.group_id,
        )
        if forwarded == total:
            packs = max(1, (total + FORWARD_IMAGES_PER_MSG - 1) // FORWARD_IMAGES_PER_MSG)
            return f"已合并转发到群（{total} 张长图 / 约 {packs} 包）"

    leftover = longs[forwarded:]
    if not leftover:
        return f"已发送 {forwarded}/{total} 张"

    priv_fwd = await _send_adaptive(
        "send_private_forward_msg",
        leftover,
        image_offset=forwarded,
        user_id=uid,
    )
    leftover = leftover[priv_fwd:]
    if not leftover:
        if is_group and forwarded:
            return f"群转发 {forwarded} 张，剩余已私聊合并转发（共 {total} 张）"
        return f"已私聊合并转发（{total} 张长图）"

    # 合并转发都失败后，才私聊普通发图
    priv_sent = await _send_private_images(bot, uid, leftover)
    parts: list[str] = []
    if forwarded:
        parts.append(f"群转发 {forwarded} 张")
    if priv_fwd:
        parts.append(f"私聊转发 {priv_fwd} 张")
    if priv_sent:
        parts.append(f"私聊散图 {priv_sent} 张")
    if priv_sent == total:
        return f"合并转发均失败，已私聊散图 {priv_sent}/{total} 张"
    if parts and priv_sent == len(leftover):
        return "，".join(parts) + f"（共 {total} 张）"
    if parts:
        return "部分成功：" + " + ".join(parts) + f"（共 {total} 张）"
    return "发送失败：合并转发与私聊散图均未成功"


async def _handle_jmcomic(bot: Bot, event: MessageEvent, argv: list[str]) -> None:
    """jmcomic 下载（按章节）→ 静默 jmv 记 xp → 拼图 → 合并转发。"""
    uid = event.user_id
    if not await _acquire_busy(bot, event):
        return

    try:
        series_tip: str | None = None
        try:
            argv, series_tip = await asyncio.to_thread(_resolve_jm_download_argv, argv)
        except Exception:
            logger.exception("[jm_comic] 解析连载章节失败，按原参数下载")

        await bot.send(
            event,
            Message([MessageSegment.at(uid), MessageSegment.text(f" 收到，正在执行：{' '.join(argv)}")]),
        )
        if series_tip:
            await bot.send(
                event,
                Message([MessageSegment.at(uid), MessageSegment.text(f" {series_tip}")]),
            )

        album_query = argv[1] if len(argv) > 1 else ""
        # xp 用纯数字车号
        xp_query = "".join(re.findall(r"\d+", album_query)) or album_query
        xp_task = asyncio.create_task(
            _silent_jmv_and_record(uid, _event_group_id(event), xp_query)
        )

        before = _snapshot_dirs(WORK_DIR)
        since = time.time()
        code, log_text = await _run_cli(argv)
        album = await asyncio.to_thread(_find_new_album_dir, WORK_DIR, before, since)
        if album is None:
            album = await asyncio.to_thread(_album_dir_from_cli_log, log_text)

        jm_meta: dict = {}
        try:
            jm_meta = await xp_task or {}
        except Exception:
            logger.exception("[jm_comic] xp 任务异常")

        if album is None:
            title = jm_meta.get("title") if isinstance(jm_meta, dict) else None
            album = await asyncio.to_thread(_find_existing_album_dir, xp_query, title)
            if album is not None:
                logger.info(f"[jm_comic] 复用本机已下载图集: {album.name} id={xp_query}")

        if album is not None:
            await asyncio.to_thread(_remember_album_dir, xp_query, album)

        roast = _maybe_jm_roast(uid, jm_meta.get("tags") if isinstance(jm_meta, dict) else None)
        if roast:
            await _safe_send(
                bot,
                event,
                Message([MessageSegment.at(uid), MessageSegment.text(f" {roast}")]),
            )

        if code != 0 and album is None:
            tail = "\n".join(log_text.strip().splitlines()[-8:]) if log_text.strip() else "(无输出)"
            await bot.send(
                event,
                Message(
                    [
                        MessageSegment.at(uid),
                        MessageSegment.text(f" 执行失败 (code={code})\n{tail}"),
                    ]
                ),
            )
            return

        if album is None:
            await bot.send(
                event,
                Message(
                    [
                        MessageSegment.at(uid),
                        MessageSegment.text(" 命令已结束，但未找到本机图集（含已缓存的）"),
                    ]
                ),
            )
            return

        # 本地图集最多保留 MAX_ALBUM_DIRS 个，多了删最旧的
        deleted = await asyncio.to_thread(_cleanup_album_dirs, MAX_ALBUM_DIRS, album)
        if deleted:
            logger.info(f"[jm_comic] 已清理 {len(deleted)} 个旧图集")

        images = await asyncio.to_thread(_collect_images, album)
        if not images:
            await bot.send(
                event,
                Message(
                    [
                        MessageSegment.at(uid),
                        MessageSegment.text(f" 找到目录但无图片：{album.name}"),
                    ]
                ),
            )
            return

        work = CACHE_DIR / f"{int(time.time())}_{uid}"
        stage_dir: Path | None = None
        try:
            longs = await asyncio.to_thread(_stitch_long_images, images, work)
            if not longs:
                await bot.send(
                    event,
                    Message(
                        [
                            MessageSegment.at(uid),
                            MessageSegment.text(" 拼图失败：没有可用图片"),
                        ]
                    ),
                )
                return

            # 项目路径含中文时 NapCat highway 易整包上传失败，先拷到英文临时目录
            stage_dir = await asyncio.to_thread(_stage_images_for_send, longs)
            send_longs = _staged_longs(stage_dir)
            if not send_longs:
                await bot.send(
                    event,
                    Message(
                        [
                            MessageSegment.at(uid),
                            MessageSegment.text(" 暂存长图失败，未发送"),
                        ]
                    ),
                )
                return

            tip = await _send_longs_as_forward(
                bot,
                event,
                album_name=album.name,
                page_count=len(images),
                longs=send_longs,
            )
            done = f" 完成：{album.name}\n{tip}"
            if series_tip:
                done += f"\n{series_tip}"
            await bot.send(
                event,
                Message(
                    [
                        MessageSegment.at(uid),
                        MessageSegment.text(done),
                    ]
                ),
            )
        except Exception as e:
            logger.exception("[jm_comic] 拼图/发送失败")
            await bot.send(
                event,
                Message(
                    [
                        MessageSegment.at(uid),
                        MessageSegment.text(f" 拼图或发送失败：{e}"),
                    ]
                ),
            )
        finally:
            try:
                if work.exists():
                    shutil.rmtree(work, ignore_errors=True)
            except Exception:
                pass
            try:
                if stage_dir is not None and stage_dir.exists():
                    shutil.rmtree(stage_dir, ignore_errors=True)
            except Exception:
                pass
    finally:
        _release_busy()


@jm_help_matcher.handle()
async def handle_jm_help(bot: Bot, event: MessageEvent) -> None:
    """回复 jm 相关指令说明。"""
    await jm_help_matcher.finish(
        Message([MessageSegment.at(event.user_id), MessageSegment.text(f"\n{JM_HELP_TEXT}")])
    )


@day_rank_matcher.handle()
async def handle_day_rank(bot: Bot, event: MessageEvent) -> None:
    """查询 JM 每日排行 Top10（文字 + 封面预览拼图）。"""
    uid = event.user_id
    await bot.send(
        event,
        Message([MessageSegment.at(uid), MessageSegment.text(" 正在拉取今日排行…")]),
    )
    preview: Path | None = None
    try:
        rows = await asyncio.to_thread(_fetch_day_ranking, DAY_RANK_LIMIT)
        text = _format_day_rank(rows)
        try:
            preview = await asyncio.to_thread(_prepare_day_rank_preview, rows)
        except Exception:
            logger.exception("[jm_comic] 日榜预览拼图失败")
            preview = None
    except Exception as e:
        logger.exception("[jm_comic] 日榜失败")
        await day_rank_matcher.finish(
            Message([MessageSegment.at(uid), MessageSegment.text(f" 日榜获取失败：{e}")])
        )

    await bot.send(
        event,
        Message([MessageSegment.at(uid), MessageSegment.text(f"\n{text}")]),
    )
    if preview and preview.exists():
        await _safe_send(
            bot,
            event,
            Message(
                [
                    MessageSegment.at(uid),
                    MessageSegment.text(" 封面预览"),
                    _image_file_seg(preview),
                ]
            ),
        )
    await day_rank_matcher.finish()


@search_matcher.handle()
async def handle_search(bot: Bot, event: MessageEvent) -> None:
    """按名字/关键词搜索本子。"""
    uid = event.user_id
    text = _plain_text(event)
    m = re.match(r"^jm(?:搜|搜索)\s*(.+)$", text, flags=re.DOTALL)
    keyword = (m.group(1).strip() if m else "").strip()
    if not keyword:
        await search_matcher.finish(
            Message([MessageSegment.at(uid), MessageSegment.text(" 请带上关键词，例如：jm搜 同居")])
        )
    await bot.send(
        event,
        Message([MessageSegment.at(uid), MessageSegment.text(f" 搜索中：{keyword}")]),
    )
    try:
        rows = await asyncio.to_thread(_fetch_search, keyword, 5)
        body = _format_search(keyword, rows)
    except Exception as e:
        logger.exception("[jm_comic] 搜索失败")
        await search_matcher.finish(
            Message([MessageSegment.at(uid), MessageSegment.text(f" 搜索失败：{e}")])
        )
    await search_matcher.finish(
        Message([MessageSegment.at(uid), MessageSegment.text(f"\n{body}")])
    )


@scheduler.scheduled_job("cron", hour=9, minute=0, id="jm_day_rank_morning")
async def push_day_rank_morning() -> None:
    """每天 9:00 向 JM 群推送日榜。"""
    try:
        bot = get_bot()
    except Exception:
        logger.warning("[jm_comic] 早间日榜：无可用 Bot")
        return

    try:
        rows = await asyncio.to_thread(_fetch_day_ranking, DAY_RANK_LIMIT)
        text = _format_day_rank(rows, opener=random.choice(DAY_RANK_OPENERS))
        preview = await asyncio.to_thread(_prepare_day_rank_preview, rows)
    except Exception:
        logger.exception("[jm_comic] 早间日榜拉取失败")
        return

    groups = [g for g in load_scope().jm_groups if is_group_enabled(g)]
    if not groups:
        logger.info("[jm_comic] 早间日榜：无开启的 JM 群，跳过")
        return
    for gid in groups:
        try:
            await bot.send_group_msg(group_id=int(gid), message=text)
            if preview and preview.exists():
                await bot.send_group_msg(
                    group_id=int(gid),
                    message=Message(
                        [MessageSegment.text("封面预览"), _image_file_seg(preview)]
                    ),
                )
            await asyncio.sleep(0.8)
        except Exception as e:
            logger.warning(f"[jm_comic] 早间日榜发群 {gid} 失败: {e}")


@xp_matcher.handle()
async def handle_xp(bot: Bot, event: MessageEvent) -> None:
    """查看自己的标签 xp 记录。"""
    text = await asyncio.to_thread(_format_xp, event.user_id)
    await xp_matcher.finish(
        Message([MessageSegment.at(event.user_id), MessageSegment.text(f"\n{text}")])
    )


@query_peer_xp_matcher.handle()
async def handle_query_peer_xp(bot: Bot, event: MessageEvent) -> None:
    """查询群友 xp：查询群友xp + @成员。"""
    target = _extract_at_qq(event)
    if target is None:
        await query_peer_xp_matcher.finish(
            Message(
                [
                    MessageSegment.at(event.user_id),
                    MessageSegment.text(" 请 @ 要查的成员，例如：查询群友xp@对方"),
                ]
            )
        )
    # 高级权限账号：仅本人可查，其他人拒绝
    if target in XP_PRIVILEGED_USERS and int(event.user_id) != target:
        await query_peer_xp_matcher.finish(
            Message(
                [
                    MessageSegment.at(event.user_id),
                    MessageSegment.text(" 对方开启了隐私保护，无法查看 xp"),
                ]
            )
        )
    text = await asyncio.to_thread(
        _format_xp, target, title=f"【QQ {target} 的 XP 记录】"
    )
    await query_peer_xp_matcher.finish(
        Message(
            [
                MessageSegment.at(event.user_id),
                MessageSegment.text(" "),
                MessageSegment.at(target),
                MessageSegment.text(f"\n{text}"),
            ]
        )
    )


@jmv_matcher.handle()
async def handle_jmv(bot: Bot, event: MessageEvent) -> None:
    """处理 jmv … 触发（查车详情）。"""
    text = _plain_text(event)
    argv = _build_jmv_cmd(text)
    if not argv:
        return
    await _handle_jmv(bot, event, argv)


@jm_matcher.handle()
async def handle_jm(bot: Bot, event: MessageEvent) -> None:
    """处理 jm… 触发（下载拼图）。"""
    text = _plain_text(event)
    if text in {
        "jm帮助",
        "jm 帮助",
        "jm xp",
        "jmxp",
        "xp记录",
        "jm日榜",
        "jm 日榜",
        "jm每日top",
        "每日top",
    }:
        return
    argv = _build_jm_cmd(text)
    if not argv:
        await jm_matcher.finish(
            Message(
                [
                    MessageSegment.at(event.user_id),
                    MessageSegment.text(" 未能从内容中提取数字，例如：jm350234\n发送 jm帮助 查看说明"),
                ]
            )
        )
    await _handle_jmcomic(bot, event, argv)
