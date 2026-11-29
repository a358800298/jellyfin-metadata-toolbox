@echo off
chcp 65001 >nul
setlocal
set ADB=C:\platform-tools\adb.exe
if "%PHONE%"=="" set PHONE=127.0.0.1:5555

echo ============================================
echo   Quick test - first 10 chars of one overview
echo ============================================
echo.
echo Local model only. About 20 sec. Nothing is written.
echo.

if not exist "%ADB%" goto NOADB

"%ADB%" connect %PHONE% >nul 2>&1
"%ADB%" push "%~dp0batch_overview.py" /sdcard/batch_overview.py >nul 2>&1
"%ADB%" push "%~dp0run_overview.sh" /sdcard/run_overview.sh >nul 2>&1
"%ADB%" shell su -c "sh /sdcard/run_overview.sh --chars 10"
"%ADB%" pull /sdcard/overview_report.json "%~dp0overview_report.json" >nul 2>&1
"%ADB%" pull /sdcard/overview_done.json "%~dp0overview_done.json" >nul 2>&1

echo.
echo Test done. Nothing changed in Jellyfin.
goto END

:NOADB
echo [ERROR] adb not found: %ADB%

:END
echo.
pause
