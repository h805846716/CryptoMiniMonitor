@echo off
setlocal
cd /d "%~dp0"
python -m unittest discover -v || exit /b 1
python -m PyInstaller --noconfirm --clean --onefile --windowed --name CryptoMiniMonitor_visible_tray crypto_monitor.py || exit /b 1
echo Done. Portable exe:
echo "%~dp0dist\CryptoMiniMonitor_visible_tray.exe"
