"""自定义示例插件：二次开发从这里改起。"""

from nonebot import on_fullmatch
from nonebot.adapters.onebot.v11 import MessageEvent
from nonebot.plugin import PluginMetadata

__plugin_meta__ = PluginMetadata(
    name="hello_custom",
    description="二次开发示例：回复 hello / 你好",
    usage="发送 hello 或 你好",
    type="application",
)

hello = on_fullmatch(("hello", "你好"), priority=5, block=True)


@hello.handle()
async def handle_hello(event: MessageEvent) -> None:
    """收到 hello / 你好 时回复。"""
    await hello.finish(f"你好，{event.get_user_id()}！这是自定义插件，可在此二次开发。")
