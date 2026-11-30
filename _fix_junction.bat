@echo off
cd /d C:\
timeout /t 2 /nobreak >nul
rmdir D:\qq-bridge
if exist D:\qq-bridge (
  echo RMDIR_FAIL> C:\Users\Seven\Desktop\qq机器人\_junction_ok.txt
  exit /b 1
)
mklink /J D:\qq-bridge C:\Users\Seven\Desktop\qq机器人\feiyu\qq-bridge
if exist D:\qq-bridge\src\bridge.js (
  echo OK> C:\Users\Seven\Desktop\qq机器人\_junction_ok.txt
) else (
  echo LINK_FAIL> C:\Users\Seven\Desktop\qq机器人\_junction_ok.txt
)
