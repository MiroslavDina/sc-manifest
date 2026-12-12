@echo off
REM Local build of SCManifest.exe on Windows (alternative to GitHub Actions)
cd /d %~dp0
python -m pip install -r requirements.txt pyinstaller || exit /b 1
python -m PyInstaller --onefile --windowed --name SCManifest sc_client.py || exit /b 1
echo.
echo Done: dist\SCManifest.exe
