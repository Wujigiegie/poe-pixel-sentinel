@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在打包…
pyinstaller --noconfirm --clean --onefile --windowed ^
  --name "POE图像识别触发器" ^
  --icon app.ico ^
  --add-data "app.ico;." ^
  --collect-all customtkinter ^
  --collect-all pystray ^
  poe_ocr_trigger.py
echo.
echo 完成，产物在 dist\POE图像识别触发器.exe
pause
