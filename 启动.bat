@echo off
chcp 65001 >nul
cd /d "%~dp0"
start "" pythonw "poe_pixel_sentinel.py"
exit
