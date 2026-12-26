"""
Batch Multi-Regime 7-Page PDF Generator (Zero-RAM-Leak Architecture)
Start Date: 2025-08-29 -> Latest Available Date

Regime Classification Engine (exact rules from day_regime_analysis):
  1. Trend_Days/Bullish           : Range >= 160 pts, Body/Range >= 62%, Adverse Wick <= 25%, Max Pullback <= 42% (Low early -> High late)
  2. Trend_Days/Bearish           : Range >= 160 pts, Body/Range >= 62%, Adverse Wick <= 25%, Max Pullback <= 42% (High early -> Low late)
  3. Reversals/Bullish_to_Bearish : Range >= 150 pts, Leg1 Up >= 75 pts, Leg2 Down >= 110 pts (>= 70% retrace), Close retains >= 55%
  4. Reversals/Bearish_to_Bullish : Range >= 150 pts, Leg1 Down >= 75 pts, Leg2 Up >= 110 pts (>= 70% retrace), Close retains >= 55%
  5. Sideways_Days                : Tight (Range <= 165, Body <= 45%) OR Choppy (Range <= 260, Body <= 28%, PathEff <= 12%, MidCrosses >= 4)
  6. Moderate_Mixed_Days          : Remaining moderate/mixed sessions (so 100% of dates are preserved cleanly)

7-Page Backtesting PDF Layout:
  - PAGE 1 (Charts 1 & 2):
      1. 3-Day 1-Minute Nifty 50 Context (Yesterday -> Current Day -> Next Working Day)
      2. Current Day 1-Minute Nifty 50 Candlesticks + 45 EMA (Green) + 105 EMA (Red) + Prev Close
  - PAGE 2 (Full-Page Futures Chart):
      Nifty Futures 1-Minute OrderFlow, VWAP, EMA & Volume Chart (from GoCharting Pro capture)
  - PAGE 3 (Charts 3 & 4):
      3. Nifty Index — CE Change in OI (Top 6 Session Strikes in Lots) + Spot overlay
      4. Nifty Index — PE Change in OI (Top 6 Session Strikes in Lots) + Spot overlay (shared strike colors)
  - PAGE 4 (Full-Page Dynamic ATM IV Chart — Trimmed 09:15 to 15:00 IST):
      NIFTY Dynamic ATM Implied Volatility Trends (Combined IV, Call IV, Put IV + Spot overlay)
      using intelligent weekly expiry switching (Day 1-3 Current Week, Day 4+ Next Week)
  - PAGE 5 (Charts 5 & 6):
      5. Nifty Index — ATM Basket OI (Fixed 09:15 ATM ± 3 Strikes = 7 Strikes: CE, PE, Combined CE+PE, Spot)
      6. Top 10 Nifty Heavyweight Stocks (56.1% Wt, Near-ATM ±5 Strikes) — Combined Weighted CE vs PE + Spot
  - PAGE 6 (Stocks #1 to #6 Side-by-Side: 1 2 / 3 4 / 5 6):
      HDFCBANK, ICICIBANK, RELIANCE, INFY, BHARTIARTL, LT
  - PAGE 7 (Stocks #7 to #10 Side-by-Side: 7 8 / 9 10 + Session & Breadth Summary):
      ITC, TCS, SBIN, AXISBANK
"""

import os
import sys
import gc
import time
import shutil
import sqlite3
import multiprocessing as mp
import numpy as np
import pandas as pd
import duckdb
from PIL import Image as PILImage
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.gridspec as gridspec
import matplotlib.ticker as ticker
from matplotlib.collections import LineCollection, PolyCollection
from matplotlib.backends.backend_pdf import PdfPages

CE_PE_GEN_DIR = r"C:\Users\rupa\Desktop\Algo python\1\11\Oi_Viewer\CE_PE_change_in_oi_gen"
IV_CHARTS_DIR = r"C:\Users\rupa\Desktop\Algo python\1\11\IV_charts"
if CE_PE_GEN_DIR not in sys.path:
    sys.path.insert(0, CE_PE_GEN_DIR)

from db_engine import get_top_session_strikes_pivoted
from chart_plotter import build_strike_color_map, format_oi
from data_layer import compute_weighted_stock_oi, get_available_dates, NIFTY_WEIGHTAGES

# Load IV_charts' expiry_calculator in isolation so its `config` import does not
# collide with CE_PE_change_in_oi_gen's `config.py`.
import importlib.util as _ilu
_prev_cfg = sys.modules.get("config")
_iv_cfg_spec = _ilu.spec_from_file_location("config", os.path.join(IV_CHARTS_DIR, "config.py"))
_iv_cfg_mod = _ilu.module_from_spec(_iv_cfg_spec)
sys.modules["config"] = _iv_cfg_mod
_iv_cfg_spec.loader.exec_module(_iv_cfg_mod)
if IV_CHARTS_DIR not in sys.path:
    sys.path.append(IV_CHARTS_DIR)
from expiry_calculator import resolve_target_expiry_for_iv
if _prev_cfg is not None:
    sys.modules["config"] = _prev_cfg
else:
    sys.modules.pop("config", None)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ZERODHA_CSV_PATH = r"C:\Users\rupa\Desktop\Algo python\1\11\Zerodha\nifty_50_1min.csv"
INDEX_DB_DIR = r"D:\manoj\Trading\Gamma Blast\nifty_BN_sensex_db"
INDEX_SQLITE_DIR = r"D:\manoj\Trading\Gamma Blast\nifty_BN_sensex_sqlite"
FUT_CHARTS_DIR = os.path.join(BASE_DIR, "fut_charts")
OUTPUT_ROOT = os.path.join(BASE_DIR, "reports_pdf")

BG_COLOR = "#070709"
PANEL_BG = "#0e0f14"
GRID_COLOR = "#222430"
TEXT_COLOR = "#f8fafc"
BULL_COLOR = "#22c55e"
BEAR_COLOR = "#ef4444"

_WORKER_OHLC_MAP = None


def build_ohlc_map_from_csv(start_date: str = "2025-08-25") -> dict:
    """Loads Zerodha 1-min CSV once and splits into tiny per-date DataFrames."""
    if not os.path.isfile(ZERODHA_CSV_PATH):
        return {}
    df = pd.read_csv(ZERODHA_CSV_PATH)
    df["dt"] = pd.to_datetime(df["date"])
    df["date_str"] = df["dt"].dt.strftime("%Y-%m-%d")
    df = df[df["date_str"] >= start_date].copy()
    df["time_min"] = df["dt"].dt.strftime("%H:%M")
    df = df[(df["time_min"] >= "09:15") & (df["time_min"] <= "15:30")].sort_values("dt")

    ohlc_map = {}
    for d_str, grp in df.groupby("date_str"):
        if len(grp) >= 50:
            sub = grp.drop_duplicates(subset=["time_min"], keep="last")[["dt", "time_min", "open", "high", "low", "close"]].reset_index(drop=True)
            ohlc_map[d_str] = sub
    del df
    gc.collect()
    return ohlc_map


def classify_day_regime_exact(ohlc_1m_df: pd.DataFrame) -> dict:
    """
    Applies the exact rules from day_regime_analysis (find_trend_days.py, find_reversal_days.py,
    find_sideways_days.py) on 5-minute resampled bars to classify each trading day cleanly.
    """
    g1 = ohlc_1m_df.set_index("dt")
    g = g1.resample("5min", origin="start_day", offset="15min").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna().reset_index()

    o = float(g["open"].iloc[0])
    c = float(g["close"].iloc[-1])
    h = float(g["high"].max())
    l = float(g["low"].min())
    rng = h - l
    if rng <= 0:
        return {"folder_rel": "Sideways_Days", "regime_label": "SIDEWAYS", "subtype": "Flat", "body_pct": 0.0, "max_pb_pct": 0.0, "mid_crosses": 0}

    net = c - o
    body_ratio = abs(net) / rng
    h_idx = int(g["high"].idxmax())
    l_idx = int(g["low"].idxmin())

    # 1. Single-Direction Trend Day Rules (find_trend_days.py)
    is_bull_trend = False
    is_bear_trend = False
    max_pb_pct = 0.0
    if rng >= 160.0 and net > 0 and h_idx > l_idx:
        opening_dip = o - l
        post_low = g.iloc[l_idx:]
        max_pb = float((post_low["high"].cummax() - post_low["low"]).max())
        pb_ratio = max_pb / rng
        max_pb_pct = round(pb_ratio * 100.0, 1)
        if body_ratio >= 0.62 and (opening_dip / rng) <= 0.25 and pb_ratio <= 0.42:
            is_bull_trend = True
    elif rng >= 160.0 and net < 0 and l_idx > h_idx:
        opening_spike = h - o
        post_high = g.iloc[h_idx:]
        max_pb = float((post_high["high"] - post_high["low"].cummin()).max())
        pb_ratio = max_pb / rng
        max_pb_pct = round(pb_ratio * 100.0, 1)
        if body_ratio >= 0.62 and (opening_spike / rng) <= 0.25 and pb_ratio <= 0.42:
            is_bear_trend = True

    # 2. Intraday Reversal Day Rules (find_reversal_days.py)
    up_leg = h - o
    post_h = g.iloc[h_idx:]
    low_after_h = float(post_h["low"].min())
    down_rev_leg = h - low_after_h
    close_drop_from_h = h - c
    is_t2d = (
        rng >= 150.0
        and up_leg >= 75.0
        and down_rev_leg >= 110.0
        and (down_rev_leg / up_leg) >= 0.70
        and (close_drop_from_h / down_rev_leg) >= 0.55
        and h_idx >= 1
    )

    down_leg = o - l
    post_l = g.iloc[l_idx:]
    high_after_l = float(post_l["high"].max())
    up_rev_leg = high_after_l - l
    close_gain_from_l = c - l
    is_d2t = (
        rng >= 150.0
        and down_leg >= 75.0
        and up_rev_leg >= 110.0
        and (up_rev_leg / down_leg) >= 0.70
        and (close_gain_from_l / up_rev_leg) >= 0.55
        and l_idx >= 1
    )

    if is_t2d and is_d2t:
        if close_drop_from_h >= close_gain_from_l:
            is_d2t = False
        else:
            is_t2d = False

    # 3. Sideways Day Rules (find_sideways_days.py)
    tot_travel = float((g["high"] - g["low"]).sum())
    path_eff = abs(net) / tot_travel if tot_travel > 0 else 0.0
    midpoint = (h + l) / 2.0
    above_mid = g["close"] > midpoint
    mid_crosses = int((above_mid != above_mid.shift(1)).sum() - 1)
    is_tight_sw = (rng <= 165.0) and (body_ratio <= 0.45)
    is_chop_sw = (rng <= 260.0) and (body_ratio <= 0.28) and (path_eff <= 0.12) and (mid_crosses >= 4)

    if is_bull_trend:
        sub = "Strong One-Way Bullish" if body_ratio >= 0.75 else "Steady Bullish Trend"
        return {"folder_rel": "Trend_Days/Bullish", "regime_label": "TREND BULLISH", "subtype": sub, "body_pct": round(body_ratio * 100, 1), "max_pb_pct": max_pb_pct, "mid_crosses": mid_crosses}
    if is_bear_trend:
        sub = "Strong One-Way Bearish" if body_ratio >= 0.75 else "Steady Bearish Trend"
        return {"folder_rel": "Trend_Days/Bearish", "regime_label": "TREND BEARISH", "subtype": sub, "body_pct": round(body_ratio * 100, 1), "max_pb_pct": max_pb_pct, "mid_crosses": mid_crosses}
    if is_t2d:
        sub = "Full Bearish Takeover" if c < o else "Deep Pullback Reversal"
        return {"folder_rel": "Reversals/Bullish_to_Bearish", "regime_label": "REVERSAL BULL->BEAR", "subtype": sub, "body_pct": round(body_ratio * 100, 1), "max_pb_pct": max_pb_pct, "mid_crosses": mid_crosses}
    if is_d2t:
        sub = "Full Bullish Takeover" if c > o else "Strong V-Bounce Reversal"
        return {"folder_rel": "Reversals/Bearish_to_Bullish", "regime_label": "REVERSAL BEAR->BULL", "subtype": sub, "body_pct": round(body_ratio * 100, 1), "max_pb_pct": max_pb_pct, "mid_crosses": mid_crosses}
    if is_tight_sw or is_chop_sw:
        sub = "Tight & Choppy" if (is_tight_sw and is_chop_sw) else ("Tight Range" if is_tight_sw else "Choppy Range-Bound")
        return {"folder_rel": "Sideways_Days", "regime_label": "SIDEWAYS", "subtype": sub, "body_pct": round(body_ratio * 100, 1), "max_pb_pct": max_pb_pct, "mid_crosses": mid_crosses}

    sub = "Moderate Bullish Bias" if net > 0 else "Moderate Bearish Bias"
    return {"folder_rel": "Moderate_Mixed_Days", "regime_label": "MODERATE / MIXED", "subtype": sub, "body_pct": round(body_ratio * 100, 1), "max_pb_pct": max_pb_pct, "mid_crosses": mid_crosses}


