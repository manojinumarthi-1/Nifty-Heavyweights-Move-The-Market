@echo off
cd /d "%~dp0"
echo ====================================================================
echo  Daily Incremental 5-Page Backtesting PDF Updater (Nifty + Stocks)
echo ====================================================================
python daily_update_pdfs.py
echo.
pause
