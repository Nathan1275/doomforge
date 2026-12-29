@echo off
setlocal
cd /d "%~dp0\.."
python --version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python 3 is not installed or not on PATH.
    echo Please install Python 3.12 from https://www.python.org/downloads/
    pause
    exit /b 1
)
python -m pip install --quiet pyinstaller pillow
if errorlevel 1 (
    echo ERROR: Failed to install PyInstaller / Pillow.
    pause
    exit /b 1
)
python -m PyInstaller --clean --noconfirm doomforge.spec
if errorlevel 1 (
    echo ERROR: PyInstaller build failed.
    pause
    exit /b 1
)
echo.
echo Built standalone executable: %cd%\dist\DoomForge.exe
pause
