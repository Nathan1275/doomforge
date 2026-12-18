@echo off
setlocal
cd /d "%~dp0\.."
python -m pip install --quiet pyinstaller
if errorlevel 1 exit /b 1
python -m PyInstaller --clean --noconfirm doomforge.spec
if errorlevel 1 exit /b 1
echo Built standalone executable: %cd%\dist\DoomForge.exe
