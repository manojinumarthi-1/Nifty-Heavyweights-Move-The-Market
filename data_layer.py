"""
Unified Data Layer for Nifty Weightage Stock OI Viewer (Port 8090)

Features:
- Connects to `D:\\manoj\\Trading\\Gamma Blast\\stocks_db` (DuckDB) for historical/post-market sessions
  and `D:\\manoj\\Trading\\Gamma Blast\\stocks_sqlite` (SQLite WAL mode) for live sessions (< 15:50:00).
- Connects to `D:\\manoj\\Trading\\Gamma Blast\\nifty_BN_sensex_db` and `nifty_BN_sensex_sqlite`
  to overlay Nifty 50 Spot Price on the combined chart.
- Evaluates Near-ATM strike filtering (±3, ±5, ±10 strikes around 09:15 stock spot, or All Strikes).
- Aligns asynchronous 2-minute stock option chain ticks onto a unified 1-minute intraday grid with forward-fill.
- Supports 4 combination methods:
  1. NORM_WEIGHT: Normalized by Stock Total OI * Nifty Weightage % (scale-invariant index points)
  2. LOT_WEIGHT:  (OI / LotSize) * Nifty Weightage %
  3. VAL_WEIGHT:  (OI * SpotPrice / 1e7 Cr) * Nifty Weightage %
  4. RAW_LOT:     Unweighted sum of Lots (OI / LotSize)
"""

import os
import sqlite3
import logging
from datetime import datetime
import duckdb
import pandas as pd
import numpy as np

STOCKS_DUCKDB_FOLDER = r"D:\manoj\Trading\Gamma Blast\stocks_db"
STOCKS_SQLITE_FOLDER = r"D:\manoj\Trading\Gamma Blast\stocks_sqlite"
INDEX_DUCKDB_FOLDER = r"D:\manoj\Trading\Gamma Blast\nifty_BN_sensex_db"
INDEX_SQLITE_FOLDER = r"D:\manoj\Trading\Gamma Blast\nifty_BN_sensex_sqlite"

logger = logging.getLogger("stock_oi_viewer.data_layer")

# Latest Nifty 50 Top 20 Heavyweights with Approximate Weightage (%) and F&O Lot Size
NIFTY_WEIGHTAGES = [
    {"symbol": "HDFCBANK",   "name": "HDFC Bank",             "weight": 11.90, "lot_size": 650,  "sector": "Financials"},
    {"symbol": "ICICIBANK",  "name": "ICICI Bank",            "weight": 8.45,  "lot_size": 700,  "sector": "Financials"},
    {"symbol": "RELIANCE",   "name": "Reliance Industries",   "weight": 8.25,  "lot_size": 500,  "sector": "Oil & Gas"},
    {"symbol": "INFY",       "name": "Infosys",               "weight": 5.30,  "lot_size": 400,  "sector": "IT"},
    {"symbol": "BHARTIARTL", "name": "Bharti Airtel",         "weight": 4.45,  "lot_size": 475,  "sector": "Telecom"},
    {"symbol": "LT",         "name": "Larsen & Toubro",       "weight": 4.10,  "lot_size": 175,  "sector": "Construction"},
    {"symbol": "ITC",        "name": "ITC Ltd",               "weight": 3.85,  "lot_size": 1725, "sector": "FMCG"},
    {"symbol": "TCS",        "name": "Tata Consultancy Svcs", "weight": 3.65,  "lot_size": 225,  "sector": "IT"},
    {"symbol": "SBIN",       "name": "State Bank of India",   "weight": 3.15,  "lot_size": 750,  "sector": "Financials"},
    {"symbol": "AXISBANK",   "name": "Axis Bank",             "weight": 3.00,  "lot_size": 625,  "sector": "Financials"},
    {"symbol": "KOTAKBANK",  "name": "Kotak Mahindra Bank",   "weight": 2.55,  "lot_size": 2000, "sector": "Financials"},
    {"symbol": "M&M",        "name": "Mahindra & Mahindra",   "weight": 2.40,  "lot_size": 200,  "sector": "Automobile"},
    {"symbol": "BAJFINANCE", "name": "Bajaj Finance",         "weight": 2.10,  "lot_size": 750,  "sector": "Financials"},
    {"symbol": "HINDUNILVR", "name": "Hindustan Unilever",    "weight": 2.00,  "lot_size": 300,  "sector": "FMCG"},
    {"symbol": "SUNPHARMA",  "name": "Sun Pharma",            "weight": 1.85,  "lot_size": 350,  "sector": "Healthcare"},
    {"symbol": "NTPC",       "name": "NTPC Ltd",              "weight": 1.65,  "lot_size": 1500, "sector": "Power"},
    {"symbol": "MARUTI",     "name": "Maruti Suzuki",         "weight": 1.50,  "lot_size": 50,   "sector": "Automobile"},
    {"symbol": "HCLTECH",    "name": "HCL Technologies",      "weight": 1.45,  "lot_size": 400,  "sector": "IT"},
    {"symbol": "ULTRACEMCO", "name": "UltraTech Cement",      "weight": 1.25,  "lot_size": 50,   "sector": "Cement"},
    {"symbol": "TITAN",      "name": "Titan Company",         "weight": 1.20,  "lot_size": 175,  "sector": "Consumer"},
]

