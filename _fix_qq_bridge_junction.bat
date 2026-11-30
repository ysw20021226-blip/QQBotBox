@echo off
chcp 65001 >nul
REM 若 D:\qq-bridge 被残留空目录占用，注销/重启后双击本脚本即可接到 feiyu\qq-bridge。
cd /d C:\
if exist "D:\qq-bridge\src\bridge.js" (
  echo D:\qq-bridge 已可用，无需处理。
  pause
  exit /b 0
)
if exist "D:\qq-bridge" rmdir "D:\qq-bridge"
if exist "D:\qq-bridge" (
  echo 仍无法删除 D:\qq-bridge，请重启电脑后再运行本脚本。
  pause
  exit /b 1
)
mklink /J "D:\qq-bridge" "C:\Users\Seven\Desktop\qq机器人\feiyu\qq-bridge"
if exist "D:\qq-bridge\src\bridge.js" (
  echo 已创建 junction：D:\qq-bridge -^> feiyu\qq-bridge
) else (
  echo 创建失败
)
pause
