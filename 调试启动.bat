@echo off
chcp 65001 >nul
cd /d "%~dp0"
python "poe_pixel_sentinel.py"
echo.
echo 程序已退出，按任意键关闭…
pause >nul