WEIGHT_MAP = {item["symbol"]: item for item in NIFTY_WEIGHTAGES}


def get_weightage_metadata() -> dict:
    """Returns the structured list of Nifty 50 heavyweights and basket presets."""
    top5 = [x["symbol"] for x in NIFTY_WEIGHTAGES[:5]]
    top10 = [x["symbol"] for x in NIFTY_WEIGHTAGES[:10]]
    top15 = [x["symbol"] for x in NIFTY_WEIGHTAGES[:15]]
    top20 = [x["symbol"] for x in NIFTY_WEIGHTAGES[:20]]
    return {
        "stocks": NIFTY_WEIGHTAGES,
        "presets": {
            "TOP5":  {"label": f"Top 5 Heavyweights ({sum(x['weight'] for x in NIFTY_WEIGHTAGES[:5]):.1f}%)", "symbols": top5},
            "TOP10": {"label": f"Top 10 Heavyweights ({sum(x['weight'] for x in NIFTY_WEIGHTAGES[:10]):.1f}%)", "symbols": top10},
            "TOP15": {"label": f"Top 15 Heavyweights ({sum(x['weight'] for x in NIFTY_WEIGHTAGES[:15]):.1f}%)", "symbols": top15},
            "TOP20": {"label": f"Top 20 Heavyweights ({sum(x['weight'] for x in NIFTY_WEIGHTAGES[:20]):.1f}%)", "symbols": top20},
        }
    }


def is_market_live_period(date_str: str) -> bool:
    """Returns True if date_str is today and current time < 15:50:00."""
    if not date_str:
        return False
    now = datetime.now()
    today_str = now.strftime("%Y-%m-%d")
    if date_str.strip() != today_str:
        return False
    cutoff = now.replace(hour=15, minute=50, second=0, microsecond=0)
    return now < cutoff


def get_available_dates() -> list:
    """Lists all available YYYY-MM-DD dates across stocks_db and stocks_sqlite sorted newest first."""
    dates = set()
    for folder, exts in [(STOCKS_DUCKDB_FOLDER, (".duckdb", ".db")), (STOCKS_SQLITE_FOLDER, (".sqlite", ".db"))]:
        if os.path.isdir(folder):
            for fname in os.listdir(folder):
                for ext in exts:
                    if fname.endswith(ext):
                        d_str = fname[:-len(ext)]
                        if len(d_str) == 10 and d_str[4] == "-" and d_str[7] == "-":
                            dates.add(d_str)
    return sorted(dates, reverse=True)


def _get_db_file(folder: str, date_str: str, exts: tuple) -> str:
    if not date_str:
        return None
    for ext in exts:
        p = os.path.join(folder, f"{date_str}{ext}")
        if os.path.isfile(p):
            return p
    return None


def _get_sqlite_conn(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=10.0)
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


