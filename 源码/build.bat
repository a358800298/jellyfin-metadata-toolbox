@echo off
rem =====================================================================
rem  Jellyfin ToolBox - one-command build  (round 12 / step 2)
rem  Order: clean -> PyInstaller(spec) -> artifact assertions -> smoke -> dist-r13
rem  Interpreter is PINNED: codex Python 3.12.14 + PyInstaller 6.22.3.
rem  Relative paths + env vars only; no D:\ and no user name hardcoded.
rem  ASCII only on purpose: cmd.exe mangles UTF-8 comments inside .bat files.
rem  Chinese file names are resolved from the file system by wildcard.
rem =====================================================================
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"

set "PY_EXE=%CODEX_PY%"
if not defined PY_EXE set "PY_EXE=%USERPROFILE%\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
if not exist "%PY_EXE%" goto no_py

set "DIST=dist-r13"
set "WORK=build-r13"
set "TMPD=%TEMP%\jf-build"
if not exist "%TMPD%" mkdir "%TMPD%"

rem ---- resolve the spec by wildcard (file name contains non-ASCII) ----
set "SPEC="
for %%f in (*onefile.spec) do set "SPEC=%%f"
if not defined SPEC goto no_spec

rem ---- date stamp for the log name ----
if exist "%TMPD%\stamp.txt" del /q "%TMPD%\stamp.txt" >nul 2>&1
"%PY_EXE%" -c "import datetime,io;io.open(r'%TMPD%\stamp.txt','w').write(datetime.date.today().isoformat().replace('-',''))" >nul 2>&1
set "STAMP=unknown"
if exist "%TMPD%\stamp.txt" set /p STAMP=<"%TMPD%\stamp.txt"

if not exist logs mkdir logs
set "LOG=logs\build_%STAMP%.log"
>>"%LOG%" echo === build %STAMP% ===
>>"%LOG%" echo interpreter: %PY_EXE%

rem ---------------------------------------------------------------- 1) versions
if exist "%TMPD%\pyver.txt" del /q "%TMPD%\pyver.txt" >nul 2>&1
if exist "%TMPD%\piver.txt" del /q "%TMPD%\piver.txt" >nul 2>&1
"%PY_EXE%" -c "import sys,io;io.open(r'%TMPD%\pyver.txt','w').write('.'.join(map(str,sys.version_info[:3])))" >nul 2>&1
"%PY_EXE%" -c "import io;io.open(r'%TMPD%\piver.txt','w').write(__import__('PyInstaller').__version__)" >nul 2>&1
set "PYVER="
set "PIVER="
if exist "%TMPD%\pyver.txt" set /p PYVER=<"%TMPD%\pyver.txt"
if exist "%TMPD%\piver.txt" set /p PIVER=<"%TMPD%\piver.txt"
>>"%LOG%" echo python %PYVER% / pyinstaller %PIVER%

if not "%PYVER%"=="3.12.14" (
    echo [FAIL] interpreter is "%PYVER%", must be 3.12.14 - pinned, to avoid half-broken builds
    >>"%LOG%" echo [FAIL] bad python "%PYVER%"
    goto fail
)
if not "%PIVER%"=="6.22.3" (
    echo [FAIL] PyInstaller is "%PIVER%", must be 6.22.3
    >>"%LOG%" echo [FAIL] bad pyinstaller "%PIVER%"
    goto fail
)
if not exist "backend\metatube-server-windows-amd64.exe" (
    echo [FAIL] missing backend\metatube-server-windows-amd64.exe - see backend\README.md
    goto fail
)

rem ---------------------------------------------------------------- 2) clean
echo [1/5] clean %WORK% and %DIST%
>>"%LOG%" echo --- clean ---
if exist "%WORK%" rmdir /s /q "%WORK%"
if exist "%DIST%" rmdir /s /q "%DIST%"

rem ---------------------------------------------------------------- 3) build
echo [2/5] PyInstaller build, log: %LOG%
"%PY_EXE%" -m PyInstaller "%SPEC%" --distpath "%DIST%" --workpath "%WORK%" --noconfirm >>"%LOG%" 2>&1
if errorlevel 1 (
    echo [FAIL] PyInstaller failed, see %LOG%
    goto fail
)

set "EXE="
for %%f in ("%DIST%\*.exe") do set "EXE=%%~ff"
if not defined EXE (
    echo [FAIL] no exe produced in %DIST%
    goto fail
)

rem ---------------------------------------------------------------- 4) asserts
rem  Module names inside the PYZ are zlib-compressed, so grepping the exe itself
rem  cannot find them. archive_viewer -r -l lists the UNCOMPRESSED table of
rem  contents - that is what we grep, real artifact-level evidence.
echo [3/5] artifact assertions: both pipelines alive + real sources packed
"%PY_EXE%" -m PyInstaller.utils.cliutils.archive_viewer -r -l "%EXE%" > "%TMPD%\toc.txt" 2>&1
if errorlevel 1 (
    echo [FAIL] cannot read artifact table of contents, see %TMPD%\toc.txt
    goto fail
)
findstr /C:"'core.pyexec'" "%TMPD%\toc.txt" >nul || goto fail_pyexec
findstr /C:"'paths'" "%TMPD%\toc.txt" >nul || goto fail_paths
findstr /C:"metatube-server-windows-amd64.exe" "%TMPD%\toc.txt" >nul || goto fail_backend
findstr /C:"scraper_sources.json" "%TMPD%\toc.txt" >nul || goto fail_assets
>>"%LOG%" echo   - core.pyexec in bundle: OK
>>"%LOG%" echo   - paths in bundle: OK
>>"%LOG%" echo   - backend exe in bundle: OK
>>"%LOG%" echo   - assets scraper_sources.json in bundle: OK
for %%F in ("%EXE%") do >>"%LOG%" echo   - size: %%~zF bytes
for %%F in ("%EXE%") do echo   - artifact %%~zF bytes

rem ---------------------------------------------------------------- 5) smoke
echo [4/5] clean-environment smoke, 5 items
"%PY_EXE%" "_dev\smoke_exe.py" --exe "%EXE%" > "%TMPD%\smoke.txt" 2>&1
set "RC=%ERRORLEVEL%"
type "%TMPD%\smoke.txt"
type "%TMPD%\smoke.txt" >>"%LOG%"
if not "%RC%"=="0" (
    echo [FAIL] smoke failed with code %RC%
    goto fail
)

echo [5/5] done
echo ============================================================
echo  artifact: %EXE%
echo  log     : %LOG%
echo  next    : python run_all.py --smoke
echo ============================================================
>>"%LOG%" echo [OK] build %STAMP%
exit /b 0

rem ---------------------------------------------------------------- exits
:no_py
echo [FAIL] pinned interpreter not found: %PY_EXE%
echo        set CODEX_PY to the codex Python 3.12.14 python.exe
exit /b 1

:no_spec
echo [FAIL] no *onefile.spec in this directory
exit /b 1

:fail_pyexec
echo [FAIL] core.pyexec missing from bundle - --_child dispatch is not packed
goto fail

:fail_paths
echo [FAIL] paths missing from bundle - install_https_support is not packed
goto fail

:fail_backend
echo [FAIL] backend binary missing from bundle - cannot scrape out of the box
goto fail

:fail_assets
echo [FAIL] assets\scraper_sources.json missing from bundle
goto fail

:fail
echo [FAIL] build aborted, last lines of the log:
if exist "%LOG%" powershell -NoProfile -Command "Get-Content -Tail 25 -Encoding UTF8 '%LOG%'" 2>nul
>>"%LOG%" echo [FAIL] build %STAMP%
exit /b 1
