@echo off
chcp 65001 >nul
cd /d "%~dp0gsuid_core"
echo 从 manager\qq_uid_map.json 导入 QQ-UID 绑定...
uv run python "%~dp0manager\import_uid_bind.py"
pause