def get_available_expiries(date_str: str, symbol: str = "HDFCBANK") -> dict:
    """
    Unified expiry provider matching CE_PE_strike_Viewer (duckdb_layer.py / sqlite_layer.py):
    - During Live Session (< 15:50): ONLY uses SQLite WAL (`stocks_sqlite`) — never touches DuckDB during live market!
    - Historical / Post Market (>= 15:50): DuckDB (`stocks_db`) primary -> SQLite WAL (`stocks_sqlite`) fallback
    - Queries across top heavyweight instruments so early pre-market ticks are detected immediately even if a single stock hasn't ticked yet.
    """
    live = is_market_live_period(date_str)
    order = ["sqlite"] if live else ["duckdb", "sqlite"]
    top_syms = [x["symbol"].upper() for x in NIFTY_WEIGHTAGES[:5]]
    placeholders = ",".join(["?"] * len(top_syms))

    for backend in order:
        if backend == "duckdb":
            db_path = _get_db_file(STOCKS_DUCKDB_FOLDER, date_str, (".duckdb", ".db"))
            if not db_path:
                continue
            try:
                conn = duckdb.connect(db_path, read_only=True)
                rows = conn.execute(
                    f"SELECT DISTINCT expiry FROM option_chain WHERE UPPER(instrument) IN ({placeholders}) AND expiry IS NOT NULL AND expiry != '' ORDER BY expiry ASC",
                    top_syms
                ).fetchall()
                conn.close()
                expiries = [str(r[0]) for r in rows if r[0]]
                if expiries:
                    default_exp = next((e for e in expiries if e >= date_str), expiries[0])
                    return {"mode": "duckdb", "expiries": expiries, "default_expiry": default_exp}
            except Exception as e:
                logger.error(f"DuckDB expiry check failed on {date_str}: {e}")
        else:
            db_path = _get_db_file(STOCKS_SQLITE_FOLDER, date_str, (".sqlite", ".db"))
            if not db_path:
                continue
            try:
                conn = _get_sqlite_conn(db_path)
                df_exp = pd.read_sql_query(
                    f"SELECT DISTINCT expiry FROM option_chain WHERE instrument IN ({placeholders}) AND expiry IS NOT NULL AND expiry != '' ORDER BY expiry ASC",
                    conn, params=top_syms
                )
                conn.close()
                expiries = [str(x) for x in df_exp["expiry"].dropna().tolist() if str(x).strip()]
                if expiries:
                    default_exp = next((e for e in expiries if e >= date_str), expiries[0])
                    return {"mode": "sqlite", "expiries": expiries, "default_expiry": default_exp}
            except Exception as e:
                logger.error(f"SQLite expiry check failed on {date_str}: {e}")

    return {"mode": "none", "expiries": [], "default_expiry": None}


