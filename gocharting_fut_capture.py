"""
GoCharting Pro — Automated 1-Minute Nifty Futures Chart Capturer (Selenium CDP)
===============================================================================
Attaches to an already-open Chrome window launched via `open_chrome_gocharting.bat`
(port 9222, logged into GoCharting Pro with your default 1-min template).

Saves reusable, chronologically named screenshots into:
    fut_charts/YYYY-MM-DD_NIFTY_FUT_1m.png

Usage examples:
    python gocharting_fut_capture.py --regime trend
    python gocharting_fut_capture.py --regime reversals
    python gocharting_fut_capture.py --regime sideways
    python gocharting_fut_capture.py --regime mixed
    python gocharting_fut_capture.py --regime all
    python gocharting_fut_capture.py --date 2026-12-11
    python gocharting_fut_capture.py --regime trend --force
"""

import argparse
import re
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
    "right_rail_expand_svg": '//*[local-name()="g" and @transform="translate(0.5, 0.5)" and ./*[local-name()="path" and @d="M6 10.5 l-2 4 2 4"]]',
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


def collect_dates_for_regime(regime: str) -> List[str]:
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


def get_output_path(date_str: str) -> Path:
    return FUT_OUT_DIR / f"{date_str}_NIFTY_FUT_1m.png"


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
    close_go_to_date_modal_if_open(driver)
    exp_tabs = driver.find_elements(By.XPATH, XPATHS["expired_fno_tab"])
    if not exp_tabs or not exp_tabs[0].is_displayed():
        # First try clicking the collapsed right-edge side-panel toggle handle (<g><rect 10x29><path M6 10.5...>)
        handles = driver.find_elements(By.XPATH, XPATHS["right_rail_expand_svg"])
        if handles:
            try:
                ActionChains(driver).move_to_element(handles[0]).click().perform()
                print("[UI] Clicked right-side panel expand handle.", flush=True)
            except Exception:
                driver.execute_script(
                    """
                    const g = arguments[0];
                    const target = g.closest('button, div, svg') || g;
                    target.dispatchEvent(new MouseEvent('click', {bubbles: true, cancelable: true}));
                    """,
                    handles[0],
                )
                print("[UI] Clicked right-side panel expand handle (JS fallback).", flush=True)
            time.sleep(1.0)

        # Secondary fallback if expired_fno_tab is still hidden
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
    """
    Computes the live active monthly NIFTY Futures ticker (e.g. NIFTY26DECFUT)
    when target_date is newer than the latest expired Futures contract.
    """
    dt = datetime.strptime(target_date, "%Y-%m-%d")
    year = dt.year
    month = dt.month
    # If target_date is in the same month as latest_expired (meaning that month's contract
    # already expired earlier in the month, e.g. 2026-11-27 after 2026-11-23 expiry),
    # then the active front-month contract is NEXT month (e.g. DEC 2026)!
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
    """Smoothly left-click-and-drags horizontally on the chart canvas from (start_x, start_y) by dx."""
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
    wait_sec: int = 15,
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


def capture_dates(
    dates: List[str],
    port: int = 9222,
    wait_sec: int = 15,
    drag_x: int = 160,
    drag_y: int = 648,
    drag_dx: int = 410,
    post_drag_wait: int = 5,
    force: bool = False,
):
    if not dates:
        print("No dates to capture.")
        return

    pending = [
        d for d in sorted(dates)
        if force or not (get_output_path(d).exists() and get_output_path(d).stat().st_size > 20_000)
    ]
    skipped = len(dates) - len(pending)
    print(f"Total dates: {len(dates)} | Already captured (skipped): {skipped} | To capture: {len(pending)}", flush=True)
    if not pending:
        print("All requested dates are already captured!")
        return

    driver, wait = attach_to_chrome(port=port)

    # Fetch available expired Futures expiries once up front
    open_expired_contracts_panel(driver, wait)
    select_nifty_spot_in_expired_panel(driver, wait)
    available_expiries = switch_to_futures_and_list_expiries(driver, wait)
    latest_expired = available_expiries[0] if available_expiries else None

    last_loaded_key = None
    succeeded = 0
    failed = []
    t0 = time.time()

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
                succeeded += 1
                break
            except Exception as e:
                print(f"  [WARN] Attempt {attempt} failed for {d_str}: {e}", flush=True)
                last_loaded_key = None  # Force clean reload on retry
                time.sleep(2.0)

        if not ok:
            failed.append(d_str)

    elapsed = (time.time() - t0) / 60.0
    print("\n" + "=" * 65, flush=True)
    print(f"DONE in {elapsed:.1f} min | Succeeded: {succeeded}/{len(pending)} | Failed: {len(failed)}", flush=True)
    if failed:
        print("Failed dates:", ", ".join(failed), flush=True)
    print(f"Saved folder: {FUT_OUT_DIR}", flush=True)
    print("=" * 65, flush=True)


def main():
    parser = argparse.ArgumentParser(description="Capture 1-Min Nifty Futures charts from GoCharting Pro via Chrome CDP.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--regime",
        choices=list(REGIME_FOLDERS.keys()),
        help="Which regime folder(s) to capture (e.g., trend, reversals, sideways, mixed, all).",
    )
    group.add_argument("--date", help="Single date to capture (YYYY-MM-DD).")
    parser.add_argument("--port", type=int, default=9222, help="Chrome remote debugging port (default: 9222).")
    parser.add_argument("--wait", type=int, default=15, help="Seconds to wait after clicking Apply before drag (default: 15).")
    parser.add_argument("--drag-x", type=int, default=160, help="Horizontal drag start X pixel (default: 160).")
    parser.add_argument("--drag-y", type=int, default=648, help="Horizontal drag start Y pixel (default: 648).")
    parser.add_argument("--drag-dx", type=int, default=410, help="Horizontal drag delta X pixels, 0 to disable (default: +410).")
    parser.add_argument("--post-drag-wait", type=int, default=5, help="Seconds to wait after drag before screenshot (default: 5).")
    parser.add_argument("--force", action="store_true", help="Re-capture even if PNG already exists.")
    args = parser.parse_args()

    if args.date:
        dates = [args.date]
    else:
        dates = collect_dates_for_regime(args.regime)

    capture_dates(
        dates,
        port=args.port,
        wait_sec=args.wait,
        drag_x=args.drag_x,
        drag_y=args.drag_y,
        drag_dx=args.drag_dx,
        post_drag_wait=args.post_drag_wait,
        force=args.force,
    )


if __name__ == "__main__":
    main()
