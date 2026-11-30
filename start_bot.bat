@echo off
chcp 65001 >nul
cd /d "%~dp0"

REM 清除可能被写坏的 UTF-8 相关环境变量
set PYTHONUTF8=
set PYTHONIOENCODING=utf-8

echo [1/3] 启动早柚 gsuid_core ...
start "gsuid_core" /D "%~dp0gsuid_core" cmd /k "set PYTHONUTF8=& set PYTHONIOENCODING=utf-8& uv run core"

timeout /t 3 /nobreak >nul

echo [2/3] 启动 NoneBot2 ...
start "nonebot" /D "%~dp0bot" cmd /k "set PYTHONUTF8=& set PYTHONIOENCODING=utf-8& uv run bot.py"

echo.
echo [3/3] 请另开 NapCat（扫码登录 QQ），并配置 WebSocket 客户端：
echo       ws://127.0.0.1:8080/onebot/v11/ws
echo.
echo 早柚控制台: http://127.0.0.1:8765
echo NoneBot 监听: 127.0.0.1:8080
echo.
pause
