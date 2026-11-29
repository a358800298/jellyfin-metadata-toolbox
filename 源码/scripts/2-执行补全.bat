@echo off
title MetaTube Batch - APPLY (writes title + cover)
chcp 65001 >nul
cls

set "PYEXE=C:\Users\Administrator\.workbuddy\binaries\python\versions\3.13.12\python.exe"
if not exist "%PYEXE%" set "PYEXE=python"

echo.
echo   APPLY MODE - this WILL change titles and covers.
echo   Press Ctrl+C now if you are not ready.
echo.
timeout /t 5

"%PYEXE%" "%~dp0batch_scrape.py" --apply %*

echo.
echo ---------------------------------------------
echo Press any key to close.
pause >nul
