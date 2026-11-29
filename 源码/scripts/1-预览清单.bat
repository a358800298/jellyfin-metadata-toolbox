@echo off
title MetaTube Batch - PREVIEW (no changes)
chcp 65001 >nul
cls

set "PYEXE=C:\Users\Administrator\.workbuddy\binaries\python\versions\3.13.12\python.exe"
if not exist "%PYEXE%" set "PYEXE=python"

echo.
echo   PREVIEW MODE - nothing will be changed.
echo.
"%PYEXE%" "%~dp0batch_scrape.py" %*

echo.
echo ---------------------------------------------
echo Press any key to close.
pause >nul
