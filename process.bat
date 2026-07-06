@echo off
setlocal
cd /d "%~dp0"

echo ====================================================
echo PDF Image Extractor (CSV Based)
echo ====================================================

:: Check if Python is available
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo ERROR: Python not found. Please install Python to run this script.
    pause
    exit /b 1
)

:: Run the python processor
python process.py

echo.
echo ====================================================
echo All rows processed.
echo ====================================================
pause