@echo off
cd /d "%~dp0"
echo ============================================================================
echo  Daily Incremental 7-Page PDF Updater (Unattended — No Chrome Popup)
echo  - Syncs Zerodha 1m candles + Builds new 7-page PDFs + Pushes to GitHub
echo  - Tracks any dates missing Futures charts in missing_futures_dates.json
echo ============================================================================
python daily_update_pdfs.py
echo.
pause
