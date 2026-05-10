@echo off
cd /d "%~dp0"
python -m PyInstaller --noconfirm --clean --onefile --windowed --name CryptoMiniMonitor_visible_tray crypto_monitor.py
echo.
echo Done. Portable exe:
echo %~dp0dist\CryptoMiniMonitor_visible_tray.exe
pause
