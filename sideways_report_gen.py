"""
Master Aligned Chart & PDF Report Generator for Sideways / Trading Days

Combines 4 data sources into both:
1. A Single High-Resolution Master PNG (`reports/<date>_master_single.png`)
   - Top Row: 2-Day 1-Minute Nifty 50 Candlestick Chart (Yesterday -> Today) from Zerodha (`nifty_50_1min.csv`)
     showing Yesterday's High/Low/Close, Today's Gap Up/Down at 09:15, and Today's 1-minute price action.
   - Panel 2: Today's 1-Minute Nifty 50 Candlestick Chart aligned 1:1 on the 09:15-15:30 X-axis with the OI panels below.
   - Panel 3: Nifty Index Top-6 Strikes CE Change in OI (Lots) + Spot Price overlay (from `CE_PE_change_in_oi_gen`).
   - Panel 4: Nifty Index Top-6 Strikes PE Change in OI (Lots) + Spot Price overlay (shared strike color map).
   - Panel 5: Top 10 Heavyweight Stocks Combined Weighted CE vs PE Change in OI (from `stock_oi_to_index`).

2. A 2-Page High-Resolution PDF (`reports/<date>_aligned_report.pdf`)
   - Page 1: The Master Aligned 5-Panel Chart above.
   - Page 2: The Top 6 Heavyweight Stocks Side-by-Side Grid (`1 2 / 3 4 / 5 6`) with their Lot Size,
     Weightage %, Overall OI, Change in OI, PCR, and Call/Put Walls above each subplot.
"""

import os
import sys
import gc
from datetime import datetime
import numpy as np
import pandas as pd
import duckdb
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.gridspec as gridspec
import matplotlib.ticker as ticker
from matplotlib.patches import Rectangle
from matplotlib.backends.backend_pdf import PdfPages

# Add CE_PE_change_in_oi_gen to path to reuse its exact strike selection & color palette
CE_PE_GEN_DIR = r"C:\Users\rupa\Desktop\Algo python\1\11\Oi_Viewer\CE_PE_change_in_oi_gen"
if CE_PE_GEN_DIR not in sys.path:
    sys.path.insert(0, CE_PE_GEN_DIR)

from db_engine import fetch_option_chain_data, get_top_session_strikes_pivoted
from chart_plotter import build_strike_color_map, format_oi
from data_layer import compute_weighted_stock_oi, get_available_dates, NIFTY_WEIGHTAGES

ZERODHA_CSV_PATH = r"C:\Users\rupa\Desktop\Algo python\1\11\Zerodha\nifty_50_1min.csv"
INDEX_DB_DIR = r"D:\manoj\Trading\Gamma Blast\nifty_BN_sensex_db"
REPORTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "reports")
os.makedirs(REPORTS_DIR, exist_ok=True)

BG_COLOR = "#070709"
PANEL_BG = "#0e0f14"
GRID_COLOR = "#222430"
TEXT_COLOR = "#f8fafc"
SUBTEXT_COLOR = "#94a3b8"
BULL_COLOR = "#22c55e"   # Green for bullish candles
BEAR_COLOR = "#ef4444"   # Red for bearish candles


def load_zerodha_1min_df() -> pd.DataFrame:
    """Loads Zerodha 1-minute Nifty 50 OHLC candles and extracts date_str and time_min."""
    if not os.path.isfile(ZERODHA_CSV_PATH):
        return pd.DataFrame()
    df = pd.read_csv(ZERODHA_CSV_PATH)
    df["dt"] = pd.to_datetime(df["date"])
    df["date_str"] = df["dt"].dt.strftime("%Y-%m-%d")
    df["time_min"] = df["dt"].dt.strftime("%H:%M")
    df = df[(df["time_min"] >= "09:15") & (df["time_min"] <= "15:30")].copy()
    return df.sort_values("dt").reset_index(drop=True)