def draw_candlesticks_fast(ax, ohlc_df: pd.DataFrame, x_positions: np.ndarray, width: float = 0.62):
    """Vectorized candlestick rendering using LineCollection & PolyCollection."""
    if ohlc_df is None or ohlc_df.empty:
        return
    opens = ohlc_df["open"].values
    highs = ohlc_df["high"].values
    lows = ohlc_df["low"].values
    closes = ohlc_df["close"].values

    valid = (~np.isnan(opens)) & (~np.isnan(closes)) & (opens > 0) & (closes > 0)
    if not np.any(valid):
        return

    x_v = x_positions[valid]
    o_v = opens[valid]
    h_v = highs[valid]
    l_v = lows[valid]
    c_v = closes[valid]
    colors = np.where(c_v >= o_v, BULL_COLOR, BEAR_COLOR)

    wick_segments = np.stack([np.column_stack([x_v, l_v]), np.column_stack([x_v, h_v])], axis=1)
    ax.add_collection(LineCollection(wick_segments, colors=colors, linewidths=0.75, zorder=3))

    hw = width / 2.0
    body_lo = np.minimum(o_v, c_v)
    body_hi = np.maximum(o_v, c_v)
    body_hi = np.where((body_hi - body_lo) < 0.8, body_lo + 0.8, body_hi)

    verts = np.zeros((len(x_v), 4, 2), dtype=float)
    verts[:, 0, 0] = x_v - hw; verts[:, 0, 1] = body_lo
    verts[:, 1, 0] = x_v - hw; verts[:, 1, 1] = body_hi
    verts[:, 2, 0] = x_v + hw; verts[:, 2, 1] = body_hi
    verts[:, 3, 0] = x_v + hw; verts[:, 3, 1] = body_lo

    ax.add_collection(PolyCollection(verts, facecolors=colors, edgecolors=colors, linewidths=0.45, zorder=4))
    ax.update_datalim([[float(np.min(x_v)), float(np.min(l_v))], [float(np.max(x_v)), float(np.max(h_v))]])
    ax.autoscale_view()


def style_axis(ax, title_text: str = None, title_color: str = TEXT_COLOR, title_size: float = 11.5):
    ax.set_facecolor(PANEL_BG)
    ax.grid(True, color=GRID_COLOR, linestyle="--", linewidth=0.6, alpha=0.82, zorder=0)
    ax.tick_params(axis="x", colors="#cbd5e1", labelsize=8.5)
    ax.tick_params(axis="y", colors="#cbd5e1", labelsize=9)
    for spine in ax.spines.values():
        spine.set_color("#334155")
        spine.set_linewidth(0.9)
    if title_text:
        ax.set_title(title_text, color=title_color, fontsize=title_size, fontweight="bold", loc="left", pad=7)


def fetch_nifty_index_option_chain_safe(date_str: str) -> tuple:
    """Schema-safe query for NIFTY option_chain from nifty_BN_sensex_db (works with or without timestamp col)."""
    db_path = None
    for ext in (".duckdb", ".db"):
        p = os.path.join(INDEX_DB_DIR, f"{date_str}{ext}")
        if os.path.isfile(p):
            db_path = p
            break
    if not db_path:
        return None, None

    lot_size = 65
    conn = None
    try:
        conn = duckdb.connect(db_path, read_only=True)
        exp_res = conn.execute(
            "SELECT MIN(expiry) FROM option_chain WHERE UPPER(instrument) = 'NIFTY' AND expiry >= ?",
            [date_str]
        ).fetchone()
        near_exp = exp_res[0] if exp_res and exp_res[0] else None
        if not near_exp:
            exp_res = conn.execute("SELECT MIN(expiry) FROM option_chain WHERE UPPER(instrument) = 'NIFTY'").fetchone()
            near_exp = exp_res[0] if exp_res and exp_res[0] else None

        query = """
            SELECT
                CAST(time AS VARCHAR) AS time,
                strike,
                spot_price,
                CE_OI,
                CE_Prev_OI,
                PE_OI,
                PE_Prev_OI
            FROM option_chain
            WHERE UPPER(instrument) = 'NIFTY'
              AND (? IS NULL OR expiry = ?)
            ORDER BY time, strike
        """
        raw_df = conn.execute(query, [near_exp, near_exp]).df()
        conn.close()
        if raw_df.empty:
            return None, near_exp

        raw_df["CE_OI"] = raw_df["CE_OI"].fillna(0)
        raw_df["CE_Prev_OI"] = raw_df["CE_Prev_OI"].fillna(0)
        raw_df["PE_OI"] = raw_df["PE_OI"].fillna(0)
        raw_df["PE_Prev_OI"] = raw_df["PE_Prev_OI"].fillna(0)
        raw_df["CE_chng_oi"] = (raw_df["CE_OI"] - raw_df["CE_Prev_OI"]) // lot_size
        raw_df["PE_chng_oi"] = (raw_df["PE_OI"] - raw_df["PE_Prev_OI"]) // lot_size
        return raw_df, near_exp
    except Exception:
        if conn:
            try:
                conn.close()
            except Exception:
                pass
        return None, None


def _clean_iv_pct(val) -> float:
    """Normalizes IV to percentage and filters invalid/extreme spike ticks (> 100%)."""
    if val is None or pd.isna(val):
        return np.nan
    try:
        v = float(val)
    except (ValueError, TypeError):
        return np.nan
    if np.isnan(v) or v <= 0.0 or v > 500.0:
        return np.nan
    if v < 2.0:
        v *= 100.0
    # Guard against corrupted/expiry-crush IV blowups (> 100%)
    if v > 100.0:
        return np.nan
    return v


