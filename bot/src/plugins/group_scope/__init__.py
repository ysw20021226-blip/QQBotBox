"""群 / 私聊范围：白名单 + 开关；开着的群都做 JM，仅 WW_GROUPS 额外做鸣潮。"""

from __future__ import annotations

from nonebot import get_driver, logger
from nonebot.adapters.onebot.v11 import (
    Bot,
    Event,
    GroupMessageEvent,
    Message,
    MessageEvent,
    MessageSegment,
    MetaEvent,
    PrivateMessageEvent,
)
from nonebot.exception import IgnoredException
from nonebot.matcher import Matcher
from nonebot.message import event_preprocessor, run_preprocessor
from nonebot.plugin import PluginMetadata
from nonebot.rule import Rule
from pydantic import BaseModel, Field

from .switches import (
    is_group_enabled,
    is_private_enabled,
    is_user_always_on,
)

__plugin_meta__ = PluginMetadata(
    name="group_scope",
    description="群白名单 + 开关：开着的群做 JM，仅 WW_GROUPS 做鸣潮",
    usage="配置 ALLOWED_GROUPS / WW_GROUPS / ALLOW_PRIVATE",
    type="application",
)


class ScopeConfig(BaseModel):
    """范围配置（对应 .env）。"""

    allowed_groups: list[str] = Field(default_factory=list)
    ww_groups: list[str] = Field(default_factory=list)
    jm_groups: list[str] = Field(default_factory=list)
    allow_private: bool = False


PRIVATE_DENY_NOT_MEMBER = (
    "私聊 JM 仅对「终鸣崩瓦批MC交流群 / 放松群」成员开放（且群开关已开）。"
    "请先加入上述群后再私聊，或直接在群里发 jm帮助。"
)
PRIVATE_DENY_SWITCH_OFF = "私聊服务当前已关闭，请在控制台打开「私聊」开关，或在群里使用。"


def _as_str_list(raw: object) -> list[str]:
    """把配置值规范成去空白的字符串列表。"""
    if raw is None:
        return []
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, (list, tuple, set)):
        return []
    return [str(g).strip() for g in raw if str(g).strip()]


def load_scope() -> ScopeConfig:
    """从 NoneBot 全局配置读取范围。

    白名单内、开关打开的群一律做 JM；鸣潮仅 ``WW_GROUPS``。
    ``jm_groups`` 以 ``JM_GROUPS`` 为准（未配则等同白名单）。
    """
    raw = get_driver().config.model_dump()
    allowed = _as_str_list(raw.get("allowed_groups"))
    ww = _as_str_list(raw.get("ww_groups"))
    jm_extra = _as_str_list(raw.get("jm_groups"))
    merged = list(dict.fromkeys([*allowed, *ww, *jm_extra]))
    jm = list(jm_extra) if jm_extra else list(allowed)
    return ScopeConfig(
        allowed_groups=merged,
        ww_groups=ww,
        jm_groups=jm,
        allow_private=bool(raw.get("allow_private", False)),
    )


async def user_in_groups(bot: Bot, user_id: int, group_ids: list[str] | set[str]) -> bool:
    """
    判断用户是否为指定群之一的成员。

    @param bot OneBot Bot
    @param user_id QQ 号
    @param group_ids 群号列表
    """
    for gid in group_ids:
        try:
            await bot.get_group_member_info(
                group_id=int(gid),
                user_id=int(user_id),
                no_cache=False,
            )
            return True
        except Exception:
            continue
    return False


async def user_in_enabled_groups(
    bot: Bot,
    user_id: int,
    group_ids: list[str] | set[str],
) -> bool:
    """是否为「开关已开」的指定群之一的成员。"""
    for gid in group_ids:
        if not is_group_enabled(gid, user_id=user_id):
            continue
        try:
            await bot.get_group_member_info(
                group_id=int(gid),
                user_id=int(user_id),
                no_cache=False,
            )
            return True
        except Exception:
            continue
    return False


