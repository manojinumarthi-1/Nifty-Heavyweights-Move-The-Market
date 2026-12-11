@echo off
setlocal
cd /d "%~dp0"

echo ================================================================================
echo      SYNCING NIFTY-HEAVYWEIGHTS-MOVE-THE-MARKET REPORTS TO GITHUB (PUBLIC)
echo ================================================================================
echo.

python git_sync.py

echo.
echo ================================================================================
echo                       Finished GitHub Sync Check!
echo ================================================================================
pause
