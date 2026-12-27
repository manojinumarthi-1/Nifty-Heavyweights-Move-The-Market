@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0"
title Nifty Heavyweights — Control Center

:MENU
cls
echo ============================================================================
echo              NIFTY HEAVYWEIGHTS — BACKTESTING CONTROL CENTER
echo ============================================================================
echo.
echo   [1] Normal Daily PDF Update (Unattended — No Chrome, Auto GitHub Push)
echo   [2] Capture MISSING Futures Charts + Auto-Rebuild Their PDFs + GitHub Push
echo       (Opens Chrome cleanly, waits for your [y/n] after side-panel click)
echo   [3] Capture Futures Charts by Regime (trend / reversals / sideways / mixed)
echo   [4] Capture Single Date Futures Chart + Rebuild That PDF + GitHub Push
echo   [5] List All PDF Dates Missing Futures Charts (Status Check)
echo   [6] Full Batch Rebuild of ALL 7-Page PDFs (Zero-RAM-Leak + GitHub Push)
echo   [7] Launch Live Option Chain OI Viewer (Port 8091)
echo   [8] Push Pending Files to GitHub (Manual Flush)
echo   [9] Open Chrome for GoCharting Pro (Port 9222, Clean Launch)
echo   [0] Exit
echo.
echo ============================================================================
set /p choice="Select an option [0-9]: "

if "%choice%"=="1" goto OPT1
if "%choice%"=="2" goto OPT2
if "%choice%"=="3" goto OPT3
if "%choice%"=="4" goto OPT4
if "%choice%"=="5" goto OPT5
if "%choice%"=="6" goto OPT6
if "%choice%"=="7" goto OPT7
if "%choice%"=="8" goto OPT8
if "%choice%"=="9" goto OPT9
if "%choice%"=="0" goto END

echo Invalid selection. Try again.
timeout /t 2 >nul
goto MENU

:OPT1
echo.
echo [1] Running Normal Daily Incremental 7-Page PDF Update...
python -u daily_update_pdfs.py
echo.
pause
goto MENU

:OPT2
echo.
echo [2] Capturing MISSING Futures Charts + Rebuilding Their 7-Page PDFs + GitHub Push...
python -u gocharting_fut_capture.py --regime missing --auto-launch-chrome --rebuild-pdfs
echo.
pause
goto MENU

:OPT3
echo.
echo Available regimes: trend | trend_bullish | trend_bearish | reversals | sideways | mixed | all
set /p reg="Enter regime name: "
set /p do_reb="Rebuild updated PDFs and push to GitHub after capture? [y/n]: "
if /i "%do_reb%"=="y" (
    python -u gocharting_fut_capture.py --regime %reg% --auto-launch-chrome --rebuild-pdfs
) else (
    python -u gocharting_fut_capture.py --regime %reg% --auto-launch-chrome
)
echo.
pause
goto MENU

:OPT4
echo.
set /p target_d="Enter date (YYYY-MM-DD, e.g. 2026-12-24): "
set /p force_f="Force overwrite if PNG already exists? [y/n]: "
if /i "%force_f%"=="y" (
    python -u gocharting_fut_capture.py --date %target_d% --force --auto-launch-chrome --rebuild-pdfs
) else (
    python -u gocharting_fut_capture.py --date %target_d% --auto-launch-chrome --rebuild-pdfs
)
echo.
pause
goto MENU

:OPT5
echo.
python -u gocharting_fut_capture.py --list-missing
echo.
pause
goto MENU

:OPT6
echo.
set /p confirm_all="This regenerates ALL 7-page PDFs (~30 min). Continue? [y/n]: "
if /i not "%confirm_all%"=="y" goto MENU
python -u batch_pdf_generator.py
echo.
pause
goto MENU

:OPT7
echo.
echo Launching Live Option Chain OI Viewer on http://127.0.0.1:8091 ...
start "" cmd /c "start_8091.bat"
timeout /t 2 >nul
goto MENU

:OPT8
echo.
python -u git_sync.py
echo.
pause
goto MENU

:OPT9
echo.
call open_chrome_gocharting.bat
timeout /t 2 >nul
goto MENU

:END
echo Goodbye!
exit /b 0