def fetch_nifty_atm_iv_for_pdf(target_date: str, end_time: str = "15:00") -> tuple:
    """
    Computes minute-by-minute Dynamic ATM IV for NIFTY strictly trimmed to 09:15..15:00 IST
    using IV_charts' intelligent weekly expiry switcher (Day 1-3 Current Week, Day 4+ Next Week).
    Returns (iv_df, expiry_info) or (None, {}).
    """
    # 1. Discover available expiries from DuckDB (primary) or SQLite WAL (fallback)
    avail_exps = []
    duck_path = None
    for ext in (".duckdb", ".db"):
        p = os.path.join(INDEX_DB_DIR, f"{target_date}{ext}")
        if os.path.isfile(p):
            duck_path = p
            break

    sqlite_path = None
    for ext in (".sqlite", ".db"):
        p = os.path.join(INDEX_SQLITE_DIR, f"{target_date}{ext}")
        if os.path.isfile(p):
            sqlite_path = p
            break

    if duck_path:
        conn = None
        try:
            conn = duckdb.connect(duck_path, read_only=True)
            rows = conn.execute(
                "SELECT DISTINCT expiry FROM option_chain WHERE UPPER(instrument) = 'NIFTY' AND expiry IS NOT NULL AND expiry != '' ORDER BY expiry ASC"
            ).fetchall()
            avail_exps = [str(r[0]).strip() for r in rows if r and r[0]]
        except Exception:
            pass
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass

    if not avail_exps and sqlite_path:
        conn = None
        try:
            conn = sqlite3.connect(sqlite_path, timeout=10.0)
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.execute("PRAGMA busy_timeout = 5000;")
            df_e = pd.read_sql_query(
                "SELECT DISTINCT expiry FROM option_chain WHERE UPPER(instrument) = 'NIFTY' AND expiry IS NOT NULL AND expiry != '' ORDER BY expiry ASC",
                conn,
            )
            avail_exps = [str(x).strip() for x in df_e["expiry"].dropna().tolist() if str(x).strip()]
        except Exception:
            pass
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass

    if not avail_exps:
        return None, {}

    expiry_info = resolve_target_expiry_for_iv(target_date, avail_exps)
    selected_exp = expiry_info.get("selected_expiry")
    if not selected_exp:
        return None, expiry_info

    # 2. Fetch raw option chain rows for (NIFTY, selected_exp)
    raw_df = None
    if duck_path:
        conn = None
        try:
            conn = duckdb.connect(duck_path, read_only=True)
            col_names = {str(r[0]).lower() for r in conn.execute("DESCRIBE option_chain").fetchall()}
            if "time" in col_names and "timestamp" in col_names:
                time_expr = "COALESCE(CAST(time AS VARCHAR), strftime(timestamp, '%H:%M:%S'))"
            elif "time" in col_names:
                time_expr = "CAST(time AS VARCHAR)"
            else:
                time_expr = "strftime(timestamp, '%H:%M:%S')"
            raw_df = conn.execute(
                f"""
                SELECT
                    {time_expr} AS time_str,
                    CAST(strike AS DOUBLE) AS strike,
                    CAST(spot_price AS DOUBLE) AS spot_price,
                    CAST(CE_iv AS DOUBLE) AS CE_iv,
                    CAST(PE_iv AS DOUBLE) AS PE_iv
                FROM option_chain
                WHERE UPPER(instrument) = 'NIFTY' AND expiry = ?
                ORDER BY time_str ASC, strike ASC
                """,
                [selected_exp],
            ).df()
        except Exception:
            raw_df = None
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass

    if (raw_df is None or raw_df.empty) and sqlite_path:
        conn = None
        try:
            conn = sqlite3.connect(sqlite_path, timeout=10.0)
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.execute("PRAGMA busy_timeout = 5000;")
            raw_df = pd.read_sql_query(
                """
                SELECT
                    CAST(time AS TEXT) AS time_str,
                    CAST(strike AS REAL) AS strike,
                    CAST(spot_price AS REAL) AS spot_price,
                    CAST(CE_iv AS REAL) AS CE_iv,
                    CAST(PE_iv AS REAL) AS PE_iv
                FROM option_chain
                WHERE UPPER(instrument) = 'NIFTY' AND expiry = ?
                ORDER BY time_str ASC, strike ASC
                """,
                conn,
                params=[selected_exp],
            )
        except Exception:
            raw_df = None
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass

    if raw_df is None or raw_df.empty:
        return None, expiry_info

    # 3. Trim strictly to 09:15..end_time (15:00) and compute minute-by-minute Dynamic ATM IV
    raw_df["minute"] = raw_df["time_str"].astype(str).str.strip().str.slice(0, 5)
    raw_df = raw_df[(raw_df["minute"] >= "09:15") & (raw_df["minute"] <= end_time)].copy()
    if raw_df.empty:
        return None, expiry_info

    raw_df["strike_int"] = raw_df["strike"].round().astype(int)
    raw_df = raw_df.drop_duplicates(subset=["minute", "strike_int"], keep="last")

    # Spot series per minute
    spot_series = (
        raw_df.assign(spot_clean=raw_df["spot_price"].where(raw_df["spot_price"] > 0, np.nan))
        .groupby("minute")["spot_clean"]
        .last()
        .ffill()
        .bfill()
    )
    if spot_series.dropna().empty:
        return None, expiry_info

    minutes = sorted(spot_series.index.tolist())
    raw_df["ce_iv_clean"] = raw_df["CE_iv"].map(_clean_iv_pct)
    raw_df["pe_iv_clean"] = raw_df["PE_iv"].map(_clean_iv_pct)

    piv_ce = raw_df.pivot(index="minute", columns="strike_int", values="ce_iv_clean").reindex(minutes).ffill()
    piv_pe = raw_df.pivot(index="minute", columns="strike_int", values="pe_iv_clean").reindex(minutes).ffill()

    rows_out = []
    for m in minutes:
        sp = float(spot_series.loc[m])
        if np.isnan(sp) or sp <= 0:
            continue
        atm = int(round(sp / 50.0) * 50)
        ce_v = float(piv_ce.loc[m, atm]) if (atm in piv_ce.columns and pd.notna(piv_ce.loc[m, atm])) else np.nan
        pe_v = float(piv_pe.loc[m, atm]) if (atm in piv_pe.columns and pd.notna(piv_pe.loc[m, atm])) else np.nan
        if pd.notna(ce_v) and pd.notna(pe_v):
            comb_v = (ce_v + pe_v) / 2.0
        elif pd.notna(ce_v):
            comb_v = ce_v
        elif pd.notna(pe_v):
            comb_v = pe_v
        else:
            comb_v = np.nan
        rows_out.append({
            "time": m,
            "spot_price": sp,
            "atm_strike": atm,
            "ce_iv": ce_v,
            "pe_iv": pe_v,
            "combined_iv": comb_v,
        })

    if not rows_out:
        return None, expiry_info

    iv_df = pd.DataFrame(rows_out)
    iv_df[["ce_iv", "pe_iv", "combined_iv"]] = iv_df[["ce_iv", "pe_iv", "combined_iv"]].ffill().bfill()
    if iv_df["combined_iv"].dropna().empty:
        return None, expiry_info

    return iv_df, expiry_info


def compute_nifty_atm_basket_oi(raw_nifty_min: pd.DataFrame, full_day_times: list, range_count: int = 3) -> dict:
    """
    Replicates CE_PE_strike_Viewer's ATM Basket OI (Fixed 09:15 ATM ± 3 strikes = 7 strikes):
    - CE Change (Lots)
    - PE Change (Lots)
    - Combined (CE + PE)
    - Net Diff (PE - CE)
    """
    if raw_nifty_min is None or raw_nifty_min.empty:
        return {}

    valid_spots = raw_nifty_min["spot_price"].replace(0, np.nan).dropna()
    if valid_spots.empty:
        return {}
    initial_spot = float(valid_spots.iloc[0])
    step = 50
    fixed_atm = int(round(initial_spot / step) * step)
    basket_strikes = [fixed_atm + i * step for i in range(-range_count, range_count + 1)]

    sub = raw_nifty_min[raw_nifty_min["strike"].isin(basket_strikes)].copy()
    if sub.empty:
        return {}

    # Pivot per strike and forward-fill each strike cleanly BEFORE summing across the 7 strikes
    piv_ce = sub.pivot(index="time_min", columns="strike", values="CE_chng_oi").reindex(full_day_times).ffill().bfill().fillna(0)
    piv_pe = sub.pivot(index="time_min", columns="strike", values="PE_chng_oi").reindex(full_day_times).ffill().bfill().fillna(0)

    ce_sum = piv_ce.sum(axis=1).values.astype(float)
    pe_sum = piv_pe.sum(axis=1).values.astype(float)
    comb_sum = ce_sum + pe_sum
    net_diff = pe_sum - ce_sum

    return {
        "fixed_atm": fixed_atm,
        "min_strike": basket_strikes[0],
        "max_strike": basket_strikes[-1],
        "num_strikes": len(basket_strikes),
        "ce": ce_sum,
        "pe": pe_sum,
        "combined": comb_sum,
        "net": net_diff,
    }


def plot_stock_card_subplot(ax, st: dict, rank_num: int, st_times: list, base_grid_df: pd.DataFrame, x_today: np.ndarray, full_day_times: list, n_mins: int):
    """Renders a single heavyweight stock subplot with 2-row metric header, CE/PE Chg OI, and Spot."""
    st_sub_df = pd.DataFrame({
        "time_min": st_times,
        "ce_chg": st["ce_chg_lots"],
        "pe_chg": st["pe_chg_lots"],
        "spot": st["spot"],
    })
    st_sub_aligned = base_grid_df.merge(st_sub_df, on="time_min", how="left").ffill().bfill().fillna(0)

    ov_ce = st["ce_oi_lots"][-1]
    ov_pe = st["pe_oi_lots"][-1]
    chg_ce = st["ce_chg_lots"][-1]
    chg_pe = st["pe_chg_lots"][-1]
    pcr_ov = ov_pe / ov_ce if ov_ce > 0 else 0.0
    c_wall = st["ce_wall_ov"][-1]
    p_wall = st["pe_wall_ov"][-1]
    sp_open = st["open_spot"] or st["spot"][0] or 1.0
    sp_last = st["spot"][-1]
    sp_pct = ((sp_last - sp_open) / sp_open) * 100.0

    dom_col = "#4ade80" if chg_ce > chg_pe * 1.08 else ("#f87171" if chg_pe > chg_ce * 1.08 else "#f8fafc")
    hdr_title = (
        f"#{rank_num} {st['symbol']} (Wt: {st['weight']:.2f}% | Lot: {st['lot_size']})  •  "
        f"Spot: ₹{sp_last:.1f} ({sp_pct:+.2f}%)  •  Walls C:{c_wall:.0f} / P:{p_wall:.0f}\n"
        f"Ov OI: CE {format_oi(ov_ce)} / PE {format_oi(ov_pe)} (PCR {pcr_ov:.2f})   |   "
        f"Chg OI: CE {chg_ce:+,d} L / PE {chg_pe:+,d} L"
    )
    style_axis(ax, hdr_title, title_color=dom_col, title_size=10.5)

    ce_v = st_sub_aligned["ce_chg"].values
    pe_v = st_sub_aligned["pe_chg"].values
    ax.plot(x_today, ce_v, color="#22c55e", linewidth=1.9, label="CE Chg (Lots)")
    ax.plot(x_today, pe_v, color="#ef4444", linewidth=1.9, label="PE Chg (Lots)")
    ax.fill_between(x_today, ce_v, pe_v, where=(ce_v >= pe_v), color="#22c55e", alpha=0.07, interpolate=True)
    ax.fill_between(x_today, ce_v, pe_v, where=(pe_v > ce_v), color="#ef4444", alpha=0.07, interpolate=True)
    ax.axhline(0, color="#475569", linewidth=0.85)
    ax.yaxis.set_major_formatter(ticker.FuncFormatter(format_oi))
    ax.set_ylabel("Chg OI (Lots)", color="#cbd5e1", fontsize=9)

    ax_r = ax.twinx()
    ax_r.plot(x_today, st_sub_aligned["spot"].values, color="#ffffff", linewidth=1.2, linestyle=":", alpha=0.7)
    ax_r.set_ylabel("Spot (₹)", color="#94a3b8", fontsize=8.5)
    ax_r.tick_params(axis="y", colors="#94a3b8", labelsize=8)

    ax.set_xticks(list(range(0, n_mins, 30)))
    ax.set_xticklabels([full_day_times[i] for i in range(0, n_mins, 30)])
    ax.set_xlim(-2, n_mins + 2)
    ax.legend(loc="upper left", ncol=2, frameon=True, facecolor="#0e0f14", edgecolor="#334155", fontsize=8, labelcolor="#cbd5e1")
    del st_sub_df, st_sub_aligned


