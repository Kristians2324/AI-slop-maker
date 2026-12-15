@echo off
title Connect YouTube Channel Once (OAuth 2.0)
cd /d "%~dp0"
echo =====================================================================
echo   ONE-TIME YOUTUBE CHANNEL OAUTH CONNECTION (0 Chat Tokens)
echo =====================================================================
if not exist "credentials" mkdir "credentials"
if not exist "credentials\client_secrets.json" (
    echo.
    echo [Step Needed] Place your Google Cloud Desktop OAuth JSON at:
    echo   "%~dp0credentials\client_secrets.json"
    echo.
    echo Opening credentials folder and YOUTUBE_SETUP_GUIDE.md for you now...
    start "" explorer.exe "%~dp0credentials"
    start "" "%~dp0YOUTUBE_SETUP_GUIDE.md"
    echo.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" run_pipeline.py --auth-youtube
echo.
pause
