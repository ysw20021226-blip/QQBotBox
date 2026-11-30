@echo off
chcp 65001 >nul
cd /d "%~dp0"

REM NapCat 通常以管理员运行，普通权限杀不掉 → 本脚本自动提权
net session >nul 2>&1
if %ERRORLEVEL% NEQ 0 (
    echo 正在请求管理员权限以停止 NapCat...
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

echo [管理员] 正在停止机器人相关进程...
echo.

REM NoneBot / gsuid
powershell -NoProfile -Command ^
  "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | Where-Object { $_.CommandLine -match 'bot\.py|gsuid_core|uv run core|qq机器人' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; Write-Host ('stopped python ' + $_.ProcessId) }"

REM NapCat 启动器（管理员下可杀）
taskkill /F /IM NapCatWinBootMain.exe >nul 2>&1
if %ERRORLEVEL% EQU 0 (
    echo stopped NapCatWinBootMain
) else (
    echo NapCatWinBootMain 未运行或已结束
)

REM 可选：结束由 NapCat 拉起、仍占用 6099 的残留（谨慎，仅提示）
echo.
echo 完成。若 QQ 窗口还在，可手动关掉机器人用的那个 QQ。
pause