def _init_worker():
    global _WORKER_OHLC_MAP
    _WORKER_OHLC_MAP = build_ohlc_map_from_csv("2025-08-25")


def render_single_day_pdf_task(task: dict) -> tuple[bool, str, str]:
    """
    Renders a crisp 5-Page PDF for `target_date` and immediately frees all RAM.
      Page 1: Chart 1 (3-Day Context) & Chart 2 (Today 1-Min Candles + 45/105 EMA)
      Page 2: Chart 3 (Nifty CE Top-6 Strikes) & Chart 4 (Nifty PE Top-6 Strikes)
      Page 3: Chart 5 (Nifty ATM Basket OI) & Chart 6 (Top 10 Heavyweight Stocks Combined OI)
      Page 4: Top 10 Heavyweights Grid Part 1 (Stocks #1 to #6: 1 2 / 3 4 / 5 6)
      Page 5: Top 10 Heavyweights Grid Part 2 (Stocks #7 to #10: 7 8 / 9 10 + Session Summary)
    """
    global _WORKER_OHLC_MAP
    if _WORKER_OHLC_MAP is None:
        _WORKER_OHLC_MAP = build_ohlc_map_from_csv("2025-08-25")

    target_date = task["target_date"]
    prev_date = task["prev_date"]
    next_date = task["next_date"]
    regime_label = task["regime_label"]
    subtype = task.get("subtype", "")
    seq_num = task["seq_num"]
    total_in_cat = task["total_in_cat"]
    pdf_path = task["pdf_path"]

    figs = []
    try:
        full_day_times = pd.date_range("09:15", "15:30", freq="1min").strftime("%H:%M").tolist()
        n_mins = len(full_day_times)
        base_grid_df = pd.DataFrame({"time_min": full_day_times})
        x_today = np.arange(0, n_mins)
        today_tick_idx = list(range(0, n_mins, 15))
        if (n_mins - 1) not in today_tick_idx:
            today_tick_idx.append(n_mins - 1)
        today_tick_labels = [full_day_times[i] for i in today_tick_idx]

        def align_ohlc(d_str):
            if not d_str or d_str not in _WORKER_OHLC_MAP:
                return None
            raw = _WORKER_OHLC_MAP[d_str][["time_min", "open", "high", "low", "close"]]
            m = base_grid_df.merge(raw, on="time_min", how="left")
            m[["open", "high", "low", "close"]] = m[["open", "high", "low", "close"]].ffill().bfill()
            return m

        ohlc_prev = align_ohlc(prev_date)
        ohlc_curr = align_ohlc(target_date)
        ohlc_next = align_ohlc(next_date)
        if ohlc_curr is None or ohlc_curr.empty:
            return False, target_date, "Missing current day OHLC"

        # Continuous 45 EMA (Green) & 105 EMA (Red) warmed up from Yesterday -> Current Day -> Next Day
        ema_frames = []
        if ohlc_prev is not None:
            ema_frames.append(ohlc_prev[["close"]].assign(_seg="PREV"))
        ema_frames.append(ohlc_curr[["close"]].assign(_seg="CURR"))
        if ohlc_next is not None:
            ema_frames.append(ohlc_next[["close"]].assign(_seg="NEXT"))
        ema_cat = pd.concat(ema_frames, ignore_index=True)
        ema_cat["ema45"] = ema_cat["close"].ewm(span=45, adjust=False).mean()
        ema_cat["ema105"] = ema_cat["close"].ewm(span=105, adjust=False).mean()
        curr_ema_df = ema_cat[ema_cat["_seg"] == "CURR"].reset_index(drop=True)

        # Fetch Nifty Index option chain (for Page 2 Strikes & Page 3 ATM Basket OI)
        raw_nifty_df, expiry_str = fetch_nifty_index_option_chain_safe(target_date)
        if raw_nifty_df is not None and not raw_nifty_df.empty:
            raw_nifty_df["time_min"] = raw_nifty_df["time"].astype(str).str.slice(0, 5)
            raw_nifty_df = raw_nifty_df[(raw_nifty_df["time_min"] >= "09:15") & (raw_nifty_df["time_min"] <= "15:30")]
            raw_nifty_min = raw_nifty_df.drop_duplicates(subset=["time_min", "strike"], keep="last").copy()
            raw_nifty_min["time"] = raw_nifty_min["time_min"]
            pivoted_ce, strikes_ce = get_top_session_strikes_pivoted(raw_nifty_min, option_type="CE", top_n=6)
            pivoted_pe, strikes_pe = get_top_session_strikes_pivoted(raw_nifty_min, option_type="PE", top_n=6)
            strike_color_map = build_strike_color_map(strikes_ce, strikes_pe)
            atm_basket = compute_nifty_atm_basket_oi(raw_nifty_min, full_day_times, range_count=3)
            del raw_nifty_df, raw_nifty_min
        else:
            pivoted_ce, strikes_ce, pivoted_pe, strikes_pe, strike_color_map, atm_basket = None, [], None, [], {}, {}

        # Fetch Top 10 Heavyweight Stocks Combined & Individual OI
        top10_symbols = [x["symbol"] for x in NIFTY_WEIGHTAGES[:10]]
        stock_payload = compute_weighted_stock_oi(target_date, top10_symbols, strike_window=5)

        # Key Price & Gap Metrics
        prev_close = float(ohlc_prev["close"].iloc[-1]) if ohlc_prev is not None else float(ohlc_curr["open"].iloc[0])
        prev_high = float(ohlc_prev["high"].max()) if ohlc_prev is not None else 0.0
        prev_low = float(ohlc_prev["low"].min()) if ohlc_prev is not None else 0.0

        today_open = float(ohlc_curr["open"].iloc[0])
        today_high = float(ohlc_curr["high"].max())
        today_low = float(ohlc_curr["low"].min())
        today_close = float(ohlc_curr["close"].iloc[-1])
        today_range = today_high - today_low
        today_range_pct = (today_range / today_open) * 100.0 if today_open else 0.0
        today_net = today_close - today_open
        today_net_pct = (today_net / today_open) * 100.0 if today_open else 0.0

        gap_pts = today_open - prev_close
        gap_pct = (gap_pts / prev_close) * 100.0 if prev_close else 0.0
        gap_type = "GAP UP" if gap_pts > 15 else ("GAP DOWN" if gap_pts < -15 else "FLAT OPEN")

        if ohlc_next is not None:
            next_open = float(ohlc_next["open"].iloc[0])
            next_high = float(ohlc_next["high"].max())
            next_low = float(ohlc_next["low"].min())
            next_close = float(ohlc_next["close"].iloc[-1])
            next_gap_pts = next_open - today_close
            next_gap_type = "GAP UP" if next_gap_pts > 15 else ("GAP DOWN" if next_gap_pts < -15 else "FLAT")
            next_net_pts = next_close - next_open
            next_summary_str = f"Next ({next_date}): {next_gap_type} {next_gap_pts:+.0f} | O:{next_open:.0f} H:{next_high:.0f} L:{next_low:.0f} C:{next_close:.0f} ({next_net_pts:+.0f})"
        else:
            next_summary_str = "Next Day: N/A (Latest)"

        banner_prefix = f"[{regime_label} — {subtype}  #{seq_num:03d}/{total_in_cat:03d}]  DATE: {target_date}"

        # =====================================================================
        # PAGE 1: CHARTS 1 & 2 (3-Day Context + Today 1-Min Candles & 45/105 EMA)
        # =====================================================================
        fig1 = plt.figure(figsize=(22, 14), facecolor=BG_COLOR)
        figs.append(fig1)
        gs1 = gridspec.GridSpec(2, 1, height_ratios=[1.0, 1.15], hspace=0.20, left=0.05, right=0.96, top=0.90, bottom=0.055)
        fig1.suptitle(
            f"{banner_prefix}  |  PAGE 1/7: NIFTY 50 PRICE STRUCTURE\n"
            f"Open: {gap_type} {gap_pts:+.1f} pts ({gap_pct:+.2f}%)  |  Range: {today_range:.1f} pts ({today_range_pct:.2f}%)  |  Net: {today_net:+.1f} pts ({today_net_pct:+.2f}%)",
            color="#ffffff", fontsize=13.5, fontweight="bold", y=0.968
        )

        # Chart 1: 3-Day 1-Min Context
        ax1 = fig1.add_subplot(gs1[0, 0])
        style_axis(ax1, f"1. THREE-DAY 1-MINUTE CONTEXT:  Yesterday ({prev_date or 'N/A'})  ➔  CURRENT DAY ({target_date})  ➔  {next_summary_str}", title_color="#38bdf8")

        x_prev = np.arange(0, n_mins)
        x_curr_3d = np.arange(n_mins, 2 * n_mins)
        x_next_3d = np.arange(2 * n_mins, 3 * n_mins)
        if ohlc_prev is not None:
            draw_candlesticks_fast(ax1, ohlc_prev, x_prev, width=0.66)
        draw_candlesticks_fast(ax1, ohlc_curr, x_curr_3d, width=0.66)
        if ohlc_next is not None:
            draw_candlesticks_fast(ax1, ohlc_next, x_next_3d, width=0.66)

        ax1.axvspan(n_mins - 0.5, 2 * n_mins - 0.5, color="#f59e0b", alpha=0.045, zorder=1)
        ax1.axvline(n_mins - 0.5, color="#f59e0b", linestyle="-", linewidth=1.8, zorder=6)
        ax1.axvline(2 * n_mins - 0.5, color="#38bdf8", linestyle="-", linewidth=1.8, zorder=6)

        if prev_high > 0 and prev_low > 0:
            ax1.plot([0, 2 * n_mins], [prev_high, prev_high], color="#94a3b8", linestyle=":", linewidth=1.0, alpha=0.75, label=f"Yest High ({prev_high:.0f})")
            ax1.plot([0, 2 * n_mins], [prev_low, prev_low], color="#94a3b8", linestyle=":", linewidth=1.0, alpha=0.75, label=f"Yest Low ({prev_low:.0f})")
            ax1.plot([0, 2 * n_mins], [prev_close, prev_close], color="#f59e0b", linestyle="--", linewidth=1.1, alpha=0.85, label=f"Yest Close ({prev_close:.0f})")
        ax1.plot([n_mins, 3 * n_mins], [today_high, today_high], color="#4ade80", linestyle=":", linewidth=1.0, alpha=0.8, label=f"Today High ({today_high:.0f})")
        ax1.plot([n_mins, 3 * n_mins], [today_low, today_low], color="#f87171", linestyle=":", linewidth=1.0, alpha=0.8, label=f"Today Low ({today_low:.0f})")
        ax1.plot([n_mins, 3 * n_mins], [today_close, today_close], color="#38bdf8", linestyle="--", linewidth=1.1, alpha=0.85, label=f"Today Close ({today_close:.0f})")

        if ohlc_prev is not None:
            ax1.text(0.01, 0.95, f"◀ YESTERDAY ({prev_date}) | H:{prev_high:.0f} L:{prev_low:.0f} C:{prev_close:.0f}",
                     transform=ax1.transAxes, color="#cbd5e1", fontsize=9.5, fontweight="bold", va="top",
                     bbox=dict(boxstyle="round,pad=0.25", facecolor="#1e293b", edgecolor="#334155", alpha=0.9))
        ax1.text(0.345, 0.95, f"★ CURRENT DAY ({target_date}) | {gap_type} ({gap_pts:+.0f}) | O:{today_open:.0f} H:{today_high:.0f} L:{today_low:.0f} C:{today_close:.0f}",
                 transform=ax1.transAxes, color="#fef08a", fontsize=9.5, fontweight="bold", va="top",
                 bbox=dict(boxstyle="round,pad=0.25", facecolor="#1e293b", edgecolor="#f59e0b", alpha=0.92))
        if ohlc_next is not None:
            ax1.text(0.68, 0.95, f"▶ NEXT DAY ({next_date}) | {next_gap_type} ({next_gap_pts:+.0f}) | O:{next_open:.0f} H:{next_high:.0f} L:{next_low:.0f} C:{next_close:.0f}",
                     transform=ax1.transAxes, color="#bae6fd", fontsize=9.5, fontweight="bold", va="top",
                     bbox=dict(boxstyle="round,pad=0.25", facecolor="#1e293b", edgecolor="#38bdf8", alpha=0.9))

        tick_pos_3d = list(range(0, n_mins, 45)) + list(range(n_mins, 2 * n_mins, 45)) + list(range(2 * n_mins, 3 * n_mins, 45))
        tick_lbl_3d = ([f"Y-{full_day_times[i]}" for i in range(0, n_mins, 45)] +
                       [f"T-{full_day_times[i - n_mins]}" for i in range(n_mins, 2 * n_mins, 45)] +
                       [f"N-{full_day_times[i - 2 * n_mins]}" for i in range(2 * n_mins, 3 * n_mins, 45)])
        ax1.set_xticks(tick_pos_3d)
        ax1.set_xticklabels(tick_lbl_3d)
        ax1.set_xlim(-3, 3 * n_mins + 3)
        ax1.set_ylabel("Nifty 50 (3-Day)", color="#cbd5e1", fontsize=10)
        ax1.legend(loc="lower left", ncol=6, frameon=True, facecolor="#0e0f14", edgecolor="#334155", fontsize=8.5, labelcolor="#cbd5e1")

        # Chart 2: Today 1-Min Nifty Candles + 45 EMA (Green) + 105 EMA (Red)
        ax2 = fig1.add_subplot(gs1[1, 0])
        style_axis(
            ax2,
            f"2. CURRENT DAY NIFTY 50 — 1-Minute Candlesticks ({target_date})  |  45 EMA (Green) & 105 EMA (Red)  |  "
            f"O:{today_open:.1f}  H:{today_high:.1f}  L:{today_low:.1f}  C:{today_close:.1f}  (Net {today_net:+.1f} pts)",
            title_color="#f8fafc"
        )
        draw_candlesticks_fast(ax2, ohlc_curr, x_today, width=0.64)
        ax2.plot(x_today, curr_ema_df["ema45"].values, color="#22c55e", linewidth=1.7, alpha=0.95, label="45 EMA (1m)")
        ax2.plot(x_today, curr_ema_df["ema105"].values, color="#ef4444", linewidth=1.7, alpha=0.95, label="105 EMA (1m)")
        if prev_close > 0:
            ax2.axhline(prev_close, color="#f59e0b", linestyle="--", linewidth=1.05, alpha=0.82, label=f"Prev Close ({prev_close:.0f})")
        ax2.set_xticks(today_tick_idx)
        ax2.set_xticklabels(today_tick_labels)
        ax2.set_xlim(-2, n_mins + 2)
        ax2.set_ylabel("Nifty 50 Spot", color="#cbd5e1", fontsize=10)
        ax2.set_xlabel("Intraday 1-Minute Timeline (09:15 to 15:30 IST)", color="#cbd5e1", fontsize=10, labelpad=6)
        ax2.legend(loc="upper left", ncol=4, frameon=True, facecolor="#0e0f14", edgecolor="#334155", fontsize=9, labelcolor="#cbd5e1")

        # =====================================================================
        # PAGE 2: FULL 1-MINUTE NIFTY FUTURES CHART (GoCharting Pro Capture)
        # =====================================================================
        fig_fut = plt.figure(figsize=(22, 14), facecolor=BG_COLOR)
        figs.append(fig_fut)
        fig_fut.suptitle(
            f"{banner_prefix}  |  PAGE 2/7: NIFTY FUTURES — 1-MINUTE ORDERFLOW, VWAP & VOLUME CHART\n"
            f"Full Session View (Prev Afternoon -> Current Day 09:15–15:30 IST)  |  Source: GoCharting Pro",
            color="#ffffff", fontsize=13.5, fontweight="bold", y=0.972
        )
        ax_fut = fig_fut.add_axes([0.015, 0.02, 0.97, 0.895])
        ax_fut.set_facecolor(BG_COLOR)
        ax_fut.set_xticks([])
        ax_fut.set_yticks([])
        for sp in ax_fut.spines.values():
            sp.set_color("#2e3446")
            sp.set_linewidth(1.0)

        fut_png_path = os.path.join(FUT_CHARTS_DIR, f"{target_date}_NIFTY_FUT_1m.png")
        if os.path.isfile(fut_png_path):
            with PILImage.open(fut_png_path) as pil_im:
                w_img, h_img = pil_im.size
                # Crop outer GoCharting toolbars (left drawing bar, right icon rail, bottom Publish/Save bar)
                # while keeping the top contract header (NIFTY26DECFUT 1m), price axis, and time axis intact
                crop_box = (
                    int(w_img * 0.021),
                    0,
                    int(w_img * 0.979),
                    int(h_img * 0.972),
                )
                cropped_im = pil_im.crop(crop_box)
                fut_arr = np.asarray(cropped_im)
                cropped_im.close()
            ax_fut.imshow(fut_arr, aspect="auto", interpolation="bilinear")
            del fut_arr
        else:
            ax_fut.text(
                0.5, 0.5,
                f"Nifty Futures 1-Min Chart Not Yet Captured for {target_date}\n\n"
                f"Expected file: fut_charts/{target_date}_NIFTY_FUT_1m.png\n"
                f"Run: python gocharting_fut_capture.py --date {target_date}",
                transform=ax_fut.transAxes,
                color="#94a3b8", fontsize=14, ha="center", va="center", family="monospace",
                bbox=dict(boxstyle="round,pad=0.8", facecolor="#14161f", edgecolor="#334155"),
            )

        # =====================================================================
        # PAGE 3: CHARTS 3 & 4 (Nifty Index CE Top-6 Strikes & PE Top-6 Strikes)
        # =====================================================================
        fig2 = plt.figure(figsize=(22, 14), facecolor=BG_COLOR)
        figs.append(fig2)
        gs2 = gridspec.GridSpec(2, 1, height_ratios=[1.0, 1.0], hspace=0.20, left=0.05, right=0.95, top=0.90, bottom=0.055)
        fig2.suptitle(
            f"{banner_prefix}  |  PAGE 3/7: NIFTY INDEX STRIKE TRENDS (TOP 6 CE & PE CHANGE IN OI)\n"
            f"Expiry: {expiry_str or 'Nearest'}  |  Unified Strike Color Map across Call (Top) & Put (Bottom)",
            color="#ffffff", fontsize=13.5, fontweight="bold", y=0.968
        )

        # Chart 3: CE Change in OI (Top 6 Strikes)
        ax3 = fig2.add_subplot(gs2[0, 0])
        style_axis(ax3, f"3. NIFTY INDEX — CE Change in OI (Top 6 Session Strikes in Lots)  |  Expiry: {expiry_str or 'Nearest'}", title_color="#4ade80")
        if pivoted_ce is not None and not pivoted_ce.empty:
            ce_aligned = pd.DataFrame({"time": full_day_times}).merge(pivoted_ce, on="time", how="left").ffill().bfill().fillna(0)
            for stk in strikes_ce:
                if stk in ce_aligned.columns:
                    c = strike_color_map.get(stk, "#22c55e")
                    stk_lbl = f"{int(stk)} CE" if float(stk).is_integer() else f"{stk} CE"
                    ax3.plot(x_today, ce_aligned[stk].values, color=c, linewidth=1.8, label=stk_lbl)
            ax3_r = ax3.twinx()
            ax3_r.plot(x_today, ohlc_curr["close"].values, color="#ffffff", linewidth=1.4, alpha=0.62, linestyle=":")
            ax3_r.set_ylabel("Nifty Spot", color="#94a3b8", fontsize=9.5)
            ax3_r.tick_params(axis="y", colors="#94a3b8", labelsize=8.5)
            ax3.legend(loc="upper left", ncol=7, frameon=True, facecolor="#0e0f14", edgecolor="#334155", fontsize=9, labelcolor="#cbd5e1")
            del ce_aligned
        ax3.axhline(0, color="#475569", linewidth=0.95)
        ax3.yaxis.set_major_formatter(ticker.FuncFormatter(format_oi))
        ax3.set_ylabel("CE Chg OI (Lots)", color="#4ade80", fontsize=10)
        ax3.set_xticks(today_tick_idx)
        ax3.set_xticklabels(today_tick_labels)
        ax3.set_xlim(-2, n_mins + 2)

        # Chart 4: PE Change in OI (Top 6 Strikes)
        ax4 = fig2.add_subplot(gs2[1, 0], sharex=ax3)
        style_axis(ax4, f"4. NIFTY INDEX — PE Change in OI (Top 6 Session Strikes in Lots)  |  Expiry: {expiry_str or 'Nearest'}", title_color="#f87171")
        if pivoted_pe is not None and not pivoted_pe.empty:
            pe_aligned = pd.DataFrame({"time": full_day_times}).merge(pivoted_pe, on="time", how="left").ffill().bfill().fillna(0)
            for stk in strikes_pe:
                if stk in pe_aligned.columns:
                    c = strike_color_map.get(stk, "#ef4444")
                    stk_lbl = f"{int(stk)} PE" if float(stk).is_integer() else f"{stk} PE"
                    ax4.plot(x_today, pe_aligned[stk].values, color=c, linewidth=1.8, label=stk_lbl)
            ax4_r = ax4.twinx()
            ax4_r.plot(x_today, ohlc_curr["close"].values, color="#ffffff", linewidth=1.4, alpha=0.62, linestyle=":")
            ax4_r.set_ylabel("Nifty Spot", color="#94a3b8", fontsize=9.5)
            ax4_r.tick_params(axis="y", colors="#94a3b8", labelsize=8.5)
            ax4.legend(loc="upper left", ncol=7, frameon=True, facecolor="#0e0f14", edgecolor="#334155", fontsize=9, labelcolor="#cbd5e1")
            del pe_aligned
        ax4.axhline(0, color="#475569", linewidth=0.95)
        ax4.yaxis.set_major_formatter(ticker.FuncFormatter(format_oi))
        ax4.set_ylabel("PE Chg OI (Lots)", color="#f87171", fontsize=10)
        ax4.set_xlabel("Intraday 1-Minute Timeline (09:15 to 15:30 IST)", color="#cbd5e1", fontsize=10, labelpad=6)

        # =====================================================================
        # PAGE 4: FULL-PAGE NIFTY DYNAMIC ATM IV TRENDS (09:15 to 15:00 IST)
        # =====================================================================
        iv_df, iv_exp_info = fetch_nifty_atm_iv_for_pdf(target_date, end_time="15:00")
        fig_iv = plt.figure(figsize=(22, 14), facecolor=BG_COLOR)
        figs.append(fig_iv)
        gs_iv = gridspec.GridSpec(1, 1, left=0.055, right=0.945, top=0.875, bottom=0.095)
        ax_iv = fig_iv.add_subplot(gs_iv[0, 0])
        ax_iv.set_facecolor(PANEL_BG)
        ax_iv.grid(True, color=GRID_COLOR, linestyle="--", linewidth=0.65, alpha=0.85)
        for sp in ax_iv.spines.values():
            sp.set_color("#2e3446")
            sp.set_linewidth(0.9)

        if iv_df is not None and not iv_df.empty:
            iv_times = iv_df["time"].values
            iv_x = np.arange(len(iv_times))
            iv_spot = iv_df["spot_price"].values
            iv_comb = iv_df["combined_iv"].values
            iv_ce = iv_df["ce_iv"].values
            iv_pe = iv_df["pe_iv"].values
            iv_atm = iv_df["atm_strike"].values

            l_comb = ax_iv.plot(iv_x, iv_comb, color="#a855f7", linewidth=2.6, label="Combined ATM IV ((CE+PE)/2)", zorder=4)
            l_ce = ax_iv.plot(iv_x, iv_ce, color="#3b82f6", linewidth=1.7, alpha=0.90, label="ATM Call IV (CE)", zorder=3)
            l_pe = ax_iv.plot(iv_x, iv_pe, color="#f59e0b", linewidth=1.7, alpha=0.90, label="ATM Put IV (PE)", zorder=3)

            ax_iv.set_ylabel("Implied Volatility (%)", color="#a855f7", fontsize=11.5, fontweight="bold", labelpad=10)
            ax_iv.yaxis.set_major_formatter(ticker.FormatStrFormatter("%.2f%%"))
            ax_iv.tick_params(axis="x", colors="#cbd5e1", labelsize=9.5)
            ax_iv.tick_params(axis="y", colors="#e2e8f0", labelsize=9.5)
            ax_iv.set_xlabel("Intraday 1-Minute Timeline (09:15 to 15:00 IST — Trimmed to Prevent EOD Expiry IV Spikes)", color="#cbd5e1", fontsize=10.5, labelpad=10)

            all_iv_vals = np.concatenate([
                iv_comb[~np.isnan(iv_comb)],
                iv_ce[~np.isnan(iv_ce)],
                iv_pe[~np.isnan(iv_pe)],
            ])
            if len(all_iv_vals) > 0:
                iv_min, iv_max = float(np.min(all_iv_vals)), float(np.max(all_iv_vals))
                iv_pad = max((iv_max - iv_min) * 0.12, 0.5)
                ax_iv.set_ylim(max(0.0, iv_min - iv_pad), iv_max + iv_pad)

            n_iv = len(iv_times)
            iv_step = max(1, n_iv // 14)
            iv_tick_idx = list(range(0, n_iv, iv_step))
            if (n_iv - 1) not in iv_tick_idx and n_iv > 1:
                if (n_iv - 1) - iv_tick_idx[-1] >= iv_step // 2:
                    iv_tick_idx.append(n_iv - 1)
            ax_iv.set_xticks(iv_tick_idx)
            ax_iv.set_xticklabels([iv_times[i] for i in iv_tick_idx])
            ax_iv.set_xlim(-2, n_iv + 2)

            ax_iv_r = ax_iv.twinx()
            l_spot = ax_iv_r.plot(iv_x, iv_spot, color="#ffffff", linewidth=1.9, alpha=0.82, label="Nifty Spot Price", zorder=5)
            ax_iv_r.set_ylabel("NIFTY Spot Price", color="#ffffff", fontsize=11.5, fontweight="bold", labelpad=12)
            ax_iv_r.tick_params(axis="y", colors="#ffffff", labelsize=9.5)
            ax_iv_r.yaxis.set_major_formatter(ticker.FormatStrFormatter("%.2f"))
            for sp in ax_iv_r.spines.values():
                sp.set_color("#2e3446")

            valid_sp = iv_spot[~np.isnan(iv_spot)]
            if len(valid_sp) > 0:
                s_min, s_max = float(np.min(valid_sp)), float(np.max(valid_sp))
                s_pad = max((s_max - s_min) * 0.12, 20.0)
                ax_iv_r.set_ylim(s_min - s_pad, s_max + s_pad)

            last_t = iv_times[-1]
            last_sp = float(iv_spot[-1])
            last_atm_k = int(iv_atm[-1])
            last_c_iv = float(iv_comb[-1]) if not np.isnan(iv_comb[-1]) else 0.0
            last_ce_iv = float(iv_ce[-1]) if not np.isnan(iv_ce[-1]) else 0.0
            last_pe_iv = float(iv_pe[-1]) if not np.isnan(iv_pe[-1]) else 0.0
            last_skew = last_pe_iv - last_ce_iv
            open_c_iv = float(iv_comb[0]) if not np.isnan(iv_comb[0]) else last_c_iv
            high_c_iv = float(np.nanmax(iv_comb))
            low_c_iv = float(np.nanmin(iv_comb))

            sel_exp = iv_exp_info.get("selected_expiry", "N/A")
            exp_lbl = iv_exp_info.get("expiry_type_label", "Active Expiry")
            d_num = iv_exp_info.get("day_number", "?")
            tot_d = iv_exp_info.get("total_trading_days", "?")

            fig_iv.suptitle(
                f"{banner_prefix}  |  PAGE 4/7: NIFTY DYNAMIC ATM IMPLIED VOLATILITY (IV) TRENDS (09:15–15:00 IST)\n"
                f"Active IV Expiry: {sel_exp} ({exp_lbl} • Cycle Day {d_num}/{tot_d})",
                color="#ffffff", fontsize=13.5, fontweight="bold", y=0.968
            )
            ax_iv.set_title(
                f"As of {last_t}  ▸  Spot: {last_sp:,.2f}  |  ATM Strike: {last_atm_k}  |  "
                f"Combined IV: {last_c_iv:.2f}% (O: {open_c_iv:.2f}%  H: {high_c_iv:.2f}%  L: {low_c_iv:.2f}%)  |  "
                f"Call IV: {last_ce_iv:.2f}%  |  Put IV: {last_pe_iv:.2f}%  |  Skew (PE−CE): {last_skew:+.2f}%",
                color="#e2e8f0", fontsize=10.8, pad=12, loc="center",
                bbox=dict(boxstyle="round,pad=0.4", facecolor="#14161f", edgecolor="#334155", linewidth=1.0),
            )

            all_iv_lines = l_comb + l_ce + l_pe + l_spot
            all_iv_labels = [
                f"Combined ATM IV ({last_c_iv:.2f}%)",
                f"ATM Call IV ({last_ce_iv:.2f}%)",
                f"ATM Put IV ({last_pe_iv:.2f}%)",
                f"Nifty Spot ({last_sp:,.2f})",
            ]
            ax_iv.legend(
                all_iv_lines, all_iv_labels,
                loc="upper left", bbox_to_anchor=(0.0, -0.075),
                ncol=4, frameon=False, fontsize=10, labelcolor="#e2e8f0",
            )
            del iv_df
        else:
            fig_iv.suptitle(
                f"{banner_prefix}  |  PAGE 4/7: NIFTY DYNAMIC ATM IMPLIED VOLATILITY (IV) TRENDS (09:15–15:00 IST)",
                color="#ffffff", fontsize=13.5, fontweight="bold", y=0.968
            )
            ax_iv.text(
                0.5, 0.5, f"No Valid NIFTY ATM IV Data Available for {target_date}",
                transform=ax_iv.transAxes, color="#94a3b8", fontsize=14, ha="center", va="center", family="monospace",
            )

        # =====================================================================
        # PAGE 5: CHARTS 5 & 6 (Nifty ATM Basket OI vs Top 10 Heavyweight Stocks OI)
        # =====================================================================
        fig3 = plt.figure(figsize=(22, 14), facecolor=BG_COLOR)
        figs.append(fig3)
        gs3 = gridspec.GridSpec(2, 1, height_ratios=[1.0, 1.0], hspace=0.20, left=0.05, right=0.95, top=0.90, bottom=0.055)
        fig3.suptitle(
            f"{banner_prefix}  |  PAGE 5/7: INDEX ATM BASKET OI  vs.  TOP 10 HEAVYWEIGHT STOCKS COMBINED OI\n"
            f"Aligned 1:1 on 09:15–15:30 X-Axis to Spot Confirmation & Index-vs-Stocks Divergence",
            color="#ffffff", fontsize=13.5, fontweight="bold", y=0.968
        )

        # Chart 5: Nifty Index ATM Basket OI (Fixed 09:15 ATM ± 3 Strikes = 7 Strikes)
        ax5 = fig3.add_subplot(gs3[0, 0])
        if atm_basket:
            b_ce = atm_basket["ce"]
            b_pe = atm_basket["pe"]
            b_comb = atm_basket["combined"]
            b_net = atm_basket["net"]
            last_bce, last_bpe, last_bcomb, last_bnet = b_ce[-1], b_pe[-1], b_comb[-1], b_net[-1]
            b_bias = "BULLISH (PE > CE)" if last_bnet > 0 else ("BEARISH (CE > PE)" if last_bnet < 0 else "NEUTRAL")

            style_axis(
                ax5,
                f"5. NIFTY INDEX — ATM BASKET OI (09:15 ATM {atm_basket['fixed_atm']} | Strikes {atm_basket['min_strike']}–{atm_basket['max_strike']})  |  "
                f"CE: {format_oi(last_bce)}  |  PE: {format_oi(last_bpe)}  |  Combined: {format_oi(last_bcomb)}  |  Net(PE−CE): {format_oi(last_bnet)} [{b_bias}]",
                title_color="#38bdf8"
            )
            ax5.plot(x_today, b_ce, color="#22c55e", linewidth=2.3, label=f"Index CE Basket ({format_oi(last_bce)})")
            ax5.plot(x_today, b_pe, color="#ef4444", linewidth=2.3, label=f"Index PE Basket ({format_oi(last_bpe)})")
            ax5.plot(x_today, b_comb, color="#f59e0b", linewidth=1.8, linestyle="--", alpha=0.9, label=f"Combined CE+PE ({format_oi(last_bcomb)})")
            ax5.fill_between(x_today, b_ce, b_pe, where=(b_ce >= b_pe), color="#22c55e", alpha=0.09, interpolate=True)
            ax5.fill_between(x_today, b_ce, b_pe, where=(b_pe > b_ce), color="#ef4444", alpha=0.09, interpolate=True)

            ax5_r = ax5.twinx()
            ax5_r.plot(x_today, ohlc_curr["close"].values, color="#ffffff", linewidth=1.45, alpha=0.68, linestyle=":")
            ax5_r.set_ylabel("Nifty Spot", color="#94a3b8", fontsize=9.5)
            ax5_r.tick_params(axis="y", colors="#94a3b8", labelsize=8.5)
            ax5.legend(loc="upper left", ncol=4, frameon=True, facecolor="#0e0f14", edgecolor="#334155", fontsize=9, labelcolor="#cbd5e1")
        else:
            style_axis(ax5, "5. NIFTY INDEX — ATM BASKET OI (No Data)", title_color="#38bdf8")

        ax5.axhline(0, color="#475569", linewidth=0.95)
        ax5.yaxis.set_major_formatter(ticker.FuncFormatter(format_oi))
        ax5.set_ylabel("ATM Basket Chg OI (Lots)", color="#38bdf8", fontsize=10)
        ax5.set_xticks(today_tick_idx)
        ax5.set_xticklabels(today_tick_labels)
        ax5.set_xlim(-2, n_mins + 2)

        # Chart 6: Top 10 Heavyweight Stocks Combined Weighted CE vs PE
        ax6 = fig3.add_subplot(gs3[1, 0], sharex=ax5)
        if "error" not in stock_payload:
            st_times = stock_payload["times"]
            norm_blk = stock_payload["series"]["CHG_OI"]["NORM_WEIGHT"]
            st_df = pd.DataFrame({"time_min": st_times, "ce_norm": norm_blk["ce"], "pe_norm": norm_blk["pe"]})
            st_aligned = base_grid_df.merge(st_df, on="time_min", how="left").ffill().bfill().fillna(0)
            ce_s = st_aligned["ce_norm"].values
            pe_s = st_aligned["pe_norm"].values
            last_ce = float(ce_s[-1])
            last_pe = float(pe_s[-1])
            dom_txt = "CE HEAVY (Bearish Call Writing)" if last_ce > last_pe * 1.05 else ("PE HEAVY (Bullish Put Writing)" if last_pe > last_ce * 1.05 else "BALANCED FIGHT")

            style_axis(
                ax6,
                f"6. TOP 10 NIFTY HEAVYWEIGHT STOCKS ({stock_payload['total_weight_covered']}% Nifty Wt, Near-ATM ±5 Strikes) — "
                f"Combined Stock CE: {last_ce:+.2f}%  vs  Combined Stock PE: {last_pe:+.2f}%  [{dom_txt}]",
                title_color="#facc15"
            )
            ax6.plot(x_today, ce_s, color="#22c55e", linewidth=2.4, label=f"Combined Stock CE ({last_ce:+.2f}%)")
            ax6.plot(x_today, pe_s, color="#ef4444", linewidth=2.4, label=f"Combined Stock PE ({last_pe:+.2f}%)")
            ax6.fill_between(x_today, ce_s, pe_s, where=(ce_s >= pe_s), color="#22c55e", alpha=0.10, interpolate=True)
            ax6.fill_between(x_today, ce_s, pe_s, where=(pe_s > ce_s), color="#ef4444", alpha=0.10, interpolate=True)

            ax6_r = ax6.twinx()
            ax6_r.plot(x_today, ohlc_curr["close"].values, color="#ffffff", linewidth=1.45, alpha=0.68, linestyle=":")
            ax6_r.set_ylabel("Nifty Spot", color="#94a3b8", fontsize=9.5)
            ax6_r.tick_params(axis="y", colors="#94a3b8", labelsize=8.5)
            ax6.legend(loc="upper left", ncol=3, frameon=True, facecolor="#0e0f14", edgecolor="#334155", fontsize=9, labelcolor="#cbd5e1")
            del st_df, st_aligned
        else:
            style_axis(ax6, "6. TOP 10 NIFTY HEAVYWEIGHT STOCKS — No Data", title_color="#facc15")

        ax6.axhline(0, color="#475569", linewidth=0.95)
        ax6.set_ylabel("Weighted Stock OI (%)", color="#facc15", fontsize=10)
        ax6.set_xlabel("Intraday 1-Minute Timeline (09:15 to 15:30 IST)", color="#cbd5e1", fontsize=10, labelpad=6)

        # =====================================================================
        # PAGE 4: TOP 10 HEAVYWEIGHT STOCKS (RANKS #1 TO #6: 1 2 / 3 4 / 5 6)
        # =====================================================================
        all_sorted_stocks = []
        if "error" not in stock_payload and stock_payload.get("stocks"):
            all_sorted_stocks = sorted(stock_payload["stocks"], key=lambda x: x["weight"], reverse=True)[:10]

        fig4 = plt.figure(figsize=(22, 15), facecolor=BG_COLOR)
        figs.append(fig4)
        gs4 = gridspec.GridSpec(3, 2, hspace=0.36, wspace=0.15, left=0.05, right=0.95, top=0.905, bottom=0.045)
        fig4.suptitle(
            f"{banner_prefix}  |  PAGE 6/7: TOP 10 HEAVYWEIGHT STOCKS — RANKS #1 TO #6 (Near-ATM ±5 Strikes)",
            color="#ffffff", fontsize=13.5, fontweight="bold", y=0.968
        )
        if all_sorted_stocks:
            st_times = stock_payload["times"]
            for idx_s, st in enumerate(all_sorted_stocks[:6]):
                ax_s = fig4.add_subplot(gs4[idx_s // 2, idx_s % 2])
                plot_stock_card_subplot(ax_s, st, idx_s + 1, st_times, base_grid_df, x_today, full_day_times, n_mins)

        # =====================================================================
        # PAGE 5: TOP 10 HEAVYWEIGHT STOCKS (RANKS #7 TO #10: 7 8 / 9 10 + SUMMARY)
        # =====================================================================
        fig5 = plt.figure(figsize=(22, 15), facecolor=BG_COLOR)
        figs.append(fig5)
        gs5 = gridspec.GridSpec(3, 2, height_ratios=[1.0, 1.0, 0.42], hspace=0.36, wspace=0.15, left=0.05, right=0.95, top=0.905, bottom=0.045)
        fig5.suptitle(
            f"{banner_prefix}  |  PAGE 7/7: TOP 10 HEAVYWEIGHT STOCKS — RANKS #7 TO #10 & SESSION BREADTH SUMMARY",
            color="#ffffff", fontsize=13.5, fontweight="bold", y=0.968
        )
        if len(all_sorted_stocks) > 6:
            st_times = stock_payload["times"]
            for idx_s, st in enumerate(all_sorted_stocks[6:10]):
                ax_s = fig5.add_subplot(gs5[idx_s // 2, idx_s % 2])
                plot_stock_card_subplot(ax_s, st, idx_s + 7, st_times, base_grid_df, x_today, full_day_times, n_mins)

        # Bottom Summary Box on Page 5
        ax_sum = fig5.add_subplot(gs5[2, :])
        ax_sum.set_facecolor(PANEL_BG)
        ax_sum.set_xticks([])
        ax_sum.set_yticks([])
        for sp in ax_sum.spines.values():
            sp.set_color("#3b82f6")
            sp.set_linewidth(1.2)

        bull_st = [s for s in all_sorted_stocks if s["pe_chg_lots"][-1] > s["ce_chg_lots"][-1] * 1.08]
        bear_st = [s for s in all_sorted_stocks if s["ce_chg_lots"][-1] > s["pe_chg_lots"][-1] * 1.08]
        neut_st = [s for s in all_sorted_stocks if s not in bull_st and s not in bear_st]
        bull_wt = sum(s["weight"] for s in bull_st)
        bear_wt = sum(s["weight"] for s in bear_st)
        neut_wt = sum(s["weight"] for s in neut_st)

        summary_text = (
            f"SESSION DIAGNOSTICS ({target_date})  |  REGIME: {regime_label} ({subtype})  |  "
            f"Body/Range: {task.get('body_pct', 0):.1f}%  |  Max Pullback: {task.get('max_pb_pct', 0):.1f}%  |  Midpoint Crosses: {task.get('mid_crosses', 0)}\n\n"
            f"PE HEAVY (Bullish Put Writing): {len(bull_st)} stocks ({bull_wt:.1f}% Wt)  ->  [{', '.join(s['symbol'] for s in bull_st) or 'None'}]\n"
            f"CE HEAVY (Bearish Call Writing): {len(bear_st)} stocks ({bear_wt:.1f}% Wt)  ->  [{', '.join(s['symbol'] for s in bear_st) or 'None'}]   |   "
            f"Neutral: {len(neut_st)} ({neut_wt:.1f}% Wt)"
        )
        ax_sum.text(0.015, 0.50, summary_text, transform=ax_sum.transAxes, color="#e2e8f0", fontsize=10.5, va="center", ha="left", family="monospace")

        os.makedirs(os.path.dirname(pdf_path), exist_ok=True)
        with PdfPages(pdf_path) as pdf:
            for f in figs:
                pdf.savefig(f, facecolor=BG_COLOR, bbox_inches="tight")

        # Strict RAM Cleanup
        for f in figs:
            f.clf()
            plt.close(f)
        plt.close("all")
        del figs, stock_payload, pivoted_ce, pivoted_pe, ohlc_prev, ohlc_curr, ohlc_next, atm_basket
        gc.collect()

        return True, target_date, pdf_path

    except Exception as e:
        for f in figs:
            try:
                f.clf()
                plt.close(f)
            except Exception:
                pass
        plt.close("all")
        gc.collect()
        return False, target_date, str(e)


def build_all_tasks(start_date: str = "2025-08-29") -> tuple[list, pd.DataFrame]:
    """
    Discovers all trading dates >= start_date, classifies each using day_regime_analysis rules,
    and assigns chronological sequence numbers 001..N inside each folder (oldest = 001).
    """
    ohlc_map = build_ohlc_map_from_csv("2025-08-25")
    db_dates = set(get_available_dates())

    all_sorted_dates = sorted([d for d in ohlc_map.keys() if d in db_dates])
    target_dates = [d for d in all_sorted_dates if d >= start_date]

    records = []
    for d in target_dates:
        idx_all = all_sorted_dates.index(d)
        prev_d = all_sorted_dates[idx_all - 1] if idx_all > 0 else None
        next_d = all_sorted_dates[idx_all + 1] if (idx_all + 1) < len(all_sorted_dates) else None

        ohlc_df = ohlc_map[d]
        reg = classify_day_regime_exact(ohlc_df)

        o = float(ohlc_df["open"].iloc[0])
        c = float(ohlc_df["close"].iloc[-1])
        h = float(ohlc_df["high"].max())
        l = float(ohlc_df["low"].min())

        records.append({
            "target_date": d,
            "prev_date": prev_d,
            "next_date": next_d,
            "folder_rel": reg["folder_rel"],
            "regime_label": reg["regime_label"],
            "subtype": reg["subtype"],
            "body_pct": reg["body_pct"],
            "max_pb_pct": reg["max_pb_pct"],
            "mid_crosses": reg["mid_crosses"],
            "open": round(o, 2),
            "high": round(h, 2),
            "low": round(l, 2),
            "close": round(c, 2),
            "range_pts": round(h - l, 1),
            "range_pct": round((h - l) / o * 100.0, 2) if o else 0.0,
            "net_pts": round(c - o, 1),
            "net_pct": round((c - o) / o * 100.0, 2) if o else 0.0,
        })

    del ohlc_map
    gc.collect()

    df_rec = pd.DataFrame(records)
    tasks = []

    for folder_rel, grp in df_rec.groupby("folder_rel", sort=False):
        grp_sorted = grp.sort_values("target_date").reset_index(drop=True)
        total_in_cat = len(grp_sorted)
        folder_abs = os.path.join(OUTPUT_ROOT, *folder_rel.split("/"))
        os.makedirs(folder_abs, exist_ok=True)

        for i, row in grp_sorted.iterrows():
            seq_num = i + 1
            fname = f"{seq_num:03d}_{row['target_date']}.pdf"
            pdf_path = os.path.join(folder_abs, fname)
            t_dict = row.to_dict()
            t_dict["seq_num"] = seq_num
            t_dict["total_in_cat"] = total_in_cat
            t_dict["pdf_filename"] = fname
            t_dict["pdf_path"] = pdf_path
            tasks.append(t_dict)

    tasks.sort(key=lambda x: x["target_date"])
    summary_df = pd.DataFrame(tasks)
    return tasks, summary_df


def run_batch_generation(start_date: str = "2025-08-29", workers: int = 6, clean_existing: bool = True):
    t0 = time.time()
    if clean_existing and os.path.isdir(OUTPUT_ROOT):
        shutil.rmtree(OUTPUT_ROOT, ignore_errors=True)
    os.makedirs(OUTPUT_ROOT, exist_ok=True)

    print(f"Building regime classification (day_regime_analysis rules) from {start_date}...")
    tasks, summary_df = build_all_tasks(start_date=start_date)
    summary_csv = os.path.join(OUTPUT_ROOT, "regime_classification_index.csv")
    summary_df.to_csv(summary_csv, index=False)

    print(f"Total trading days to generate: {len(tasks)}")
    print("Category breakdown:")
    print(summary_df.groupby(["folder_rel", "regime_label"]).size().to_string())
    print("-" * 70)

    done_count = 0
    ok_count = 0
    fail_list = []

    # maxtasksperchild=6 recycles worker processes frequently so RAM stays flat across all 276 5-page PDFs
    with mp.Pool(processes=workers, initializer=_init_worker, maxtasksperchild=6) as pool:
        for ok, d_str, info in pool.imap_unordered(render_single_day_pdf_task, tasks):
            done_count += 1
            if ok:
                ok_count += 1
            else:
                fail_list.append((d_str, info))
                print(f"  [ERROR] {d_str}: {info}", flush=True)

            if done_count % 15 == 0 or done_count == len(tasks):
                elapsed = time.time() - t0
                rate = done_count / elapsed if elapsed > 0 else 0
                rem = (len(tasks) - done_count) / rate if rate > 0 else 0
                print(
                    f"  Progress: {done_count:3d}/{len(tasks)} PDFs ({ok_count} OK, {len(fail_list)} Failed) | "
                    f"Elapsed: {elapsed:.1f}s | ETA: {rem:.1f}s",
                    flush=True
                )

    total_time = time.time() - t0
    print("=" * 70)
    print(f"COMPLETED ALL {ok_count}/{len(tasks)} 7-PAGE PDFs in {total_time:.1f}s!")
    print(f"Output Root: {OUTPUT_ROOT}")
    print(f"Master Index CSV: {summary_csv}")
    if fail_list:
        print("Failures:", fail_list)

    # Auto-sync newly generated batch PDFs to GitHub
    try:
        from git_sync import sync_pending_to_github
        sync_res = sync_pending_to_github(
            commit_message=f"Batch PDF generation ({ok_count} 7-page PDFs with Futures & IV from {start_date})",
            push_remote=True,
        )
        print(f"[GitHub Sync] {sync_res.get('message')} (synced: {sync_res.get('synced_count')}, queued: {sync_res.get('queued_count')})")
    except Exception as e:
        print(f"[GitHub Sync] Warning: {e}")


if __name__ == "__main__":
    mp.freeze_support()
    if len(sys.argv) > 1 and sys.argv[1] == "--test-one":
        tasks, _ = build_all_tasks("2025-08-29")
        sample_task = tasks[-2]
        print("Testing single 5-page PDF on:", sample_task["target_date"], "->", sample_task["pdf_path"])
        ok, d, info = render_single_day_pdf_task(sample_task)
        print("Result:", ok, d, info)
    else:
        run_batch_generation(start_date="2025-08-29", workers=6, clean_existing=True)
