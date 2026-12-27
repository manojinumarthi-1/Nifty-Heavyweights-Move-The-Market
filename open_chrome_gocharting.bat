@echo off
cd /d "%~dp0"
echo ============================================================================
echo  Launching Chrome (Remote Debugging Port 9222) for GoCharting Pro Capture
echo ============================================================================
echo  1. If not logged in yet, sign into GoCharting Pro in this Chrome window.
echo  2. Make sure your default 1-minute template is visible (Invert Scale OFF).
echo  3. Click the right-side panel button so "Expired Contracts" is visible.
echo  4. Leave this Chrome window open and return to the terminal to press [y].
echo ============================================================================
start "" "C:\Program Files\Google\Chrome\Application\chrome.exe" ^
  --remote-debugging-port=9222 ^
  --user-data-dir="%~dp0.chrome_gocharting_profile" ^
  --start-maximized ^
  --hide-crash-restore-bubble ^
  --disable-session-crashed-bubble ^
  --no-first-run ^
  "https://gocharting.com/terminal?ticker=NSE:NIFTY"
