"""
Nifty Weightage Stock OI Viewer - FastAPI Server (Port 8091)

Combines Call OI (CE) and Put OI (PE) of top Nifty 50 heavyweight stocks weighted by their
Nifty 50 index weightage so you can view Combined Stock CE vs PE alongside your Nifty Index Viewer.
"""

import os
import logging
import signal
import threading
import time
from datetime import datetime
from typing import Optional
from fastapi import FastAPI, Query
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse, FileResponse
from fastapi.concurrency import run_in_threadpool
import uvicorn

from data_layer import (
    get_weightage_metadata,
    get_available_dates,
    get_available_expiries,
    compute_weighted_stock_oi,
    is_market_live_period,
    NIFTY_WEIGHTAGES,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
LOG_DIR = os.path.join(BASE_DIR, "logs")
os.makedirs(STATIC_DIR, exist_ok=True)
os.makedirs(LOG_DIR, exist_ok=True)

log_filename = datetime.now().strftime("%d-%m-%Y") + ".log"
logger = logging.getLogger("stock_oi_viewer")
logger.setLevel(logging.ERROR)
handler = logging.FileHandler(os.path.join(LOG_DIR, log_filename))
handler.setFormatter(logging.Formatter("%(asctime)s - %(levelname)s - %(message)s"))
logger.addHandler(handler)

app = FastAPI(title="Nifty Weightage Stock OI Viewer")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
async def index():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


@app.get("/api/meta")
async def api_meta():
    """
    Returns Nifty 50 heavyweight stocks, weightages, basket presets, and available dates.
    During live market hours (< 15:50), ensures today's date is at the top of the list and selected by default
    so the viewer opens directly in Live SQLite mode.
    """
    meta = get_weightage_metadata()
    dates = await run_in_threadpool(get_available_dates)
    now = datetime.now()
    today_str = now.strftime("%Y-%m-%d")
    if is_market_live_period(today_str) and today_str not in dates:
        dates = [today_str] + dates
    meta["dates"] = dates
    meta["today"] = today_str
    meta["is_live_hours"] = is_market_live_period(today_str)
    meta["default_date"] = today_str if (today_str in dates and is_market_live_period(today_str)) else (dates[0] if dates else today_str)
    return JSONResponse(content=meta)


@app.get("/api/expiries")
async def api_expiries(date_str: str):
    """Returns available stock option expiries for the selected date."""
    res = await run_in_threadpool(get_available_expiries, date_str)
    return JSONResponse(content=res)


@app.get("/api/combined_oi")
async def api_combined_oi(
    date_str: str,
    basket: str = "TOP10",
    custom_symbols: Optional[str] = None,
    expiry: Optional[str] = None,
    strike_window: int = Query(5, ge=0, le=50),
    after: Optional[str] = None,
):
    """
    Computes and returns the unified 1-minute Combined CE vs Combined PE OI lines
    and per-stock heavyweight breakdown for the selected basket and strike window.
    Supports `after` parameter for live polling optimization (matching CE_PE_strike_Viewer).
    """
    try:
        basket_upper = basket.upper()
        if basket_upper == "TOP5":
            symbols = [x["symbol"] for x in NIFTY_WEIGHTAGES[:5]]
        elif basket_upper == "TOP10":
            symbols = [x["symbol"] for x in NIFTY_WEIGHTAGES[:10]]
        elif basket_upper == "TOP15":
            symbols = [x["symbol"] for x in NIFTY_WEIGHTAGES[:15]]
        elif basket_upper == "TOP20":
            symbols = [x["symbol"] for x in NIFTY_WEIGHTAGES[:20]]
        elif custom_symbols:
            symbols = [s.strip().upper() for s in custom_symbols.split(",") if s.strip()]
        else:
            symbols = [x["symbol"] for x in NIFTY_WEIGHTAGES[:10]]

        if not expiry:
            exp_info = await run_in_threadpool(get_available_expiries, date_str)
            expiry = exp_info.get("default_expiry")

        data = await run_in_threadpool(
            compute_weighted_stock_oi,
            date_str=date_str,
            symbols=symbols,
            expiry=expiry if expiry else None,
            strike_window=strike_window,
            after=after,
        )
        if "error" in data:
            return JSONResponse(status_code=404, content=data)
        return JSONResponse(content=data)
    except Exception as e:
        logger.error(f"Error in /api/combined_oi: {e}", exc_info=True)
        return JSONResponse(status_code=500, content={"error": str(e)})


def market_closer():
    """
    Background daemon thread that monitors trading hours and auto-terminates
    the process at 15:50:00 if started during live market hours (< 15:50),
    matching CE_PE_strike_Viewer so active DB connections close cleanly.
    """
    start_now = datetime.now()
    started_during_live = (start_now.hour < 15) or (start_now.hour == 15 and start_now.minute < 50)
    if not started_during_live:
        return
    while True:
        now = datetime.now()
        if now.hour == 15 and now.minute >= 50:
            logger.error("System Auto-Termination: Time crossed 15:50:00")
            os.kill(os.getpid(), signal.SIGTERM)
        time.sleep(30)


@app.on_event("startup")
async def startup_event():
    monitor_thread = threading.Thread(target=market_closer, daemon=True)
    monitor_thread.start()


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8091, ws="none")