def get_previous_trading_date(target_date: str, z_df: pd.DataFrame) -> str:
    """Finds the immediately preceding valid trading date prior to target_date."""
    if z_df is not None and not z_df.empty:
        z_dates = sorted(z_df["date_str"].unique())
        prior = [d for d in z_dates if d < target_date]
        if prior:
            # Verify the prior date actually has more than 30 candles (skip holiday stubs)
            for cand in reversed(prior):
                if len(z_df[z_df["date_str"] == cand]) >= 50:
                    return cand

    all_db_dates = sorted(get_available_dates())
    prior_db = [d for d in all_db_dates if d < target_date]
    return prior_db[-1] if prior_db else target_date


def get_day_1min_ohlc(date_str: str, z_df: pd.DataFrame) -> pd.DataFrame:
    """
    Returns 1-minute OHLC DataFrame indexed by time_min ('09:15'..'15:30') for date_str.
    Uses Zerodha 1-min candles primarily, falling back to DuckDB spot_price if missing.
    """
    if z_df is not None and not z_df.empty:
        sub = z_df[z_df["date_str"] == date_str].copy()
        if len(sub) >= 30:
            sub = sub.drop_duplicates(subset=["time_min"], keep="last")
            return sub[["time_min", "open", "high", "low", "close"]].reset_index(drop=True)

    # Fallback: construct 1-min OHLC from DuckDB spot_price ticks
    db_path = os.path.join(INDEX_DB_DIR, f"{date_str}.duckdb")
    if os.path.isfile(db_path):
        conn = duckdb.connect(db_path, read_only=True)
        df = conn.execute(
            """
            SELECT substr(CAST(time AS VARCHAR), 1, 5) AS time_min,
                   FIRST(spot_price ORDER BY time) AS open,
                   MAX(spot_price) AS high,
                   MIN(spot_price) AS low,
                   LAST(spot_price ORDER BY time) AS close
            FROM option_chain
            WHERE UPPER(instrument) = 'NIFTY'
              AND time >= '09:15:00' AND time <= '15:30:00'
              AND spot_price > 0
            GROUP BY time_min
            ORDER BY time_min
            """
        ).df()
        conn.close()
        return df
    return pd.DataFrame(columns=["time_min", "open", "high", "low", "close"])


def draw_candlesticks(ax, ohlc_df: pd.DataFrame, x_positions: np.ndarray, width: float = 0.62):
    """Draws clean 1-minute OHLC candlesticks on a Matplotlib axis."""
    if ohlc_df.empty:
        return
    opens = ohlc_df["open"].values
    highs = ohlc_df["high"].values
    lows = ohlc_df["low"].values
    closes = ohlc_df["close"].values

    for x, o, h, l, c in zip(x_positions, opens, highs, lows, closes):
        if np.isnan(o) or np.isnan(c) or o <= 0 or c <= 0:
            continue
        color = BULL_COLOR if c >= o else BEAR_COLOR
        ax.plot([x, x], [l, h], color=color, linewidth=0.75, zorder=3)
        body_lo = min(o, c)
        body_h = max(abs(c - o), 0.8)
        rect = Rectangle(
            (x - width / 2.0, body_lo),
            width,
            body_h,
            facecolor=color,
            edgecolor=color,
            linewidth=0.5,
            zorder=4,
        )
        ax.add_patch(rect)


def style_axis(ax, title_text: str = None, title_color: str = TEXT_COLOR):
    ax.set_facecolor(PANEL_BG)
    ax.grid(True, color=GRID_COLOR, linestyle="--", linewidth=0.55, alpha=0.8, zorder=0)
    ax.tick_params(axis="x", colors="#cbd5e1", labelsize=8.5)
    ax.tick_params(axis="y", colors="#cbd5e1", labelsize=9)
    for spine in ax.spines.values():
        spine.set_color("#334155")
        spine.set_linewidth(0.9)
    if title_text:
        ax.set_title(title_text, color=title_color, fontsize=11, fontweight="bold", loc="left", pad=6)


