"""哔咔（Picacg）插件：与 JM 禁漫隔离，指令前缀 pica/哔咔。"""

from __future__ import annotations

import json
from pathlib import Path

from nonebot import on_fullmatch
from nonebot.adapters.onebot.v11 import Message, MessageEvent, MessageSegment
from nonebot.plugin import PluginMetadata

from ..group_scope import make_jm_rule

__plugin_meta__ = PluginMetadata(
    name="pica_comic",
    description="哔咔 Picacg：搜本/详情/下载（脚手架，与 jm_comic 隔离）",
    usage="pica帮助",
    type="application",
)

ROOT_DIR = Path(__file__).resolve().parents[4]
SECRETS_PATH = ROOT_DIR / "manager" / "secrets.json"
DATA_DIR = ROOT_DIR / "bot" / "data" / "pica_cache"

# 暂时与 JM 同群白名单，避免改 .env；互不影响 matcher
_pica_rule = make_jm_rule()

PICA_HELP_TEXT = """\
【哔咔 Pica 帮助】（脚手架）
当前仅帮助可用，搜/下尚未接入，不会影响 jm 指令。

计划中：
pica搜 <关键词> — 搜索
picav <id> — 查详情
pica <id> — 下载拼图转发
pica日榜 — 排行

配置：在 manager/secrets.json 填写
pica_email / pica_password / pica_proxy（可选）
"""


def load_pica_secrets() -> dict:
    """
    读取哔咔相关密钥。

    @returns 含 pica_email / pica_password / pica_proxy 的字典
    """
    if not SECRETS_PATH.exists():
        return {}
    try:
        data = json.loads(SECRETS_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def pica_credentials_ready() -> bool:
    """是否已配置哔咔账号密码。"""
    s = load_pica_secrets()
    email = str(s.get("pica_email") or "").strip()
    password = str(s.get("pica_password") or "").strip()
    return bool(email and password)


help_matcher = on_fullmatch(
    ("pica帮助", "pica 帮助", "哔咔帮助", "哔咔 帮助"),
    priority=-2,
    block=True,
    rule=_pica_rule,
)


@help_matcher.handle()
async def handle_pica_help(event: MessageEvent) -> None:
    """回复哔咔帮助；附带账号配置状态。"""
    ready = pica_credentials_ready()
    status = "账号已配置，可继续接搜/下" if ready else "尚未配置 pica_email/pica_password"
    await help_matcher.finish(
        Message(
            [
                MessageSegment.at(event.user_id),
                MessageSegment.text(f"\n{PICA_HELP_TEXT}\n状态：{status}"),
            ]
        )
    )
