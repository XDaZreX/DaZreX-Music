@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
python -m pip install -U -r requirements.txt
if errorlevel 1 (
    echo Dependency installation failed.
    pause
    exit /b 1
)
python main.py
pause