def _fetch_raw_stocks_df(date_str: str, symbols: list, expiry: str = None) -> tuple[pd.DataFrame, str]:
    """
    Unified option chain reader matching CE_PE_strike_Viewer routing:
    - Live Session (< 15:50): ONLY uses SQLite WAL (`stocks_sqlite`) — never opens DuckDB while live collector is running.
    - Historical / Post-Market (>= 15:50): DuckDB (`stocks_db`) primary -> SQLite WAL (`stocks_sqlite`) fallback
    - Two-step expiry fallback (`expiry >= date_str`, else `MIN(expiry)`) so multiple expiries never collide.
    """
    if not symbols:
        return pd.DataFrame(), "none"

    symbols_upper = [s.upper() for s in symbols]
    placeholders = ",".join(["?"] * len(symbols_upper))
    live = is_market_live_period(date_str)
    order = ["sqlite"] if live else ["duckdb", "sqlite"]

    for backend in order:
        if backend == "duckdb":
            db_path = _get_db_file(STOCKS_DUCKDB_FOLDER, date_str, (".duckdb", ".db"))
            if not db_path:
                continue
            try:
                conn = duckdb.connect(db_path, read_only=True)
                target_expiry = expiry
                if not target_expiry:
                    row = conn.execute(
                        f"SELECT MIN(expiry) FROM option_chain WHERE instrument IN ({placeholders}) AND expiry >= ?",
                        symbols_upper + [date_str]
                    ).fetchone()
                    target_expiry = row[0] if row and row[0] else None
                if not target_expiry:
                    row = conn.execute(
                        f"SELECT MIN(expiry) FROM option_chain WHERE instrument IN ({placeholders})",
                        symbols_upper
                    ).fetchone()
                    target_expiry = row[0] if row and row[0] else None

                query = f"""
                    SELECT time, UPPER(instrument) AS instrument, strike, spot_price,
                           CE_OI, CE_Prev_OI, PE_OI, PE_Prev_OI, CE_volume, PE_volume
                    FROM option_chain
                    WHERE instrument IN ({placeholders})
                      AND time >= '09:15:00'
                      AND time <= '15:50:00'
                """
                params = list(symbols_upper)
                if target_expiry:
                    query += " AND expiry = ?"
                    params.append(target_expiry)
                query += " ORDER BY time, instrument, strike"

                df = conn.execute(query, params).df()
                conn.close()
                if not df.empty:
                    return df, "duckdb"
            except Exception as e:
                logger.error(f"DuckDB stocks query error on {date_str}: {e}")
        else:
            db_path = _get_db_file(STOCKS_SQLITE_FOLDER, date_str, (".sqlite", ".db"))
            if not db_path:
                continue
            try:
                conn = _get_sqlite_conn(db_path)
                target_expiry = expiry
                if not target_expiry:
                    df_exp = pd.read_sql_query(
                        f"SELECT MIN(expiry) AS exp FROM option_chain WHERE instrument IN ({placeholders}) AND expiry >= ?",
                        conn, params=symbols_upper + [date_str]
                    )
                    target_expiry = df_exp["exp"].iloc[0] if not df_exp.empty and df_exp["exp"].iloc[0] else None
                if not target_expiry:
                    df_exp = pd.read_sql_query(
                        f"SELECT MIN(expiry) AS exp FROM option_chain WHERE instrument IN ({placeholders})",
                        conn, params=symbols_upper
                    )
                    target_expiry = df_exp["exp"].iloc[0] if not df_exp.empty and df_exp["exp"].iloc[0] else None

                query = f"""
                    SELECT time, UPPER(instrument) AS instrument, strike, spot_price,
                           CE_OI, CE_Prev_OI, PE_OI, PE_Prev_OI, CE_volume, PE_volume
                    FROM option_chain
                    WHERE instrument IN ({placeholders})
                      AND time >= '09:15:00'
                      AND time <= '15:50:00'
                """
                params = list(symbols_upper)
                if target_expiry:
                    query += " AND expiry = ?"
                    params.append(target_expiry)
                query += " ORDER BY time, instrument, strike"

                df = pd.read_sql_query(query, conn, params=params)
                conn.close()
                if not df.empty:
                    return df, "sqlite"
            except Exception as e:
                logger.error(f"SQLite stocks query error on {date_str}: {e}")

    return pd.DataFrame(), "none"


def _fetch_nifty_spot_series(date_str: str) -> pd.Series:
    """
    Fetches per-minute Nifty 50 spot_price matching CE_PE_strike_Viewer routing:
    - Live Session (today < 15:50): ONLY uses SQLite WAL (`nifty_BN_sensex_sqlite`) — never opens DuckDB during live market.
    - Historical / Post-Market: DuckDB (`nifty_BN_sensex_db`) primary -> SQLite WAL (`nifty_BN_sensex_sqlite`) fallback
    """
    live = is_market_live_period(date_str)
    order = ["sqlite"] if live else ["duckdb", "sqlite"]

    for backend in order:
        if backend == "duckdb":
            db_path = _get_db_file(INDEX_DUCKDB_FOLDER, date_str, (".duckdb", ".db"))
            if not db_path:
                continue
            try:
                conn = duckdb.connect(db_path, read_only=True)
                df = conn.execute(
                    """
                    SELECT substr(CAST(time AS VARCHAR), 1, 5) AS time_min, AVG(spot_price) AS spot_price
                    FROM option_chain
                    WHERE instrument = 'NIFTY'
                      AND time >= '09:15:00' AND time <= '15:50:00'
                      AND spot_price > 0
                    GROUP BY time_min
                    ORDER BY time_min
                    """
                ).df()
                conn.close()
                if not df.empty:
                    return df.set_index("time_min")["spot_price"]
            except Exception as e:
                logger.debug(f"DuckDB Nifty spot fetch failed on {date_str}: {e}")
        else:
            db_path = _get_db_file(INDEX_SQLITE_FOLDER, date_str, (".sqlite", ".db"))
            if not db_path:
                continue
            try:
                conn = _get_sqlite_conn(db_path)
                df = pd.read_sql_query(
                    """
                    SELECT substr(CAST(time AS VARCHAR), 1, 5) AS time_min, AVG(spot_price) AS spot_price
                    FROM option_chain
                    WHERE instrument = 'NIFTY'
                      AND time >= '09:15:00' AND time <= '15:50:00'
                      AND spot_price > 0
                    GROUP BY time_min
                    ORDER BY time_min
                    """,
                    conn
                )
                conn.close()
                if not df.empty:
                    return df.set_index("time_min")["spot_price"]
            except Exception as e:
                logger.debug(f"SQLite Nifty spot fetch failed on {date_str}: {e}")

    return pd.Series(dtype=float)


