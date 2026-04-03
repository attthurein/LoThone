@echo off
chcp 65001 >nul 2>&1
title LoThone
cd /d "%~dp0"

REM Check if virtual environment exists
if not exist "venv" (
    echo Creating virtual environment...
    python -m venv venv
)

REM Activate virtual environment
echo Activating virtual environment...
call venv\Scripts\activate

REM Install dependencies if needed
echo Installing dependencies...
pip install -r requirements.txt

REM Copy .env if not exists
if not exist ".env" (
    echo Creating .env file from template...
    copy .env.example .env
)

REM Initialize database if needed
if not exist "LoThone.db" (
    echo Initializing database...
    python -c "from database import init_db; init_db()"
)

REM Run the application
echo.
echo ====================================
echo Starting LoThone P and L...
echo ====================================
echo.
echo Default admin credentials:
echo   Username: admin
echo   Password: Check the terminal output above for the auto-generated temp password
echo.
echo Open http://127.0.0.1:5000 in your browser
echo.

python app.py

pause
