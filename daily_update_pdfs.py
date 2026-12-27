"""
Daily Incremental 7-Page PDF Updater (Zero-RAM-Leak)
----------------------------------------------------
Run after market close (e.g. >= 15:55 IST) via `run_daily_pdf_update.bat` or Windows Task Scheduler.

What it does automatically every day:
1. Syncs Zerodha 1-Minute Nifty 50 OHLC (`nifty_50_1min.csv`) with any newly completed trading days.
2. Classifies all valid trading days since 2025-08-29 using your exact `day_regime_analysis` rules.
3. Skips all already-generated PDFs (zero wasted time).
4. Renders ONLY:
   - Brand-new trading days (assigned the next chronological number in their regime folder)
   - Any previously-latest trading day that just received a "Next Working Day" so its 3-Day Top Context
     Chart (`Yesterday -> Current Day -> Next Working Day`) is automatically completed!
5. Updates `reports_pdf/regime_classification_index.csv` and logs to `logs/daily_pdf_update.log`.
"""

import os
import sys
import gc
import time
import socket
import logging
import subprocess
from datetime import datetime, timedelta
import pandas as pd

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ZERODHA_DIR = r"C:\Users\rupa\Desktop\Algo python\1\11\Zerodha"
ZERODHA_CSV_PATH = os.path.join(ZERODHA_DIR, "nifty_50_1min.csv")
OUTPUT_ROOT = os.path.join(BASE_DIR, "reports_pdf")
INDEX_CSV_PATH = os.path.join(OUTPUT_ROOT, "regime_classification_index.csv")
LOG_DIR = os.path.join(BASE_DIR, "logs")
os.makedirs(LOG_DIR, exist_ok=True)
os.makedirs(OUTPUT_ROOT, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    handlers=[
        logging.FileHandler(os.path.join(LOG_DIR, "daily_pdf_update.log"), encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger("daily_pdf_updater")

from batch_pdf_generator import build_all_tasks, render_single_day_pdf_task
from gocharting_fut_capture import sync_missing_futures_tracker
from git_sync import sync_pending_to_github

CHROME_EXE = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
CHROME_PROFILE_DIR = os.path.join(BASE_DIR, ".chrome_gocharting_profile")
CHROME_DEBUG_PORT = 9222


def _is_port_open(host: str, port: int, timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def ensure_futures_screenshots(target_dates: list, port: int = CHROME_DEBUG_PORT) -> None:
    """
    Automatically captures missing 1-min Nifty Futures screenshots from GoCharting Pro
    for any dates in `target_dates` that do not yet have a valid PNG in `fut_charts/`.
    Auto-launches Chrome (port 9222, saved profile) if not already open, and closes it
    cleanly afterward ONLY if this script launched it.
    """
    missing = [
        d for d in sorted(set(target_dates))
        if not (get_fut_png_path(d).exists() and get_fut_png_path(d).stat().st_size > 20_000)
    ]
    if not missing:
        logger.info("[Futures Capture] All target dates already have Futures PNGs in fut_charts/.")
        return

    logger.info(f"[Futures Capture] {len(missing)} date(s) missing Futures PNG: {', '.join(missing)}")

    launched_proc = None
    try:
        if not _is_port_open("127.0.0.1", port):
            if not os.path.isfile(CHROME_EXE):
                logger.error(f"[Futures Capture] Chrome not found at {CHROME_EXE}; skipping auto-capture.")
                return
            logger.info(f"[Futures Capture] Launching Chrome (port {port}) with saved GoCharting Pro profile...")
            launched_proc = subprocess.Popen(
                [
                    CHROME_EXE,
                    f"--remote-debugging-port={port}",
                    f"--user-data-dir={CHROME_PROFILE_DIR}",
                    "--start-maximized",
                    "https://gocharting.com/terminal?ticker=NSE:NIFTY",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            # Wait up to 25s for Chrome remote debugging port to become ready
            port_ready = False
            for _ in range(25):
                if _is_port_open("127.0.0.1", port):
                    port_ready = True
                    break
                time.sleep(1.0)
            if not port_ready:
                logger.error(f"[Futures Capture] Chrome port {port} did not open in time; skipping.")
                return
            logger.info("[Futures Capture] Chrome port ready — waiting 12s for GoCharting Pro to finish loading...")
            time.sleep(12.0)
        else:
            logger.info(f"[Futures Capture] Reusing already-open Chrome window on port {port}.")

        capture_dates(
            missing,
            port=port,
            wait_sec=30,
            drag_x=160,
            drag_y=648,
            drag_dx=410,
            post_drag_wait=10,
            force=False,
        )
    except Exception as e:
        logger.error(f"[Futures Capture] Auto-capture failed (PDF will still be generated): {e}")
    finally:
        if launched_proc is not None:
            try:
                logger.info("[Futures Capture] Closing auto-launched Chrome window...")
                launched_proc.terminate()
                launched_proc.wait(timeout=8)
            except Exception:
                try:
                    launched_proc.kill()
                except Exception:
                    pass


def sync_zerodha_1min_csv() -> bool:
    """Fetches missing 1-minute Nifty 50 candles from Zerodha up to today and updates nifty_50_1min.csv."""
    try:
        if ZERODHA_DIR not in sys.path:
            sys.path.insert(0, ZERODHA_DIR)

        if os.path.isfile(ZERODHA_CSV_PATH):
            df_old = pd.read_csv(ZERODHA_CSV_PATH)
            df_old["date"] = pd.to_datetime(df_old["date"])
            last_dt = df_old["date"].max()
            last_date_str = last_dt.strftime("%Y-%m-%d")
        else:
            df_old = pd.DataFrame()
            last_dt = datetime(2025, 8, 25, 9, 0, 0)
            last_date_str = "2025-08-25"

        today_dt = datetime.now()
        today_str = today_dt.strftime("%Y-%m-%d")

        # If CSV already has today's close (>= 15:25), skip Zerodha login
        if last_date_str >= today_str and last_dt.hour >= 15 and last_dt.minute >= 25:
            logger.info(f"[Zerodha Sync] nifty_50_1min.csv is already up to date ({last_dt}). Skipping download.")
            return True

        from_dt = (last_dt.to_pydatetime().replace(tzinfo=None) - timedelta(days=2)).replace(hour=9, minute=0, second=0)
        to_dt = today_dt.replace(hour=16, minute=0, second=0)

        logger.info(f"[Zerodha Sync] Fetching NIFTY 50 1-min candles from {from_dt.strftime('%Y-%m-%d')} to {to_dt.strftime('%Y-%m-%d')}...")
        from zerodha_login import kite_login
        from historical_data import get_historical_data

        kite = kite_login()
        df_new = get_historical_data(
            kite=kite,
            symbol_or_token="NIFTY 50",
            from_date=from_dt,
            to_date=to_dt,
            interval="minute",
            exchange="NSE",
        )

        if df_new is not None and not df_new.empty:
            df_new["date"] = pd.to_datetime(df_new["date"])
            if not df_old.empty:
                df_all = pd.concat([df_old, df_new], ignore_index=True)
            else:
                df_all = df_new
            df_all = df_all.drop_duplicates(subset=["date"]).sort_values("date").reset_index(drop=True)
            df_all.to_csv(ZERODHA_CSV_PATH, index=False)
            logger.info(f"[Zerodha Sync] Updated nifty_50_1min.csv | Total rows: {len(df_all)} | Latest: {df_all['date'].iloc[-1]}")
            del df_all, df_new
        else:
            logger.info("[Zerodha Sync] No new candles returned by Zerodha.")

        del df_old
        gc.collect()
        return True

    except Exception as e:
        logger.error(f"[Zerodha Sync] Failed (continuing with existing local CSV): {e}")
        return False


def run_daily_incremental_update(start_date: str = "2025-08-29"):
    t0 = time.time()
    logger.info("=" * 70)
    logger.info("STARTING DAILY INCREMENTAL 7-PAGE PDF UPDATE")
    logger.info("=" * 70)

    # 1. Sync Zerodha 1-minute candles
    sync_zerodha_1min_csv()

    # 2. Load previous index (if exists) to know which dates previously lacked a `next_date`
    prev_next_date_map = {}
    if os.path.isfile(INDEX_CSV_PATH):
        try:
            prev_idx_df = pd.read_csv(INDEX_CSV_PATH)
            for _, row in prev_idx_df.iterrows():
                d_val = str(row["target_date"])
                nd_val = row.get("next_date")
                prev_next_date_map[d_val] = None if pd.isna(nd_val) or str(nd_val).strip() == "" else str(nd_val)
        except Exception as e:
            logger.warning(f"Could not read previous index CSV: {e}")

    # 3. Build complete chronological task list
    tasks, summary_df = build_all_tasks(start_date=start_date)

    # 4. Identify which PDFs need to be generated or refreshed
    to_render = []
    for t in tasks:
        d = t["target_date"]
        pdf_path = t["pdf_path"]
        cur_next = t["next_date"]

        if not os.path.isfile(pdf_path):
            to_render.append(("NEW", t))
        else:
            # Check if this date previously had next_date=None and now has a next_date!
            prev_next = prev_next_date_map.get(d, "__UNKNOWN__")
            if prev_next is None and cur_next is not None:
                to_render.append(("REFRESH_NEXT_DAY", t))

    if not to_render:
        logger.info(f"All {len(tasks)} trading days are already up to date! Nothing new to generate.")
        summary_df.to_csv(INDEX_CSV_PATH, index=False)
        # Still flush any pending git uploads from an earlier offline run
        sync_res = sync_pending_to_github(new_files=[], push_remote=True)
        logger.info(f"[GitHub Sync] {sync_res.get('message')} (synced: {sync_res.get('synced_count')}, queued: {sync_res.get('queued_count')})")
        return

    logger.info(f"Found {len(to_render)} PDF(s) to generate/refresh out of {len(tasks)} total days:")
    for reason, t in to_render:
        logger.info(f"  -> [{reason}] {t['target_date']} | {t['folder_rel']}/{t['pdf_filename']} (Prev: {t['prev_date']} | Next: {t['next_date']})")

    # 4b. Unattended daily run: do NOT open Chrome/GoCharting automatically.
    # Instead, generate the 7-page PDF cleanly (with Page 2 placeholder if Futures PNG is missing)
    # and record missing Futures dates in missing_futures_dates.json for manual-assist batch capture.

    ok_count = 0
    fail_list = []
    updated_files = []

    # Render sequentially (typically 1-4 PDFs per day -> fast & ultra-low RAM)
    for reason, t in to_render:
        t_start = time.time()
        ok, d_str, info = render_single_day_pdf_task(t)
        el = time.time() - t_start
        if ok:
            ok_count += 1
            updated_files.append(t["pdf_path"])
            logger.info(f"  [OK] ({reason}) {d_str} -> {t['folder_rel']}/{t['pdf_filename']} ({el:.1f}s)")
        else:
            fail_list.append((d_str, info))
            logger.error(f"  [FAILED] {d_str}: {info}")

    # 5. Save updated master classification index & missing Futures tracker
    summary_df.to_csv(INDEX_CSV_PATH, index=False)
    updated_files.append(INDEX_CSV_PATH)
    missing_fut = sync_missing_futures_tracker()
    if missing_fut:
        logger.info(
            f"[Futures Tracker] {len(missing_fut)} PDF(s) awaiting Futures chart: {', '.join(missing_fut[:10])}"
            + (f" (+{len(missing_fut) - 10} more)" if len(missing_fut) > 10 else "")
        )
        logger.info("  -> Run `nifty_control_center.bat` Option [2] when at your system to capture & embed them!")

    # 6. Auto-commit & push newly generated/refreshed PDFs to GitHub
    dates_str = ", ".join(t["target_date"] for _, t in to_render[:5])
    if len(to_render) > 5:
        dates_str += f" (+{len(to_render) - 5} more)"
    commit_msg = f"Daily PDF update: {dates_str} ({ok_count} PDFs)"
    sync_res = sync_pending_to_github(new_files=updated_files, commit_message=commit_msg, push_remote=True)
    logger.info(f"[GitHub Sync] {sync_res.get('message')} (synced: {sync_res.get('synced_count')}, queued: {sync_res.get('queued_count')})")

    total_el = time.time() - t0
    logger.info("-" * 70)
    logger.info(f"DAILY UPDATE COMPLETE: {ok_count}/{len(to_render)} PDFs updated in {total_el:.1f}s | Total archive: {len(tasks)} PDFs")
    if fail_list:
        logger.error(f"Failures: {fail_list}")


if __name__ == "__main__":
    run_daily_incremental_update(start_date="2025-08-29")
