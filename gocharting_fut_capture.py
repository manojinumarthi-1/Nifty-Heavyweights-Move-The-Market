"""
GoCharting Pro — Automated 1-Minute Nifty Futures Chart Capturer (Selenium CDP)
===============================================================================
Attaches to Chrome (port 9222, saved GoCharting Pro profile `.chrome_gocharting_profile`),
waits for your `[y/n]` confirmation after you open the right-side panel once, then
automatically captures all requested 1-minute Nifty Futures charts into:

    fut_charts/YYYY-MM-DD_NIFTY_FUT_1m.png

Optionally (`--rebuild-pdfs`), immediately re-renders ONLY the newly captured dates'
7-page PDFs with their embedded Page 2 Futures charts and pushes them to GitHub!

Usage examples:
    python gocharting_fut_capture.py --list-missing
    python gocharting_fut_capture.py --regime missing --auto-launch-chrome --rebuild-pdfs
    python gocharting_fut_capture.py --regime trend --auto-launch-chrome
    python gocharting_fut_capture.py --date 2026-12-24 --auto-launch-chrome --rebuild-pdfs
"""

import argparse
import json
import os
import re
import socket
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import Select, WebDriverWait


BASE_DIR = Path(__file__).resolve().parent
REPORTS_DIR = BASE_DIR / "reports_pdf"
FUT_OUT_DIR = BASE_DIR / "fut_charts"
FUT_OUT_DIR.mkdir(parents=True, exist_ok=True)
MISSING_FUT_JSON = BASE_DIR / "missing_futures_dates.json"

CHROME_EXE = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
CHROME_PROFILE_DIR = str(BASE_DIR / ".chrome_gocharting_profile")

DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")

REGIME_FOLDERS = {
    "trend": [
        REPORTS_DIR / "Trend_Days" / "Bullish",
        REPORTS_DIR / "Trend_Days" / "Bearish",
    ],
    "trend_bullish": [REPORTS_DIR / "Trend_Days" / "Bullish"],
    "trend_bearish": [REPORTS_DIR / "Trend_Days" / "Bearish"],
    "reversals": [
        REPORTS_DIR / "Reversals" / "Bullish_to_Bearish",
        REPORTS_DIR / "Reversals" / "Bearish_to_Bullish",
    ],
    "sideways": [REPORTS_DIR / "Sideways_Days"],
    "mixed": [REPORTS_DIR / "Moderate_Mixed_Days"],
}
REGIME_FOLDERS["all"] = (
    REGIME_FOLDERS["trend"]
    + REGIME_FOLDERS["reversals"]
    + REGIME_FOLDERS["sideways"]
    + REGIME_FOLDERS["mixed"]
)

XPATHS = {
    "trading_widget_btn": '//*[@id="trading-widget-btn"]',
    "expired_fno_tab": '//*[@id="expiredfno-icontab"]',
    "spot_search_input": '//input[@placeholder="Search Underlying"]',
    "search_result_nifty50": '//*[@id="left-panel-content"]//*[@id="search-results"]/div/div[1]/div/div[1]',
    "futures_pill": '//*[@id="left-panel-content"]/div/div/div[3]/div/div[2]',
    "expiry_select": '//*[@id="left-panel-content"]/div/div/div[3]/div/select',
    "chart_svg_btn": '//*[@id="left-panel-content"]/div/div/div[5]/div/div/div[1]/div[2]/div/div/div[2]/span',
    "go_to_date_btn": '//*[@id="go-to-date-btn"]',
}

MONTH_ABBR = [
    "", "JAN", "FEB", "MAR", "APR", "MAY", "JUN",
    "JUL", "AUG", "SEP", "OCT", "NOV", "DEC",
]


def get_output_path(date_str: str) -> Path:
    return FUT_OUT_DIR / f"{date_str}_NIFTY_FUT_1m.png"


def has_valid_futures_png(date_str: str) -> bool:
    p = get_output_path(date_str)
    return p.exists() and p.stat().st_size > 20_000


