@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 调试模式：控制台会显示报错，日志同时写入 logs\ocr_trigger.log
echo 关闭这个控制台窗口会直接结束程序。
echo.
if exist "%~dp0runtime\python\python.exe" (
    "%~dp0runtime\python\python.exe" "%~dp0poe_pixel_sentinel.py"
) else (
    python "%~dp0poe_pixel_sentinel.py"
)
echo.
echo 程序已退出，按任意键关闭。
pause >nul
