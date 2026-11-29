@echo off
chcp 65001 >nul
setlocal
set ADB=C:\platform-tools\adb.exe
if "%PHONE%"=="" set PHONE=127.0.0.1:5555

echo ============================================
echo   Batch apply - translation into Jellyfin
echo ============================================
echo.
echo Local model only, no online translation.
echo Japanese overviews only; titles untouched.
echo Takes about 1-1.5 hours. Keep phone connected.
echo.

if not exist "%ADB%" goto NOADB

"%ADB%" connect %PHONE% >nul 2>&1
"%ADB%" push "%~dp0batch_overview.py" /sdcard/batch_overview.py >nul 2>&1
"%ADB%" push "%~dp0run_overview.sh" /sdcard/run_overview.sh >nul 2>&1
"%ADB%" shell su -c "sh /sdcard/run_overview.sh --apply"
"%ADB%" pull /sdcard/overview_report.json "%~dp0overview_report.json" >nul 2>&1
"%ADB%" pull /sdcard/overview_done.json "%~dp0overview_done.json" >nul 2>&1

echo.
echo Done. Report: overview_report.json
echo Refresh Jellyfin with Ctrl+F5.
goto END

:NOADB
echo [ERROR] adb not found: %ADB%

:END
echo.
pause
