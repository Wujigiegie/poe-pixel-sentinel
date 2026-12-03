@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在打包…
pyinstaller --noconfirm --clean --onefile --windowed ^
  --name "流放之路像素哨兵" ^
  --icon app.ico ^
  --add-data "app.ico;." ^
  --collect-all customtkinter ^
  --collect-all pystray ^
  poe_pixel_sentinel.py
echo.
echo 完成，产物在 dist\流放之路像素哨兵.exe
pause