def compute_weighted_stock_oi(
    date_str: str,
    symbols: list,
    expiry: str = None,
    strike_window: int = 5,
    after: str = None
) -> dict:
    """
    Aggregates and aligns option chain data across the selected Nifty heavyweight stocks.

    Parameters:
        date_str (str): Date in YYYY-MM-DD format.
        symbols (list): List of stock ticker symbols (e.g. Top 10).
        expiry (str, optional): Target expiry string.
        strike_window (int): Number of strikes +/- around each stock's 09:15 ATM strike (0 = All strikes).
        after (str, optional): Last seen HH:MM timestamp for incremental polling (matching CE_PE_strike_Viewer).

    Returns:
        dict: Contains unified 1-minute timeseries for all combination modes & metrics,
              per-stock summary breakdown at every minute, and metadata.
    """
    raw_df, mode = _fetch_raw_stocks_df(date_str, symbols, expiry=expiry)
    if raw_df.empty:
        return {"error": f"No stock option chain data found for {date_str}", "mode": mode}

    raw_df["time_min"] = raw_df["time"].astype(str).str.slice(0, 5)
    raw_df = raw_df[raw_df["time_min"] >= "09:15"].copy()
    if raw_df.empty:
        return {"error": f"No regular market session (>= 09:15) data for {date_str}", "mode": mode}

    if after and str(raw_df["time_min"].max()) <= str(after)[:5]:
        return {
            "mode": mode,
            "date": date_str,
            "strike_window": strike_window,
            "total_weight_covered": 0,
            "active_stocks_count": 0,
            "times": [],
            "nifty_spot": [],
            "series": {},
            "stocks": [],
            "no_new_data": True,
        }

    # Deduplicate (instrument, time_min, strike) keeping the last tick within that minute
    raw_df = raw_df.drop_duplicates(subset=["instrument", "time_min", "strike"], keep="last")

    # Determine per-stock 09:15 open spot price & filtered Near-ATM strikes
    filtered_chunks = []
    stock_open_info = {}

    for sym, grp in raw_df.groupby("instrument"):
        valid_spots = grp["spot_price"].replace(0, np.nan).dropna()
        open_spot = float(valid_spots.iloc[0]) if not valid_spots.empty else 0.0
        all_strikes = np.sort(grp["strike"].unique())

        if len(all_strikes) > 0 and open_spot > 0:
            atm_idx = int(np.argmin(np.abs(all_strikes - open_spot)))
            atm_strike = float(all_strikes[atm_idx])
            if strike_window and strike_window > 0:
                lo_idx = max(0, atm_idx - strike_window)
                hi_idx = min(len(all_strikes), atm_idx + strike_window + 1)
                allowed_strikes = set(all_strikes[lo_idx:hi_idx])
                sub = grp[grp["strike"].isin(allowed_strikes)].copy()
            else:
                allowed_strikes = set(all_strikes)
                sub = grp.copy()
        else:
            atm_strike = 0.0
            allowed_strikes = set(all_strikes)
            sub = grp.copy()

        stock_open_info[sym] = {
            "open_spot": open_spot,
            "atm_strike": atm_strike,
            "num_strikes": len(allowed_strikes),
            "min_strike": float(min(allowed_strikes)) if allowed_strikes else 0.0,
            "max_strike": float(max(allowed_strikes)) if allowed_strikes else 0.0,
        }
        filtered_chunks.append(sub)

    df_filt = pd.concat(filtered_chunks, ignore_index=True)
    df_filt["ce_chg_strike"] = df_filt["CE_OI"].fillna(0) - df_filt["CE_Prev_OI"].fillna(0)
    df_filt["pe_chg_strike"] = df_filt["PE_OI"].fillna(0) - df_filt["PE_Prev_OI"].fillna(0)

    # Extract #1 Call Wall and #1 Put Wall strike per (instrument, time_min) for Overall OI and Change in OI
    idx_ce_ov = df_filt.groupby(["instrument", "time_min"])["CE_OI"].idxmax()
    idx_pe_ov = df_filt.groupby(["instrument", "time_min"])["PE_OI"].idxmax()
    idx_ce_ch = df_filt.groupby(["instrument", "time_min"])["ce_chg_strike"].idxmax()
    idx_pe_ch = df_filt.groupby(["instrument", "time_min"])["pe_chg_strike"].idxmax()

    ce_ov_walls = df_filt.loc[idx_ce_ov, ["instrument", "time_min", "strike"]].rename(columns={"strike": "ce_wall_ov"})
    pe_ov_walls = df_filt.loc[idx_pe_ov, ["instrument", "time_min", "strike"]].rename(columns={"strike": "pe_wall_ov"})
    ce_ch_walls = df_filt.loc[idx_ce_ch, ["instrument", "time_min", "strike"]].rename(columns={"strike": "ce_wall_chg"})
    pe_ch_walls = df_filt.loc[idx_pe_ch, ["instrument", "time_min", "strike"]].rename(columns={"strike": "pe_wall_chg"})

    # Aggregate across strikes per (instrument, time_min)
    grouped = df_filt.groupby(["instrument", "time_min"], as_index=False).agg(
        spot_price=("spot_price", "last"),
        ce_oi=("CE_OI", "sum"),
        ce_prev_oi=("CE_Prev_OI", "sum"),
        pe_oi=("PE_OI", "sum"),
        pe_prev_oi=("PE_Prev_OI", "sum"),
        ce_vol=("CE_volume", "sum"),
        pe_vol=("PE_volume", "sum"),
    )
    for w_df in (ce_ov_walls, pe_ov_walls, ce_ch_walls, pe_ch_walls):
        grouped = grouped.merge(w_df, on=["instrument", "time_min"], how="left")

    # Build a unified 1-minute time grid covering all observed minutes across stocks & Nifty spot
    nifty_spot_s = _fetch_nifty_spot_series(date_str)
    all_times = sorted(set(grouped["time_min"].unique()).union(set(nifty_spot_s.index)))
    if not all_times:
        return {"error": "No timestamps found", "mode": mode}

    time_index = pd.Index(all_times, name="time_min")

    # Align Nifty spot onto the unified time grid
    if not nifty_spot_s.empty:
        nifty_aligned = nifty_spot_s.reindex(time_index).replace(0, np.nan).ffill().bfill().fillna(0.0)
    else:
        nifty_aligned = pd.Series(0.0, index=time_index)

    # Normalize weights across the active stocks that actually exist in the DB
    present_symbols = [s for s in [x.upper() for x in symbols] if s in grouped["instrument"].unique()]
    total_raw_weight = sum(WEIGHT_MAP.get(s, {"weight": 1.0})["weight"] for s in present_symbols) or 1.0

    # Prepare per-stock aligned DataFrames
    per_stock_aligned = {}
    align_cols = [
        "spot_price", "ce_oi", "ce_prev_oi", "pe_oi", "pe_prev_oi",
        "ce_vol", "pe_vol", "ce_wall_ov", "pe_wall_ov", "ce_wall_chg", "pe_wall_chg"
    ]
    for sym in present_symbols:
        s_df = grouped[grouped["instrument"] == sym].set_index("time_min").reindex(time_index)
        s_df[align_cols] = (
            s_df[align_cols]
            .replace(0, np.nan)
            .ffill()
            .bfill()
            .fillna(0.0)
        )
        # Metrics per stock (in raw shares)
        s_df["ce_chg"] = s_df["ce_oi"] - s_df["ce_prev_oi"]
        s_df["pe_chg"] = s_df["pe_oi"] - s_df["pe_prev_oi"]

        first_ce = float(s_df["ce_oi"].iloc[0]) if len(s_df) > 0 else 0.0
        first_pe = float(s_df["pe_oi"].iloc[0]) if len(s_df) > 0 else 0.0
        s_df["ce_intra"] = s_df["ce_oi"] - first_ce
        s_df["pe_intra"] = s_df["pe_oi"] - first_pe

        per_stock_aligned[sym] = s_df

    # Compute combined CE and PE lines across all 3 metrics and 4 weighting methods
    # Metrics:
    #   'CHG_OI'   : CE_OI - CE_Prev_OI  vs  PE_OI - PE_Prev_OI
    #   'TOT_OI'   : CE_OI               vs  PE_OI
    #   'INTRA_OI' : CE_OI(t) - CE_OI(0) vs  PE_OI(t) - PE_OI(0)
    # Weighting methods:
    #   'NORM_WEIGHT': (Metric / Stock_Total_Baseline_OI) * 100 * Weight%  (Weighted % OI expansion points)
    #   'LOT_WEIGHT' : (Metric / LotSize) * (Weight% / TotalWeight%)       (Weighted Lots)
    #   'VAL_WEIGHT' : (Metric * Spot / 1e7) * (Weight% / TotalWeight%)    (Weighted ₹ Cr Notional)
    #   'RAW_LOT'    : Sum(Metric / LotSize)                               (Total Unweighted Lots)

    series_data = {}
    for metric_key, (ce_col, pe_col) in [
        ("CHG_OI", ("ce_chg", "pe_chg")),
        ("TOT_OI", ("ce_oi", "pe_oi")),
        ("INTRA_OI", ("ce_intra", "pe_intra")),
    ]:
        series_data[metric_key] = {}
        for method_key in ["NORM_WEIGHT", "LOT_WEIGHT", "VAL_WEIGHT", "RAW_LOT"]:
            comb_ce = np.zeros(len(time_index), dtype=float)
            comb_pe = np.zeros(len(time_index), dtype=float)

            for sym in present_symbols:
                s_df = per_stock_aligned[sym]
                meta = WEIGHT_MAP.get(sym, {"weight": 1.0, "lot_size": 1})
                w = float(meta["weight"])
                w_norm = w / total_raw_weight
                lot = float(meta["lot_size"]) or 1.0

                ce_vals = s_df[ce_col].values
                pe_vals = s_df[pe_col].values

                if method_key == "NORM_WEIGHT":
                    # Normalize by the stock's total baseline pool (CE_Prev_OI + PE_Prev_OI, fallback to CE_OI + PE_OI)
                    base_pool = (s_df["ce_prev_oi"].values + s_df["pe_prev_oi"].values) / 2.0
                    fallback_pool = (s_df["ce_oi"].values + s_df["pe_oi"].values) / 2.0
                    denom = np.where(base_pool > 0, base_pool, np.where(fallback_pool > 0, fallback_pool, 1.0))
                    # Percentage change of the stock's option pool multiplied by its Nifty weightage %
                    comb_ce += (ce_vals / denom) * 100.0 * w_norm
                    comb_pe += (pe_vals / denom) * 100.0 * w_norm
                elif method_key == "LOT_WEIGHT":
                    comb_ce += (ce_vals / lot) * w_norm
                    comb_pe += (pe_vals / lot) * w_norm
                elif method_key == "VAL_WEIGHT":
                    spots = s_df["spot_price"].values
                    comb_ce += ((ce_vals * spots) / 1e7) * w_norm
                    comb_pe += ((pe_vals * spots) / 1e7) * w_norm
                elif method_key == "RAW_LOT":
                    comb_ce += (ce_vals / lot)
                    comb_pe += (pe_vals / lot)

            series_data[metric_key][method_key] = {
                "ce": np.round(comb_ce, 2).tolist(),
                "pe": np.round(comb_pe, 2).tolist(),
                "net": np.round(comb_pe - comb_ce, 2).tolist(),  # PE - CE (Bullish support minus Bearish resistance)
                "pcr": np.round(np.where(comb_ce != 0, comb_pe / np.where(comb_ce == 0, 1, comb_ce), 0.0), 3).tolist(),
            }

    # Build per-stock time-indexed arrays for instant client-side table updates on Backtest slider drag
    stock_breakdown = []
    for sym in present_symbols:
        s_df = per_stock_aligned[sym]
        meta = WEIGHT_MAP.get(sym, {"symbol": sym, "name": sym, "weight": 1.0, "lot_size": 1, "sector": "Other"})
        lot = float(meta["lot_size"]) or 1.0
        w = float(meta["weight"])
        w_norm = w / total_raw_weight
        open_info = stock_open_info.get(sym, {})

        base_pool = (s_df["ce_prev_oi"].values + s_df["pe_prev_oi"].values) / 2.0
        fallback_pool = (s_df["ce_oi"].values + s_df["pe_oi"].values) / 2.0
        denom = np.where(base_pool > 0, base_pool, np.where(fallback_pool > 0, fallback_pool, 1.0))

        stock_breakdown.append({
            "symbol": sym,
            "name": meta["name"],
            "sector": meta["sector"],
            "weight": w,
            "norm_weight_pct": round(w_norm * 100.0, 2),
            "lot_size": int(lot),
            "open_spot": round(open_info.get("open_spot", 0.0), 2),
            "atm_strike": open_info.get("atm_strike", 0.0),
            "num_strikes": open_info.get("num_strikes", 0),
            "strike_range": f"{int(open_info.get('min_strike', 0))} - {int(open_info.get('max_strike', 0))}",
            "spot": np.round(s_df["spot_price"].values, 2).tolist(),
            "ce_chg_lots": np.round(s_df["ce_chg"].values / lot, 0).astype(int).tolist(),
            "pe_chg_lots": np.round(s_df["pe_chg"].values / lot, 0).astype(int).tolist(),
            "ce_oi_lots": np.round(s_df["ce_oi"].values / lot, 0).astype(int).tolist(),
            "pe_oi_lots": np.round(s_df["pe_oi"].values / lot, 0).astype(int).tolist(),
            "ce_intra_lots": np.round(s_df["ce_intra"].values / lot, 0).astype(int).tolist(),
            "pe_intra_lots": np.round(s_df["pe_intra"].values / lot, 0).astype(int).tolist(),
            "ce_norm_contrib": np.round((s_df["ce_chg"].values / denom) * 100.0 * w_norm, 2).tolist(),
            "pe_norm_contrib": np.round((s_df["pe_chg"].values / denom) * 100.0 * w_norm, 2).tolist(),
            "ce_oi_norm": np.round((s_df["ce_oi"].values / denom) * 100.0 * w_norm, 2).tolist(),
            "pe_oi_norm": np.round((s_df["pe_oi"].values / denom) * 100.0 * w_norm, 2).tolist(),
            "ce_intra_norm": np.round((s_df["ce_intra"].values / denom) * 100.0 * w_norm, 2).tolist(),
            "pe_intra_norm": np.round((s_df["pe_intra"].values / denom) * 100.0 * w_norm, 2).tolist(),
            "ce_wall_ov": np.round(s_df["ce_wall_ov"].values, 1).tolist(),
            "pe_wall_ov": np.round(s_df["pe_wall_ov"].values, 1).tolist(),
            "ce_wall_chg": np.round(s_df["ce_wall_chg"].values, 1).tolist(),
            "pe_wall_chg": np.round(s_df["pe_wall_chg"].values, 1).tolist(),
        })

    return {
        "mode": mode,
        "date": date_str,
        "strike_window": strike_window,
        "total_weight_covered": round(sum(WEIGHT_MAP.get(s, {"weight": 0})["weight"] for s in present_symbols), 2),
        "active_stocks_count": len(present_symbols),
        "times": list(time_index),
        "nifty_spot": np.round(nifty_aligned.values, 2).tolist(),
        "series": series_data,
        "stocks": stock_breakdown,
    }
