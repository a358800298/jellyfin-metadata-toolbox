@echo off
title MetaTube Batch - TRY 5 (safe test)
chcp 65001 >nul
cls

set "PYEXE=C:\Users\Administrator\.workbuddy\binaries\python\versions\3.13.12\python.exe"
if not exist "%PYEXE%" set "PYEXE=python"

echo.
echo   TEST RUN - only the first 5 items will be written.
echo.
"%PYEXE%" "%~dp0batch_scrape.py" --apply --limit 5

echo.
echo ---------------------------------------------
echo Check Jellyfin with Ctrl+F5. Press any key to close.
pause >nul