def generate_day_aligned_report(target_date: str, z_df: pd.DataFrame = None) -> dict:
    """
    Generates both the Master Single-Image PNG and the 2-Page PDF for `target_date`.
    """
    if z_df is None:
        z_df = load_zerodha_1min_df()

    prev_date = get_previous_trading_date(target_date, z_df)
    ohlc_prev = get_day_1min_ohlc(prev_date, z_df)
    ohlc_curr = get_day_1min_ohlc(target_date, z_df)

    if ohlc_curr.empty:
        raise ValueError(f"No 1-minute Nifty data found for {target_date}")

    # 1. Fetch Nifty Index Top-6 Strike CE & PE Change in OI from CE_PE_change_in_oi_gen
    raw_nifty_df, expiry_str = fetch_option_chain_data("NIFTY", target_date)
    if raw_nifty_df is not None and not raw_nifty_df.empty:
        raw_nifty_df["time_min"] = raw_nifty_df["time"].astype(str).str.slice(0, 5)
        raw_nifty_df = raw_nifty_df[(raw_nifty_df["time_min"] >= "09:15") & (raw_nifty_df["time_min"] <= "15:30")].copy()
        # Use time_min for 1-minute alignment
        raw_nifty_min = raw_nifty_df.drop_duplicates(subset=["time_min", "strike"], keep="last").copy()
        raw_nifty_min["time"] = raw_nifty_min["time_min"]
        pivoted_ce, strikes_ce = get_top_session_strikes_pivoted(raw_nifty_min, option_type="CE", top_n=6)
        pivoted_pe, strikes_pe = get_top_session_strikes_pivoted(raw_nifty_min, option_type="PE", top_n=6)
        strike_color_map = build_strike_color_map(strikes_ce, strikes_pe)
    else:
        pivoted_ce, strikes_ce, pivoted_pe, strikes_pe, strike_color_map = None, [], None, [], {}

    # 2. Fetch Top 10 Heavyweight Stocks Combined Weighted CE vs PE from stock_oi_to_index
    top10_symbols = [x["symbol"] for x in NIFTY_WEIGHTAGES[:10]]
    stock_payload = compute_weighted_stock_oi(target_date, top10_symbols, strike_window=5)

    # Build canonical 1-minute time grid for Today ('09:15' .. '15:30')
    full_day_times = pd.date_range("09:15", "15:30", freq="1min").strftime("%H:%M").tolist()
    time_to_idx = {t: i for i, t in enumerate(full_day_times)}
    n_mins = len(full_day_times)

    # Align Today's 1-min OHLC to full_day_times
    ohlc_curr_aligned = pd.DataFrame({"time_min": full_day_times}).merge(ohlc_curr, on="time_min", how="left")
    ohlc_curr_aligned[["open", "high", "low", "close"]] = ohlc_curr_aligned[["open", "high", "low", "close"]].ffill().bfill()

    # Calculate Gap & Session Metrics
    prev_close = float(ohlc_prev["close"].iloc[-1]) if not ohlc_prev.empty else float(ohlc_curr_aligned["open"].iloc[0])
    prev_high = float(ohlc_prev["high"].max()) if not ohlc_prev.empty else 0.0
    prev_low = float(ohlc_prev["low"].min()) if not ohlc_prev.empty else 0.0

    today_open = float(ohlc_curr_aligned["open"].iloc[0])
    today_high = float(ohlc_curr_aligned["high"].max())
    today_low = float(ohlc_curr_aligned["low"].min())
    today_close = float(ohlc_curr_aligned["close"].iloc[-1])
    today_range = today_high - today_low
    today_range_pct = (today_range / today_open) * 100.0 if today_open else 0.0
    gap_pts = today_open - prev_close
    gap_pct = (gap_pts / prev_close) * 100.0 if prev_close else 0.0
    gap_type = "GAP UP" if gap_pts > 15 else ("GAP DOWN" if gap_pts < -15 else "FLAT OPEN")

    # =========================================================================
    # FIGURE 1: MASTER 5-PANEL ALIGNED CHART (Saved as PNG and Page 1 of PDF)
    # =========================================================================
    fig1 = plt.figure(figsize=(24, 20), facecolor=BG_COLOR)
    gs1 = gridspec.GridSpec(
        5, 1,
        height_ratios=[1.15, 1.15, 1.0, 1.0, 1.05],
        hspace=0.22,
        left=0.045, right=0.955, top=0.935, bottom=0.04
    )

    # Header Banner
    fig1.suptitle(
        f"NIFTY 50 & HEAVYWEIGHT STOCKS OI ALIGNMENT  |  Today: {target_date}  (Prev Day: {prev_date})  |  "
        f"{gap_type}: {gap_pts:+.1f} pts ({gap_pct:+.2f}%)  |  Today Range: {today_range:.1f} pts ({today_range_pct:.2f}%)",
        color="#ffffff", fontsize=14.5, fontweight="bold", y=0.975
    )

    # -------------------------------------------------------------------------
    # PANEL 1: 2-Day Continuous 1-Minute Nifty 50 Chart (Yesterday -> Today)
    # -------------------------------------------------------------------------
    ax_2day = fig1.add_subplot(gs1[0, 0])
    style_axis(
        ax_2day,
        f"1. TWO-DAY CONTEXT (1-Min Zerodha Candles): Yesterday ({prev_date})  ➔  Today ({target_date})  |  "
        f"Prev Close: {prev_close:.1f}  |  Today Open: {today_open:.1f} ({gap_type} {gap_pts:+.1f} pts)",
        title_color="#38bdf8"
    )

    ohlc_prev_aligned = pd.DataFrame({"time_min": full_day_times}).merge(ohlc_prev, on="time_min", how="left")
    ohlc_prev_aligned[["open", "high", "low", "close"]] = ohlc_prev_aligned[["open", "high", "low", "close"]].ffill().bfill()

    x_prev = np.arange(0, n_mins)
    x_curr_2d = np.arange(n_mins, 2 * n_mins)

    if not ohlc_prev.empty:
        draw_candlesticks(ax_2day, ohlc_prev_aligned, x_prev, width=0.65)
    draw_candlesticks(ax_2day, ohlc_curr_aligned, x_curr_2d, width=0.65)

    # Vertical session separator at Today 09:15
    ax_2day.axvline(n_mins - 0.5, color="#f59e0b", linestyle="-", linewidth=1.8, zorder=6)
    if prev_high > 0 and prev_low > 0:
        ax_2day.axhline(prev_high, color="#94a3b8", linestyle=":", linewidth=0.9, alpha=0.7, label=f"Prev High ({prev_high:.0f})")
        ax_2day.axhline(prev_low, color="#94a3b8", linestyle=":", linewidth=0.9, alpha=0.7, label=f"Prev Low ({prev_low:.0f})")
        ax_2day.axhline(prev_close, color="#f59e0b", linestyle="--", linewidth=1.0, alpha=0.85, label=f"Prev Close ({prev_close:.0f})")

    # Annotate Yesterday and Today blocks
    y_top_2d = ax_2day.get_ylim()[1]
    ax_2day.text(10, y_top_2d, f"◀ YESTERDAY ({prev_date}) | H:{prev_high:.0f} L:{prev_low:.0f} C:{prev_close:.0f}",
                 color="#cbd5e1", fontsize=9.5, fontweight="bold", va="top",
                 bbox=dict(boxstyle="round,pad=0.25", facecolor="#1e293b", edgecolor="#334155", alpha=0.85))
    ax_2day.text(n_mins + 10, y_top_2d, f"▶ TODAY ({target_date}) | {gap_type} ({gap_pts:+.1f} pts) | O:{today_open:.0f} H:{today_high:.0f} L:{today_low:.0f} C:{today_close:.0f}",
                 color="#fef08a", fontsize=9.5, fontweight="bold", va="top",
                 bbox=dict(boxstyle="round,pad=0.25", facecolor="#1e293b", edgecolor="#f59e0b", alpha=0.9))

    tick_pos_2d = list(range(0, n_mins, 30)) + list(range(n_mins, 2 * n_mins, 30))
    tick_lbl_2d = [f"Y-{full_day_times[i]}" for i in range(0, n_mins, 30)] + [full_day_times[i - n_mins] for i in range(n_mins, 2 * n_mins, 30)]
    ax_2day.set_xticks(tick_pos_2d)
    ax_2day.set_xticklabels(tick_lbl_2d)
    ax_2day.set_xlim(-2, 2 * n_mins + 2)
    ax_2day.set_ylabel("Nifty 50 (2-Day)", color="#cbd5e1", fontsize=10)
    ax_2day.legend(loc="lower left", ncol=4, frameon=True, facecolor="#0e0f14", edgecolor="#334155", fontsize=8.5, labelcolor="#cbd5e1")

    # -------------------------------------------------------------------------
    # PANELS 2, 3, 4, 5: Aligned 1:1 on Today's 1-Minute X-Axis (09:15..15:30)
    # -------------------------------------------------------------------------
    x_today = np.arange(0, n_mins)
    tick_step = 15  # Every 15 minutes vertical alignment gridline
    today_tick_idx = list(range(0, n_mins, tick_step))
    if (n_mins - 1) not in today_tick_idx:
        today_tick_idx.append(n_mins - 1)
    today_tick_labels = [full_day_times[i] for i in today_tick_idx]

    # PANEL 2: Today's 1-Minute Nifty 50 Candlestick Chart (Aligned directly above OI panels)
    ax_p2 = fig1.add_subplot(gs1[1, 0])
    style_axis(
        ax_p2,
        f"2. TODAY NIFTY 50 — 1-Minute Candlesticks ({target_date})  |  Open: {today_open:.1f}  High: {today_high:.1f}  Low: {today_low:.1f}  Close: {today_close:.1f}  (Net: {today_close - today_open:+.1f} pts)",
        title_color="#f8fafc"
    )
    draw_candlesticks(ax_p2, ohlc_curr_aligned, x_today, width=0.62)
    # Plot 20-period EMA on 1-min close for trend reference
    ema20 = ohlc_curr_aligned["close"].ewm(span=20, adjust=False).mean().values
    ax_p2.plot(x_today, ema20, color="#38bdf8", linewidth=1.3, alpha=0.85, label="20 EMA (1m)")
    if prev_close > 0:
        ax_p2.axhline(prev_close, color="#f59e0b", linestyle="--", linewidth=1.0, alpha=0.8, label=f"Prev Close ({prev_close:.0f})")
    ax_p2.set_xticks(today_tick_idx)
    ax_p2.set_xticklabels(today_tick_labels)
    ax_p2.set_xlim(-2, n_mins + 2)
    ax_p2.set_ylabel("Nifty 50 Spot", color="#cbd5e1", fontsize=10)
    ax_p2.legend(loc="upper left", ncol=4, frameon=True, facecolor="#0e0f14", edgecolor="#334155", fontsize=8.5, labelcolor="#cbd5e1")

    # PANEL 3: Nifty Index Top-6 Strikes CE Change in OI (Lots)
    ax_p3 = fig1.add_subplot(gs1[2, 0], sharex=ax_p2)
    style_axis(
        ax_p3,
        f"3. NIFTY INDEX — CE Change in OI (Top 6 Session Strikes in Lots)  |  Expiry: {expiry_str or 'Nearest'}",
        title_color="#4ade80"
    )
    if pivoted_ce is not None and not pivoted_ce.empty:
        ce_aligned = pd.DataFrame({"time": full_day_times}).merge(pivoted_ce, on="time", how="left").ffill().bfill().fillna(0)
        for stk in strikes_ce:
            if stk in ce_aligned.columns:
                c = strike_color_map.get(stk, "#22c55e")
                stk_lbl = f"{int(stk)} CE" if float(stk).is_integer() else f"{stk} CE"
                ax_p3.plot(x_today, ce_aligned[stk].values, color=c, linewidth=1.55, label=stk_lbl)
        ax_p3_r = ax_p3.twinx()
        ax_p3_r.plot(x_today, ohlc_curr_aligned["close"].values, color="#ffffff", linewidth=1.3, alpha=0.6, linestyle=":", label="Spot")
        ax_p3_r.set_ylabel("Spot", color="#94a3b8", fontsize=9)
        ax_p3_r.tick_params(axis="y", colors="#94a3b8", labelsize=8)
    ax_p3.axhline(0, color="#475569", linewidth=0.9, linestyle="-")
    ax_p3.yaxis.set_major_formatter(ticker.FuncFormatter(format_oi))
    ax_p3.set_ylabel("CE Chg OI (Lots)", color="#4ade80", fontsize=10)
    ax_p3.legend(loc="upper left", ncol=7, frameon=True, facecolor="#0e0f14", edgecolor="#334155", fontsize=8.5, labelcolor="#cbd5e1")

    # PANEL 4: Nifty Index Top-6 Strikes PE Change in OI (Lots)
    ax_p4 = fig1.add_subplot(gs1[3, 0], sharex=ax_p2)
    style_axis(
        ax_p4,
        f"4. NIFTY INDEX — PE Change in OI (Top 6 Session Strikes in Lots)  |  Expiry: {expiry_str or 'Nearest'}",
        title_color="#f87171"
    )
    if pivoted_pe is not None and not pivoted_pe.empty:
        pe_aligned = pd.DataFrame({"time": full_day_times}).merge(pivoted_pe, on="time", how="left").ffill().bfill().fillna(0)
        for stk in strikes_pe:
            if stk in pe_aligned.columns:
                c = strike_color_map.get(stk, "#ef4444")
                stk_lbl = f"{int(stk)} PE" if float(stk).is_integer() else f"{stk} PE"
                ax_p4.plot(x_today, pe_aligned[stk].values, color=c, linewidth=1.55, label=stk_lbl)
        ax_p4_r = ax_p4.twinx()
        ax_p4_r.plot(x_today, ohlc_curr_aligned["close"].values, color="#ffffff", linewidth=1.3, alpha=0.6, linestyle=":", label="Spot")
        ax_p4_r.set_ylabel("Spot", color="#94a3b8", fontsize=9)
        ax_p4_r.tick_params(axis="y", colors="#94a3b8", labelsize=8)
    ax_p4.axhline(0, color="#475569", linewidth=0.9, linestyle="-")
    ax_p4.yaxis.set_major_formatter(ticker.FuncFormatter(format_oi))
    ax_p4.set_ylabel("PE Chg OI (Lots)", color="#f87171", fontsize=10)
    ax_p4.legend(loc="upper left", ncol=7, frameon=True, facecolor="#0e0f14", edgecolor="#334155", fontsize=8.5, labelcolor="#cbd5e1")

    # PANEL 5: Top 10 Heavyweight Stocks Combined Weighted CE vs PE Change in OI
    ax_p5 = fig1.add_subplot(gs1[4, 0], sharex=ax_p2)
    if "error" not in stock_payload:
        st_times = stock_payload["times"]
        norm_blk = stock_payload["series"]["CHG_OI"]["NORM_WEIGHT"]
        lot_blk = stock_payload["series"]["CHG_OI"]["LOT_WEIGHT"]
        st_df = pd.DataFrame({
            "time_min": st_times,
            "ce_norm": norm_blk["ce"],
            "pe_norm": norm_blk["pe"],
            "ce_lot": lot_blk["ce"],
            "pe_lot": lot_blk["pe"],
        })
        st_aligned = pd.DataFrame({"time_min": full_day_times}).merge(st_df, on="time_min", how="left").ffill().bfill().fillna(0)

        ce_s = st_aligned["ce_norm"].values
        pe_s = st_aligned["pe_norm"].values

        last_ce = ce_s[-1]
        last_pe = pe_s[-1]
        dom_txt = "CE HEAVY (Bearish Call Writing)" if last_ce > last_pe * 1.05 else ("PE HEAVY (Bullish Put Writing)" if last_pe > last_ce * 1.05 else "BALANCED / SIDEWAYS FIGHT")

        style_axis(
            ax_p5,
            f"5. TOP 10 NIFTY HEAVYWEIGHT STOCKS ({stock_payload['total_weight_covered']}% Nifty Wt, Near-ATM ±5 Strikes) — "
            f"Combined CE: {last_ce:+.2f}%  vs  Combined PE: {last_pe:+.2f}%  [{dom_txt}]",
            title_color="#facc15"
        )

        ax_p5.plot(x_today, ce_s, color="#22c55e", linewidth=2.2, label=f"Combined Stock CE Chg ({last_ce:+.2f}%)")
        ax_p5.plot(x_today, pe_s, color="#ef4444", linewidth=2.2, label=f"Combined Stock PE Chg ({last_pe:+.2f}%)")
        ax_p5.fill_between(x_today, ce_s, pe_s, where=(ce_s >= pe_s), color="#22c55e", alpha=0.10, interpolate=True)
        ax_p5.fill_between(x_today, ce_s, pe_s, where=(pe_s > ce_s), color="#ef4444", alpha=0.10, interpolate=True)

        ax_p5_r = ax_p5.twinx()
        ax_p5_r.plot(x_today, ohlc_curr_aligned["close"].values, color="#ffffff", linewidth=1.3, alpha=0.65, linestyle=":", label="Nifty Spot")
        ax_p5_r.set_ylabel("Nifty Spot", color="#94a3b8", fontsize=9)
        ax_p5_r.tick_params(axis="y", colors="#94a3b8", labelsize=8)
    else:
        style_axis(ax_p5, "5. TOP 10 NIFTY HEAVYWEIGHT STOCKS — No Data", title_color="#facc15")

    ax_p5.axhline(0, color="#475569", linewidth=0.9, linestyle="-")
    ax_p5.set_ylabel("Weighted Stock OI (%)", color="#facc15", fontsize=10)
    ax_p5.set_xlabel("Intraday 1-Minute Timeline (09:15 to 15:30 IST)", color="#cbd5e1", fontsize=10, labelpad=8)
    ax_p5.legend(loc="upper left", ncol=4, frameon=True, facecolor="#0e0f14", edgecolor="#334155", fontsize=9, labelcolor="#cbd5e1")

    # Save Master Single-Page High-Res PNG
    png_path = os.path.join(REPORTS_DIR, f"{target_date}_master_single.png")
    fig1.savefig(png_path, dpi=135, facecolor=BG_COLOR, bbox_inches="tight")

    # =========================================================================
    # FIGURE 2: PAGE 2 OF PDF — TOP 6 HEAVYWEIGHT STOCKS SIDE-BY-SIDE (1 2 / 3 4 / 5 6)
    # =========================================================================
    fig2 = plt.figure(figsize=(24, 16), facecolor=BG_COLOR)
    gs2 = gridspec.GridSpec(3, 2, hspace=0.34, wspace=0.14, left=0.045, right=0.955, top=0.91, bottom=0.05)
    fig2.suptitle(
        f"TOP 6 NIFTY HEAVYWEIGHT STOCKS SIDE-BY-SIDE (1 2 / 3 4 / 5 6)  |  Date: {target_date}  |  Near-ATM ±5 Strikes (Change in OI Lots & Stock Spot)",
        color="#ffffff", fontsize=14.5, fontweight="bold", y=0.965
    )

    if "error" not in stock_payload and stock_payload.get("stocks"):
        st_times = stock_payload["times"]
        top6_stocks = sorted(stock_payload["stocks"], key=lambda x: x["weight"], reverse=True)[:6]
        for idx_s, st in enumerate(top6_stocks):
            r_i = idx_s // 2
            c_i = idx_s % 2
            ax_s = fig2.add_subplot(gs2[r_i, c_i])

            st_sub_df = pd.DataFrame({
                "time_min": st_times,
                "ce_chg": st["ce_chg_lots"],
                "pe_chg": st["pe_chg_lots"],
                "spot": st["spot"],
            })
            st_sub_aligned = pd.DataFrame({"time_min": full_day_times}).merge(st_sub_df, on="time_min", how="left").ffill().bfill().fillna(0)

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
                f"#{idx_s + 1} {st['symbol']} (Wt: {st['weight']:.2f}% | Lot: {st['lot_size']})  •  "
                f"Spot: ₹{sp_last:.1f} ({sp_pct:+.2f}%)  •  Walls C:{c_wall:.0f} / P:{p_wall:.0f}\n"
                f"Ov OI: CE {format_oi(ov_ce)} / PE {format_oi(ov_pe)} (PCR {pcr_ov:.2f})   |   "
                f"Chg OI: CE {chg_ce:+,d} L / PE {chg_pe:+,d} L"
            )
            style_axis(ax_s, hdr_title, title_color=dom_col)

            ax_s.plot(x_today, st_sub_aligned["ce_chg"].values, color="#22c55e", linewidth=1.8, label="CE Chg (Lots)")
            ax_s.plot(x_today, st_sub_aligned["pe_chg"].values, color="#ef4444", linewidth=1.8, label="PE Chg (Lots)")
            ax_s.axhline(0, color="#475569", linewidth=0.8)
            ax_s.yaxis.set_major_formatter(ticker.FuncFormatter(format_oi))
            ax_s.set_ylabel("Chg OI (Lots)", color="#cbd5e1", fontsize=9)

            ax_s_r = ax_s.twinx()
            ax_s_r.plot(x_today, st_sub_aligned["spot"].values, color="#ffffff", linewidth=1.2, linestyle=":", alpha=0.7, label="Spot")
            ax_s_r.set_ylabel("Spot (₹)", color="#94a3b8", fontsize=8.5)
            ax_s_r.tick_params(axis="y", colors="#94a3b8", labelsize=8)

            ax_s.set_xticks(list(range(0, n_mins, 30)))
            ax_s.set_xticklabels([full_day_times[i] for i in range(0, n_mins, 30)])
            ax_s.set_xlim(-2, n_mins + 2)
            ax_s.legend(loc="upper left", ncol=3, frameon=True, facecolor="#0e0f14", edgecolor="#334155", fontsize=8, labelcolor="#cbd5e1")

    grid_png_path = os.path.join(REPORTS_DIR, f"{target_date}_top6_stocks_grid.png")
    fig2.savefig(grid_png_path, dpi=130, facecolor=BG_COLOR, bbox_inches="tight")

    # Save 2-Page Combined PDF
    pdf_path = os.path.join(REPORTS_DIR, f"{target_date}_aligned_report.pdf")
    with PdfPages(pdf_path) as pdf:
        pdf.savefig(fig1, facecolor=BG_COLOR, bbox_inches="tight")
        pdf.savefig(fig2, facecolor=BG_COLOR, bbox_inches="tight")

    plt.close(fig1)
    plt.close(fig2)
    gc.collect()

    return {
        "target_date": target_date,
        "prev_date": prev_date,
        "master_png": png_path,
        "grid_png": grid_png_path,
        "pdf_path": pdf_path,
        "gap_type": gap_type,
        "gap_pts": round(gap_pts, 1),
        "range_pts": round(today_range, 1),
        "range_pct": round(today_range_pct, 2),
    }


if __name__ == "__main__":
    date_arg = sys.argv[1] if len(sys.argv) > 1 else "2026-11-26"
    print(f"Generating Master PNG & 2-Page PDF report for {date_arg}...")
    res = generate_day_aligned_report(date_arg)
    print("Generated successfully:", res)
