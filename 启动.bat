@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist "%~dp0runtime\python\pythonw.exe" (
    start "" "%~dp0runtime\python\pythonw.exe" "%~dp0poe_pixel_sentinel.py"
) else (
    start "" pythonw "%~dp0poe_pixel_sentinel.py"
)
exit
