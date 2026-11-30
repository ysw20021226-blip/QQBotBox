"""
批量将 QQ号 -> 鸣潮UID 写入早柚 WavesBind 数据库。

用法（在项目根目录或任意目录）：
  cd gsuid_core
  uv run python ..\\manager\\import_uid_bind.py

对照表：manager/qq_uid_map.json
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAP_PATH = Path(__file__).resolve().parent / "qq_uid_map.json"
GSUID_ROOT = ROOT / "gsuid_core"


def _ensure_path() -> None:
    """保证能 import gsuid 与插件。"""
    sys.path.insert(0, str(GSUID_ROOT))


async def main() -> None:
    """执行导入。"""
    _ensure_path()
    # 插件目录加入 path，便于 import WutheringWavesUID
    plugins_dir = GSUID_ROOT / "gsuid_core" / "plugins"
    sys.path.insert(0, str(plugins_dir))

    if not MAP_PATH.exists():
        print(f"找不到对照表: {MAP_PATH}")
        sys.exit(1)

    data = json.loads(MAP_PATH.read_text(encoding="utf-8"))
    bot_id = str(data.get("bot_id") or "NoneBot2")
    group_id = str(data.get("group_id") or "").strip()
    bindings: dict = data.get("bindings") or {}

    if not group_id or group_id.startswith("请改"):
        print("请先在 qq_uid_map.json 里把 group_id 改成真实群号")
        sys.exit(1)
    if not bindings:
        print("bindings 为空，请填写 QQ -> UID")
        sys.exit(1)

    from gsuid_core.utils.database.base_models import init_database
    from WutheringWavesUID.WutheringWavesUID.utils.database.models import WavesBind

    await init_database()

    ok = skip = fail = 0
    print(f"bot_id={bot_id} group_id={group_id} 共 {len(bindings)} 条")

    for qq, uid in bindings.items():
        if str(qq).startswith("_"):
            continue
        qq_s = str(qq).strip()
        uid_s = str(uid).strip()
        if not qq_s.isdigit() or not uid_s.isdigit():
            print(f"  SKIP 格式错误 qq={qq_s} uid={uid_s}")
            fail += 1
            continue

        code = await WavesBind.insert_waves_uid(
            qq_s,
            bot_id,
            uid_s,
            group_id or None,
            lenth_limit=9,
        )
        if code in (0, -2):
            await WavesBind.switch_uid_by_game(qq_s, bot_id, uid_s)
            if code == 0:
                print(f"  OK   绑定 {qq_s} -> {uid_s}")
                ok += 1
            else:
                print(f"  SKIP 已绑定 {qq_s} -> {uid_s}")
                skip += 1
        elif code == -1:
            print(f"  FAIL UID 位数不对（需9位） qq={qq_s} uid={uid_s}")
            fail += 1
        else:
            print(f"  FAIL code={code} qq={qq_s} uid={uid_s}")
            fail += 1

    print(f"完成：成功 {ok}，已存在 {skip}，失败 {fail}")
    print("注意：绑定只解决「查谁」。国服拉面板仍需该用户 ww登录（库街区），或使用已登录的 token。")


if __name__ == "__main__":
    asyncio.run(main())