def make_jm_rule() -> Rule:
    """JM 插件用：目标群内，或成员私聊；尊重控制台开关。"""

    async def _check(event: Event, bot: Bot) -> bool:
        cfg = load_scope()
        jm = set(cfg.jm_groups)
        uid = getattr(event, "user_id", None)
        if isinstance(event, GroupMessageEvent):
            gid = str(event.group_id)
            if gid not in jm:
                return False
            return is_group_enabled(gid, user_id=uid)
        if isinstance(event, PrivateMessageEvent):
            if not cfg.allow_private:
                return False
            if not is_private_enabled(user_id=uid):
                return False
            if is_user_always_on(uid):
                return True
            return await user_in_enabled_groups(bot, event.user_id, jm)
        return False

    return Rule(_check)


async def _tip_private(bot: Bot, event: MessageEvent, text: str) -> None:
    """私聊拦截时给出说明（避免完全无回复）。"""
    if not isinstance(event, PrivateMessageEvent):
        return
    try:
        await bot.send(event, Message(text))
    except Exception as e:
        logger.debug(f"[group_scope] 私聊提示发送失败: {e}")


@event_preprocessor
async def filter_group_scope(event: Event, bot: Bot) -> None:
    """
    总闸：白名单 + 控制台开关。

    - 放行 MetaEvent
    - always_on 用户永远放行（仍限白名单群 / 成员私聊）
    - 其它群忽略；关闭的群/私聊忽略
    """
    if isinstance(event, MetaEvent):
        return

    cfg = load_scope()
    if not cfg.allowed_groups:
        return

    allowed = set(cfg.allowed_groups)
    gid = getattr(event, "group_id", None)
    uid = getattr(event, "user_id", None)

    if gid is None:
        if not cfg.allow_private:
            await _tip_private(bot, event, PRIVATE_DENY_SWITCH_OFF)
            raise IgnoredException("ignored: private disabled")
        if uid is None:
            raise IgnoredException("ignored: private without user_id")
        if is_user_always_on(uid):
            return
        if not is_private_enabled(user_id=uid):
            await _tip_private(bot, event, PRIVATE_DENY_SWITCH_OFF)
            raise IgnoredException("ignored: private switch off")
        # 私聊只给「开关已开」的白名单群成员
        if not await user_in_enabled_groups(bot, int(uid), allowed):
            logger.info(f"[group_scope] 私聊拒绝：{uid} 不在已开启群成员中")
            await _tip_private(bot, event, PRIVATE_DENY_NOT_MEMBER)
            raise IgnoredException(f"ignored: private user {uid} not in enabled groups")
        return

    if str(gid) not in allowed:
        raise IgnoredException(f"ignored: group {gid} not in ALLOWED_GROUPS")

    if not is_group_enabled(gid, user_id=uid):
        raise IgnoredException(f"ignored: group {gid} switch off")


def _is_genshinuid_matcher(matcher: Matcher) -> bool:
    """是否为转发早柚的 GenshinUID 匹配器。"""
    name = (matcher.plugin_name or "").lower()
    module = (getattr(matcher, "module_name", None) or matcher.module or "").lower()
    return name == "genshinuid" or "genshinuid" in module


@run_preprocessor
async def block_ww_outside_ww_groups(matcher: Matcher, event: Event, bot: Bot) -> None:
    """
    鸣潮 / 早柚（GenshinUID）仅在 WW_GROUPS 生效。

    JM 专用群（如 608010194）里的消息不再转给 gsuid_core。
    私聊仅 WW 群成员可走早柚（登录等）。
    """
    if not _is_genshinuid_matcher(matcher):
        return

    cfg = load_scope()
    ww = set(cfg.ww_groups)
    if not ww:
        return

    if isinstance(event, GroupMessageEvent):
        if str(event.group_id) not in ww:
            logger.debug(f"[group_scope] skip GenshinUID in group {event.group_id}")
            raise IgnoredException("ww disabled in this group")
        return

    if isinstance(event, PrivateMessageEvent):
        if not await user_in_enabled_groups(bot, event.user_id, ww):
            logger.debug(f"[group_scope] skip GenshinUID private for {event.user_id}")
            raise IgnoredException("ww private only for ww group members")
