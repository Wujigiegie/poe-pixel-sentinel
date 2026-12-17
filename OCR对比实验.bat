@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo OCR 预处理 A/B 对比（纯本地 WinRT，不联网）
echo.
if exist "%~dp0runtime\python\python.exe" (
    "%~dp0runtime\python\python.exe" "%~dp0OCR对比实验.py" %*
) else (
    python "%~dp0OCR对比实验.py" %*
)
echo.
pause