def collect_dates_for_regime(regime: str) -> List[str]:
    if regime == "missing":
        all_dates = collect_dates_for_regime("all")
        return [d for d in all_dates if not has_valid_futures_png(d)]
    folders = REGIME_FOLDERS[regime]
    dates = set()
    for folder in folders:
        if not folder.exists():
            continue
        for pdf in folder.glob("*.pdf"):
            m = DATE_RE.search(pdf.name)
            if m:
                dates.add(m.group(1))
    return sorted(dates)


def sync_missing_futures_tracker() -> List[str]:
    """Scans all generated PDFs and writes missing_futures_dates.json."""
    missing = collect_dates_for_regime("missing")
    payload = {
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "missing_count": len(missing),
        "missing_dates": missing,
    }
    try:
        with open(MISSING_FUT_JSON, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
    except Exception:
        pass
    return missing


def _is_port_open(host: str, port: int, timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def ensure_chrome_running(port: int = 9222, auto_launch: bool = False) -> bool:
    """
    Ensures Chrome is listening on `port`.
    Returns True if THIS script launched Chrome (so we know whether to close it cleanly at the end).
    """
    if _is_port_open("127.0.0.1", port):
        print(f"[Chrome] Found existing Chrome debug session on port {port}.", flush=True)
        return False

    if not auto_launch:
        raise RuntimeError(
            f"Chrome is not listening on port {port}. "
            f"Either run `open_chrome_gocharting.bat` first or pass `--auto-launch-chrome`."
        )

    if not os.path.isfile(CHROME_EXE):
        raise RuntimeError(f"Chrome executable not found at: {CHROME_EXE}")

    print(f"[Chrome] Launching Chrome cleanly on port {port} (no crash-restore bubble)...", flush=True)
    subprocess.Popen(
        [
            CHROME_EXE,
            f"--remote-debugging-port={port}",
            f"--user-data-dir={CHROME_PROFILE_DIR}",
            "--start-maximized",
            "--hide-crash-restore-bubble",
            "--disable-session-crashed-bubble",
            "--no-first-run",
            "https://gocharting.com/terminal?ticker=NSE:NIFTY",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    for _ in range(30):
        if _is_port_open("127.0.0.1", port):
            time.sleep(3.0)
            return True
        time.sleep(1.0)
    raise RuntimeError(f"Timed out waiting for Chrome remote debugging port {port}.")


def graceful_close_chrome(driver):
    """
    Closes Chrome cleanly via Chrome DevTools Protocol (`Browser.close`) so Chrome
    saves `exit_type: Normal` and NEVER shows 'Chrome didn't shut down correctly — Restore?'.
    """
    try:
        print("[Chrome] Closing Chrome cleanly via CDP (Browser.close)...", flush=True)
        driver.execute_cdp_cmd("Browser.close", {})
        time.sleep(1.5)
    except Exception:
        pass
    try:
        driver.quit()
    except Exception:
        pass


def attach_to_chrome(port: int = 9222):
    chrome_opts = Options()
    chrome_opts.add_experimental_option("debuggerAddress", f"127.0.0.1:{port}")
    driver = webdriver.Chrome(options=chrome_opts)
    wait = WebDriverWait(driver, 15)

    found_gc = False
    for handle in driver.window_handles:
        driver.switch_to.window(handle)
        if "gocharting.com" in driver.current_url:
            found_gc = True
            break

    if not found_gc:
        driver.get("https://gocharting.com/terminal?ticker=NSE:NIFTY")
        time.sleep(5)

    print(f"[Connected] GoCharting tab: {driver.current_url}", flush=True)
    return driver, wait


def close_go_to_date_modal_if_open(driver):
    modals = driver.find_elements(By.CSS_SELECTOR, "#login-modal")
    if modals and modals[0].is_displayed():
        try:
            modals[0].find_element(By.CSS_SELECTOR, "button").click()
            time.sleep(0.4)
        except Exception:
            driver.execute_script(
                "const b = document.querySelector('#login-modal button'); if (b) b.click();"
            )
            time.sleep(0.4)


def open_expired_contracts_panel(driver, wait):
    """Clicks Expired Contracts tab (relies on user having opened the right-side rail once at startup)."""
    close_go_to_date_modal_if_open(driver)
    exp_tabs = driver.find_elements(By.XPATH, XPATHS["expired_fno_tab"])
    if not exp_tabs or not exp_tabs[0].is_displayed():
        tw = driver.find_elements(By.XPATH, XPATHS["trading_widget_btn"])
        if tw and tw[0].is_displayed():
            tw[0].click()
            time.sleep(0.8)
    wait.until(EC.element_to_be_clickable((By.XPATH, XPATHS["expired_fno_tab"]))).click()
    time.sleep(1.0)


def collapse_expired_panel_if_open(driver):
    try:
        sel_els = driver.find_elements(By.XPATH, XPATHS["expiry_select"])
        if sel_els and sel_els[0].is_displayed():
            driver.find_element(By.XPATH, XPATHS["expired_fno_tab"]).click()
            time.sleep(0.5)
    except Exception:
        pass


def select_nifty_spot_in_expired_panel(driver, wait):
    inp = wait.until(EC.visibility_of_element_located((By.XPATH, XPATHS["spot_search_input"])))
    inp.click()
    inp.send_keys(Keys.CONTROL, "a")
    inp.send_keys(Keys.BACKSPACE)
    inp.send_keys("NIFTY")
    time.sleep(1.5)

    candidates = driver.find_elements(By.XPATH, XPATHS["search_result_nifty50"])
    if not candidates:
        candidates = [
            el
            for el in driver.find_elements(By.XPATH, '//*[@id="search-results"]/div/div[1]/div/div[1]')
            if el.is_displayed()
        ]
    if not candidates:
        raise RuntimeError("Could not find visible NIFTY 50 dropdown item inside Expired Contracts!")
    candidates[-1].click()
    time.sleep(1.2)


def switch_to_futures_and_list_expiries(driver, wait) -> List[str]:
    fut_btn = wait.until(EC.element_to_be_clickable((By.XPATH, XPATHS["futures_pill"])))
    fut_btn.click()
    time.sleep(1.2)

    sel_el = wait.until(EC.visibility_of_element_located((By.XPATH, XPATHS["expiry_select"])))
    sel = Select(sel_el)
    expiries = [o.get_attribute("value") for o in sel.options if o.get_attribute("value")]
    print(f"[Expiries] Loaded {len(expiries)} monthly Futures expiries (latest expired: {expiries[0] if expiries else 'None'})", flush=True)
    return expiries


def pick_best_futures_expiry(target_date: str, expiries: List[str]) -> Optional[str]:
    valid = sorted(e for e in expiries if e >= target_date)
    return valid[0] if valid else None


def load_expired_futures_contract(driver, wait, best_exp: str):
    sel_el = wait.until(EC.visibility_of_element_located((By.XPATH, XPATHS["expiry_select"])))
    Select(sel_el).select_by_value(best_exp)
    time.sleep(1.5)

    chart_btn = wait.until(EC.element_to_be_clickable((By.XPATH, XPATHS["chart_svg_btn"])))
    chart_btn.click()
    time.sleep(3.5)
    print(f"[Contract] Loaded expired Futures contract for expiry {best_exp}", flush=True)


def compute_active_futures_ticker(target_date: str, latest_expired: Optional[str]) -> str:
    dt = datetime.strptime(target_date, "%Y-%m-%d")
    year = dt.year
    month = dt.month
    if latest_expired:
        exp_dt = datetime.strptime(latest_expired, "%Y-%m-%d")
        if (dt.year, dt.month) == (exp_dt.year, exp_dt.month) and dt > exp_dt:
            month += 1
            if month > 12:
                month = 1
                year += 1
    yy = str(year)[-2:]
    mon = MONTH_ABBR[month]
    return f"NSE:NIFTY{yy}{mon}FUT"


def load_active_futures_contract(driver, ticker: str):
    url = f"https://gocharting.com/terminal?ticker={ticker}"
    print(f"[Contract] Loading LIVE active Futures contract: {ticker}", flush=True)
    driver.get(url)
    time.sleep(8.0)


def _set_num_input(modal, name: str, val_str: str):
    el = modal.find_element(By.CSS_SELECTOR, f'input[name="{name}"]')
    el.click()
    el.send_keys(Keys.CONTROL + "a")
    el.send_keys(val_str)
    time.sleep(0.15)


def drag_chart_horizontal(driver, start_x: int = 160, start_y: int = 648, dx: int = 410, steps: int = 14):
    if dx == 0:
        return
    actions = ActionChains(driver)
    actions.w3c_actions.pointer_action.move_to_location(start_x, start_y)
    actions.w3c_actions.pointer_action.pointer_down()
    step_dx = dx / steps
    for i in range(1, steps + 1):
        actions.w3c_actions.pointer_action.move_to_location(
            int(round(start_x + step_dx * i)),
            int(round(start_y)),
        )
        actions.w3c_actions.pointer_action.pause(0.025)
    actions.w3c_actions.pointer_action.pointer_up()
    actions.perform()


def go_to_exact_date(
    driver,
    wait,
    target_date: str,
    hour12: str = "09",
    minute: str = "20",
    am_pm: str = "am",
    wait_sec: int = 30,
):
    dt = datetime.strptime(target_date, "%Y-%m-%d")

    modals = driver.find_elements(By.CSS_SELECTOR, "#login-modal")
    if not modals or not modals[0].is_displayed():
        wait.until(EC.element_to_be_clickable((By.XPATH, XPATHS["go_to_date_btn"]))).click()
        time.sleep(0.8)

    modal = wait.until(EC.visibility_of_element_located((By.CSS_SELECTOR, "#login-modal")))

    _set_num_input(modal, "year", f"{dt.year:04d}")
    _set_num_input(modal, "month", f"{dt.month:02d}")
    _set_num_input(modal, "day", f"{dt.day:02d}")
    _set_num_input(modal, "hour12", hour12)
    _set_num_input(modal, "minute", minute)
    Select(modal.find_element(By.CSS_SELECTOR, 'select[name="amPm"]')).select_by_value(am_pm.lower())
    time.sleep(0.3)

    dt_val = modal.find_element(By.CSS_SELECTOR, 'input[name="datetime"]').get_attribute("value")
    apply_btn = modal.find_element(By.XPATH, './/button[normalize-space(.)="Apply"]')
    apply_btn.click()
    print(f"  [GoToDate] {target_date} ({dt_val}) -> waiting {wait_sec}s...", flush=True)
    time.sleep(wait_sec)


def rebuild_pdfs_for_dates(dates_to_rebuild: List[str], push_github: bool = True):
    """Re-renders ONLY the specified dates' 7-page PDFs (embedding new Futures charts) & pushes to GitHub."""
    if not dates_to_rebuild:
        return
    print("\n" + "=" * 65, flush=True)
    print(f"[PDF Rebuild] Rebuilding 7-page PDFs for {len(dates_to_rebuild)} newly captured date(s)...", flush=True)
    from batch_pdf_generator import build_all_tasks, render_single_day_pdf_task
    from git_sync import sync_pending_to_github

    tasks, summary_df = build_all_tasks(start_date="2025-08-29")
    date_set = set(dates_to_rebuild)
    matching = [t for t in tasks if t["target_date"] in date_set]

    updated_files = []
    ok_count = 0
    for idx, t in enumerate(matching, 1):
        ok, d_str, info = render_single_day_pdf_task(t)
        if ok:
            ok_count += 1
            updated_files.append(t["pdf_path"])
            print(f"  [{idx}/{len(matching)}] Rebuilt 7-page PDF: {t['folder_rel']}/{t['pdf_filename']}", flush=True)
        else:
            print(f"  [{idx}/{len(matching)}] FAILED {d_str}: {info}", flush=True)

    if push_github and updated_files:
        d_preview = ", ".join(sorted(date_set)[:5])
        if len(date_set) > 5:
            d_preview += f" (+{len(date_set) - 5} more)"
        res = sync_pending_to_github(
            new_files=updated_files,
            commit_message=f"Added Nifty Futures charts to {ok_count} 7-page PDF(s): {d_preview}",
            push_remote=True,
        )
        print(f"[GitHub Sync] {res.get('message')} (synced: {res.get('synced_count')}, queued: {res.get('queued_count')})", flush=True)
    print("=" * 65, flush=True)


def capture_dates(
    dates: List[str],
    port: int = 9222,
    wait_sec: int = 30,
    drag_x: int = 160,
    drag_y: int = 648,
    drag_dx: int = 410,
    post_drag_wait: int = 10,
    force: bool = False,
    auto_launch_chrome: bool = False,
    ask_confirm: bool = True,
    rebuild_pdfs: bool = False,
) -> List[str]:
    if not dates:
        print("No dates to capture.")
        sync_missing_futures_tracker()
        return []

    pending = [d for d in sorted(dates) if force or not has_valid_futures_png(d)]
    skipped = len(dates) - len(pending)
    print(f"Total dates: {len(dates)} | Already captured (skipped): {skipped} | To capture: {len(pending)}", flush=True)
    if not pending:
        print("All requested dates are already captured!")
        sync_missing_futures_tracker()
        return []

    launched_by_us = ensure_chrome_running(port=port, auto_launch=auto_launch_chrome)

    if ask_confirm:
        print("\n" + "=" * 68, flush=True)
        print(f"READY TO CAPTURE {len(pending)} FUTURES CHART(S):", flush=True)
        preview = ", ".join(pending[:10]) + (f" ... (+{len(pending)-10} more)" if len(pending) > 10 else "")
        print(f"  Dates: {preview}", flush=True)
        print("-" * 68, flush=True)
        print("  1. Switch to Chrome & confirm GoCharting Pro is logged in (Invert Scale OFF).", flush=True)
        print("  2. Click the right-side panel button so 'Expired Contracts' icon is visible.", flush=True)
        print("  3. Come back here and type 'y' to start capturing automatically!", flush=True)
        print("=" * 68, flush=True)
        # Play a short pleasant chime so you hear when it's waiting for [y/n]
        try:
            import winsound
            winsound.Beep(880, 180)
            winsound.Beep(1175, 220)
        except Exception:
            print("\a", end="", flush=True)
        while True:
            ans = input("Ready to start? [y/n]: ").strip().lower()
            if ans in ("y", "yes"):
                break
            if ans in ("n", "no"):
                print("Cancelled by user.")
                if launched_by_us:
                    try:
                        drv, _ = attach_to_chrome(port=port)
                        graceful_close_chrome(drv)
                    except Exception:
                        pass
                return []
            print("Please enter 'y' or 'n'.")

    driver, wait = attach_to_chrome(port=port)
    succeeded_dates = []
    failed = []
    t0 = time.time()

    try:
        open_expired_contracts_panel(driver, wait)
        select_nifty_spot_in_expired_panel(driver, wait)
        available_expiries = switch_to_futures_and_list_expiries(driver, wait)
        latest_expired = available_expiries[0] if available_expiries else None

        last_loaded_key = None

        for idx, d_str in enumerate(pending, 1):
            out_png = get_output_path(d_str)
            print(f"\n[{idx}/{len(pending)}] Capturing {d_str} -> {out_png.name}", flush=True)

            ok = False
            for attempt in (1, 2):
                try:
                    close_go_to_date_modal_if_open(driver)
                    best_exp = pick_best_futures_expiry(d_str, available_expiries)

                    if best_exp is not None:
                        contract_key = f"EXP:{best_exp}"
                        if contract_key != last_loaded_key:
                            sel_els = driver.find_elements(By.XPATH, XPATHS["expiry_select"])
                            if not sel_els or not sel_els[0].is_displayed():
                                open_expired_contracts_panel(driver, wait)
                                select_nifty_spot_in_expired_panel(driver, wait)
                                available_expiries = switch_to_futures_and_list_expiries(driver, wait)
                            load_expired_futures_contract(driver, wait, best_exp)
                            last_loaded_key = contract_key
                    else:
                        live_ticker = compute_active_futures_ticker(d_str, latest_expired)
                        contract_key = f"LIVE:{live_ticker}"
                        if contract_key != last_loaded_key:
                            load_active_futures_contract(driver, live_ticker)
                            last_loaded_key = contract_key

                    collapse_expired_panel_if_open(driver)
                    go_to_exact_date(driver, wait, d_str, hour12="09", minute="20", am_pm="am", wait_sec=wait_sec)

                    if drag_dx != 0:
                        print(f"  [Drag] ({drag_x}, {drag_y}) -> ({drag_x + drag_dx}, {drag_y}) [dx={drag_dx:+d}px], waiting {post_drag_wait}s...", flush=True)
                        drag_chart_horizontal(driver, start_x=drag_x, start_y=drag_y, dx=drag_dx)
                        time.sleep(post_drag_wait)

                    driver.save_screenshot(str(out_png))
                    kb = out_png.stat().st_size / 1024
                    print(f"  [Saved] {out_png.name} ({kb:.1f} KB)", flush=True)
                    ok = True
                    succeeded_dates.append(d_str)
                    break
                except Exception as e:
                    print(f"  [WARN] Attempt {attempt} failed for {d_str}: {e}", flush=True)
                    last_loaded_key = None
                    time.sleep(2.0)

            if not ok:
                failed.append(d_str)
    finally:
        if launched_by_us:
            graceful_close_chrome(driver)

    elapsed = (time.time() - t0) / 60.0
    print("\n" + "=" * 65, flush=True)
    print(f"DONE in {elapsed:.1f} min | Succeeded: {len(succeeded_dates)}/{len(pending)} | Failed: {len(failed)}", flush=True)
    if failed:
        print("Failed dates:", ", ".join(failed), flush=True)
    print(f"Saved folder: {FUT_OUT_DIR}", flush=True)
    print("=" * 65, flush=True)

    sync_missing_futures_tracker()

    if rebuild_pdfs and succeeded_dates:
        rebuild_pdfs_for_dates(succeeded_dates, push_github=True)

    return succeeded_dates


def main():
    parser = argparse.ArgumentParser(description="Capture 1-Min Nifty Futures charts from GoCharting Pro via Chrome CDP.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--regime",
        choices=list(REGIME_FOLDERS.keys()) + ["missing"],
        help="Regime to capture (missing, trend, reversals, sideways, mixed, all).",
    )
    group.add_argument("--date", help="Single date to capture (YYYY-MM-DD).")
    group.add_argument("--list-missing", action="store_true", help="List all PDF dates missing a Futures chart and exit.")
    parser.add_argument("--port", type=int, default=9222, help="Chrome remote debugging port (default: 9222).")
    parser.add_argument("--wait", type=int, default=30, help="Seconds to wait after Apply before drag (default: 30).")
    parser.add_argument("--drag-x", type=int, default=160, help="Horizontal drag start X pixel (default: 160).")
    parser.add_argument("--drag-y", type=int, default=648, help="Horizontal drag start Y pixel (default: 648).")
    parser.add_argument("--drag-dx", type=int, default=410, help="Horizontal drag delta X pixels, 0 to disable (default: +410).")
    parser.add_argument("--post-drag-wait", type=int, default=10, help="Seconds to wait after drag before screenshot (default: 10).")
    parser.add_argument("--force", action="store_true", help="Re-capture even if PNG already exists.")
    parser.add_argument("--auto-launch-chrome", action="store_true", help="Launch Chrome cleanly if port 9222 is not open, and close cleanly via CDP when done.")
    parser.add_argument("--no-confirm", action="store_true", help="Skip the interactive [y/n] prompt before starting.")
    parser.add_argument("--rebuild-pdfs", action="store_true", help="Automatically rebuild 7-page PDFs for newly captured dates and push to GitHub.")
    args = parser.parse_args()

    if args.list_missing:
        missing = sync_missing_futures_tracker()
        print("=" * 65)
        print(f"PDF DATES MISSING FUTURES CHART: {len(missing)}")
        if missing:
            for d in missing:
                print(f"  - {d}")
        else:
            print("  All PDFs currently have a 1-min Nifty Futures chart!")
        print(f"Tracker file: {MISSING_FUT_JSON}")
        print("=" * 65)
        return

    dates = [args.date] if args.date else collect_dates_for_regime(args.regime)
    capture_dates(
        dates,
        port=args.port,
        wait_sec=args.wait,
        drag_x=args.drag_x,
        drag_y=args.drag_y,
        drag_dx=args.drag_dx,
        post_drag_wait=args.post_drag_wait,
        force=args.force,
        auto_launch_chrome=args.auto_launch_chrome,
        ask_confirm=not args.no_confirm,
        rebuild_pdfs=args.rebuild_pdfs,
    )


if __name__ == "__main__":
    main()
