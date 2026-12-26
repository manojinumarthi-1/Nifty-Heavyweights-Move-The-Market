@echo off
cd /d "%~dp0"
echo ============================================================================
echo  Launching Chrome (Remote Debugging Port 9222) for GoCharting Pro Capture
echo ============================================================================
echo  1. If not logged in yet, sign into GoCharting Pro in this Chrome window.
echo  2. Make sure your default 1-minute template is visible.
echo  3. Leave this Chrome window open and run gocharting_futures_capture.ipynb!
echo ============================================================================
start "" "C:\Program Files\Google\Chrome\Application\chrome.exe" --remote-debugging-port=9222 --user-data-dir="%~dp0.chrome_gocharting_profile" --start-maximized "https://gocharting.com/terminal?ticker=NSE:NIFTY"
