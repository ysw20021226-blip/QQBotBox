"""把 gsuid-core 的 NoneBot2 主动推送改走 OneBot 真发。

GsCore 连接身份是 `NoneBot2`（`.env.prod` 的 `gsuid_core_botid`）。
GenshinUID 原逻辑会把该 bot_id 整包 `continue` 丢掉，只把 `log_*` 当日志。
定时鸣潮公告/兑换码因此显示「推送完毕」，群里却没有任何消息。
"""

from __future__ import annotations

from typing import Any

from nonebot.log import logger
from nonebot.plugin import PluginMetadata

__plugin_meta__ = PluginMetadata(
    name="gsuid_nb2_send",
    description="将 GsCore 的 NoneBot2 主动消息映射为 OneBot 发送",
    usage="自动生效，无需指令",
    type="application",
)


def _is_log_packet(msg: Any) -> bool:
    """是否为 GsCore 下发的 log_* 控制包（只写日志，不发 QQ）。"""
    content = getattr(msg, "content", None) or []
    if not content:
        return False
    first = content[0]
    packet_type = getattr(first, "type", None)
    return bool(packet_type and str(packet_type).startswith("log"))


def _apply_patch() -> None:
    """改写 GenshinUID 解码结果：非日志的 NoneBot2 包变成 onebot。"""
    try:
        import GenshinUID.client as gc
    except Exception as exc:
        logger.warning(f"[gsuid_nb2_send] 未能导入 GenshinUID.client: {exc}")
        return

    orig_decode = gc.msgjson.decode

    def decode(*args: Any, **kwargs: Any) -> Any:
        msg = orig_decode(*args, **kwargs)
        if getattr(msg, "bot_id", None) == "NoneBot2" and not _is_log_packet(msg):
            msg.bot_id = "onebot"
        return msg

    gc.msgjson.decode = decode

    orig_get_bot = gc._get_bot

    def _get_bot(bot_id: str) -> Any:
        if bot_id == "NoneBot2":
            bot_id = "onebot"
        return orig_get_bot(bot_id)

    gc._get_bot = _get_bot
    logger.success("[gsuid_nb2_send] 已启用：NoneBot2 主动推送走 OneBot")


_apply_patch()
