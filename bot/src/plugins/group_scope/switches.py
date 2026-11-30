"""运行时服务开关：各群 / 私聊可独立开关（热更新）。"""

from __future__ import annotations

import json
import time
from pathlib import Path

# bot/data/service_switches.json
SWITCHES_PATH = Path(__file__).resolve().parents[3] / "data" / "service_switches.json"

_DEFAULT = {
    "private": True,
    "groups": {},
    "always_on_users": [],
    "xp_privileged_users": [],
    "jm_roast_users": [],
}

_cache: dict | None = None
_cache_mtime: float = -1.0
_cache_at: float = 0.0


def _read_raw() -> dict:
    """从磁盘读取开关；损坏则回退默认。"""
    if not SWITCHES_PATH.exists():
        SWITCHES_PATH.parent.mkdir(parents=True, exist_ok=True)
        SWITCHES_PATH.write_text(
            json.dumps(_DEFAULT, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return json.loads(json.dumps(_DEFAULT))
    try:
        data = json.loads(SWITCHES_PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return json.loads(json.dumps(_DEFAULT))
        return data
    except Exception:
        return json.loads(json.dumps(_DEFAULT))


def load_switches(*, force: bool = False) -> dict:
    """
    读取开关（带短缓存，改文件后几秒内生效）。

    @param force 强制重读磁盘
    """
    global _cache, _cache_mtime, _cache_at
    now = time.time()
    if not force and _cache is not None and now - _cache_at < 1.5:
        return _cache
    try:
        mtime = SWITCHES_PATH.stat().st_mtime if SWITCHES_PATH.exists() else -1.0
    except OSError:
        mtime = -1.0
    if not force and _cache is not None and mtime == _cache_mtime:
        _cache_at = now
        return _cache
    data = _read_raw()
    _cache = data
    _cache_mtime = mtime
    _cache_at = now
    return data


def save_switches(data: dict) -> None:
    """写入开关文件并刷新缓存。"""
    global _cache, _cache_mtime, _cache_at
    SWITCHES_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = SWITCHES_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(SWITCHES_PATH)
    _cache = data
    try:
        _cache_mtime = SWITCHES_PATH.stat().st_mtime
    except OSError:
        _cache_mtime = time.time()
    _cache_at = time.time()


def always_on_users(data: dict | None = None) -> set[str]:
    """永远保持工作的 QQ 号集合。"""
    raw = (data or load_switches()).get("always_on_users") or []
    return {str(x).strip() for x in raw if str(x).strip()}


def is_user_always_on(user_id: int | str | None) -> bool:
    """是否为永远放行账号。"""
    if user_id is None:
        return False
    return str(user_id) in always_on_users()


def is_group_enabled(group_id: int | str, *, user_id: int | str | None = None) -> bool:
    """
    群是否开启服务。

    always_on 用户在任意群仍可用。
    """
    if is_user_always_on(user_id):
        return True
    data = load_switches()
    groups = data.get("groups") or {}
    key = str(group_id)
    if key in groups:
        return bool(groups[key])
    # 未登记的群：默认开（仍受 ALLOWED_GROUPS 约束）
    return True


def is_private_enabled(*, user_id: int | str | None = None) -> bool:
    """私聊是否开启；always_on 用户永远可用。"""
    if is_user_always_on(user_id):
        return True
    return bool(load_switches().get("private", True))
