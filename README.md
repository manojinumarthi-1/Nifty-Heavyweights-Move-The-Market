# Nifty Heavyweights Move The Market

> **Institutional Multi-Regime Backtesting PDF Archive & Live Option Chain OI Viewer (Port 8091)**  
> Tracking **Who Actually Moves Nifty 50** — comparing **Nifty Index Option Chain OI (Top Strikes & ATM Basket)** side-by-side against **Top 10 Nifty 50 Heavyweight Stocks Combined & Individual OI** across every trading day since `2025-08-29`.

---

## Core Market Thesis

Nifty 50 is a free-float market-cap weighted index where the **Top 10 Heavyweight Stocks account for ~56.1% of the entire index**.

During intraday sessions, Nifty Index options alone can sometimes show **trap moves** or **delayed breakouts**. By plotting **Nifty Index ATM Basket OI** directly above **Top 10 Heavyweight Stocks Combined Weighted OI** on the exact same `09:15–15:30` 1-minute timeline, you can visually identify:

1. **True Institutional Trends**: Both Nifty Index ATM Basket OI and Top-10 Heavyweights cross and trend cleanly in the same direction.
2. **Sideways / Chop Traps**: Nifty Index Combined `(CE + PE)` rises steadily (straddle writing), while the Top-3 Mega-Heavyweights (`HDFCBANK`, `ICICIBANK`, `RELIANCE`) pull in opposite directions and cancel each other out.
3. **Early Reversal Divergences**: Heavyweight stocks flip from PE-heavy to CE-heavy (or vice versa) *before* Nifty Spot breaks its `45 EMA` / `105 EMA`.

---

## Top 10 Nifty 50 Heavyweights Tracked (~56.1% of Index)

| Rank | Symbol | Company | Approx. Nifty Wt % | F&O Lot Size | Sector |
| :---: | :--- | :--- | :---: | :---: | :--- |
| **#1** | `HDFCBANK` | HDFC Bank | **11.90%** | 650 | Financials |
| **#2** | `ICICIBANK` | ICICI Bank | **8.45%** | 700 | Financials |
| **#3** | `RELIANCE` | Reliance Industries | **8.25%** | 500 | Oil & Gas |
| **#4** | `INFY` | Infosys | **5.30%** | 400 | IT |
| **#5** | `BHARTIARTL` | Bharti Airtel | **4.45%** | 475 | Telecom |
| **#6** | `LT` | Larsen & Toubro | **4.10%** | 175 | Construction |
| **#7** | `ITC` | ITC Ltd | **3.85%** | 1,725 | FMCG |
| **#8** | `TCS` | Tata Consultancy Services | **3.65%** | 225 | IT |
| **#9** | `SBIN` | State Bank of India | **3.15%** | 750 | Financials |
| **#10** | `AXISBANK` | Axis Bank | **3.00%** | 625 | Financials |

*(Ranks #11–#20 are also available inside the Live Viewer on port `8091` for Top 15 / Top 20 / Custom baskets.)*

---

## How to Read Every 7-Page PDF Report (`reports_pdf/`)

Every trading day is compiled into a **high-resolution, dark-themed 7-Page PDF** where all intraday panels align cleanly across the session:

### Page 1 — Nifty 50 Price Structure (Charts 1 & 2)
* **Chart 1 (Top): 3-Day 1-Minute Context (`Yesterday ➔ Current Day ➔ Next Working Day`)**
  * Shows how **Yesterday** closed (with horizontal lines for `Yest High`, `Yest Low`, `Yest Close`), whether **Current Day** opened `GAP UP` / `GAP DOWN` / `FLAT`, and how **Next Working Day** gapped and resolved Current Day's OI positioning.
  * *Note*: Whenever a new trading day arrives, the daily updater automatically refreshes the previous day's PDF so its `Next Working Day` section is populated.
* **Chart 2 (Bottom): Current Day 1-Minute Nifty Candlesticks + EMAs**
  * **Green Line**: `45 EMA (1m)` (warmed up continuously from the previous session so it is accurate at `09:15`).
  * **Red Line**: `105 EMA (1m)` (trend filter).
  * **Amber Dashed Line**: Previous Day's Close.

### Page 2 — Nifty Futures 1-Minute OrderFlow, VWAP & Volume Chart
* Full-page **1-Minute Nifty Futures chart** captured from **GoCharting Pro** (automatically switching to the active monthly Futures contract for every historical & live date).
* Shows **Previous Afternoon (`~14:30–15:30`) ➔ Full Current Day (`09:15–15:30 IST`)** with VWAP, EMAs, OrderFlow absorption/imbalance markers, and 1-minute Futures volume bars.

### Page 3 — Nifty Index Strike-Level Battlefield (Charts 3 & 4)
* **Chart 3 (Top): Nifty Index — CE Change in OI (Top 6 Session Strikes in Lots)**
  * Plots the 6 most active Call strikes of the day (ranked by 95th percentile of `|Change in OI|`). Rising Call OI generally represents **Call Writing (Overhead Resistance)**; falling Call OI represents **Call Unwinding (Short Covering)**.
* **Chart 4 (Bottom): Nifty Index — PE Change in OI (Top 6 Session Strikes in Lots)**
  * Plots the 6 most active Put strikes using the **exact same color for shared strikes** as Chart 3. Rising Put OI represents **Put Writing (Support)**; falling Put OI represents **Put Unwinding**.
  * White dotted line on the right Y-axis is **Nifty Spot Price**.

### Page 4 — NIFTY Dynamic ATM Implied Volatility (IV) Trends (`09:15–15:00 IST`)
* Full-page **minute-by-minute Dynamic ATM IV chart** tracking the rolling ATM strike (`round(Spot / 50) * 50`) using intelligent weekly expiry switching (**Days 1–3**: Current Week Expiry; **Day 4+ / Expiry**: Next Week Expiry).
* **Trimmed strictly to `09:15–15:00 IST`** across all PDFs so late-session expiry IV blowups (100%–200%) never squash the Y-axis.
* **Purple Line**: Combined ATM IV `(CE + PE) / 2` | **Blue Line**: ATM Call IV | **Orange Line**: ATM Put IV | **White Line**: Nifty Spot Price (Right Y-Axis), plus a top metrics banner with `O / H / L / C` Combined IV and `Skew (PE − CE)`.

### Page 5 — Index ATM Basket OI vs. Top 10 Heavyweight Stocks Combined OI (Charts 5 & 6)
* **Chart 5 (Top): Nifty Index — ATM Basket OI (`09:15 Fixed ATM ± 3 Strikes = 7 Strikes`)**
  * **Green Solid Line**: Sum of CE Change in OI (Lots) across the 7 near-ATM strikes.
  * **Red Solid Line**: Sum of PE Change in OI (Lots) across the 7 near-ATM strikes.
  * **Orange Dashed Line**: **Combined `(CE + PE)`** — when this climbs steadily while Green and Red stay close, option sellers are pinning a **Sideways / Straddle** range.
  * **Shaded Area**: Green fill when `CE > PE` (Bearish Call-writing dominance); Red fill when `PE > CE` (Bullish Put-writing dominance).
* **Chart 6 (Bottom): Top 10 Nifty Heavyweight Stocks — Combined Weighted CE vs PE (%)**
  * Aggregates each heavyweight stock's Near-ATM (`±5 strikes`) CE and PE Change in OI, normalized by each stock's baseline option pool and weighted by its **Nifty 50 weightage %** (so high-priced stocks like `LT` and low-priced stocks like `ITC` contribute proportionally to their true index impact).
  * **Green Solid Line**: Combined Weighted Stock CE Change (%).
  * **Red Solid Line**: Combined Weighted Stock PE Change (%).
  * **How to use Page 5**: Scan straight down from Chart 5 to Chart 6 at any minute `t` to see whether **Index Writers** and **Heavyweight Stock Players** agree or diverge!

### Page 6 & Page 7 — Individual Top 10 Heavyweight Stocks (`1 2 / 3 4 / 5 6` & `7 8 / 9 10`)
* **Page 6**: Stocks **#1 to #6** (`HDFCBANK`, `ICICIBANK`, `RELIANCE`, `INFY`, `BHARTIARTL`, `LT`).
* **Page 7**: Stocks **#7 to #10** (`ITC`, `TCS`, `SBIN`, `AXISBANK`) + **Session Diagnostics & Heavyweight Breadth Summary Box**.
* **Above Every Stock Chart (2-Row Header)**:
  * `#Rank`, `Symbol`, `Nifty Wt %`, `Lot Size`, `Close Spot (% Chg from Open)`, `#1 Call Wall (C:)` & `#1 Put Wall (P:)`.
  * `Ov OI` (Overall CE / PE Lots + PCR) and `Chg OI` (Intraday CE / PE Change in Lots).
  * Header title color dynamically turns **Green** if CE-heavy (Bearish Call Writing), **Red** if PE-heavy (Bullish Put Writing), or **White** if Balanced.

---

## Folder Organization & Regime Classification Rules

All PDFs in `reports_pdf/` are organized by market regime and numbered chronologically (**`001_<oldest_date>.pdf`** to **`<last>_<latest_date>.pdf`**) for effortless sorting:

| Folder | Classification Rules (5-Min Resampled Intraday Structure) |
| :--- | :--- |
| `reports_pdf/Trend_Days/Bullish/` | Range `>= 160 pts`, `|Close-Open|/Range >= 62%`, Opening dip `<= 25%`, Max pullback `<= 42%` (Low early ➔ High late) |
| `reports_pdf/Trend_Days/Bearish/` | Range `>= 160 pts`, `|Close-Open|/Range >= 62%`, Opening spike `<= 25%`, Max bounce `<= 42%` (High early ➔ Low late) |
| `reports_pdf/Reversals/Bullish_to_Bearish/` | Range `>= 150 pts`, Leg-1 Rally from Open `>= 75 pts`, Leg-2 Drop `>= 110 pts` (`>= 70%` retrace), Close retains `>= 55%` of drop |
| `reports_pdf/Reversals/Bearish_to_Bullish/` | Range `>= 150 pts`, Leg-1 Drop from Open `>= 75 pts`, Leg-2 Rally `>= 110 pts` (`>= 70%` retrace), Close retains `>= 55%` of rally |
| `reports_pdf/Sideways_Days/` | Tight (`Range <= 165 pts`, `Body/Range <= 45%`) **OR** Choppy (`Range <= 260 pts`, `Body/Range <= 28%`, Path Efficiency `<= 12%`, Midpoint Crosses `>= 4`) |
| `reports_pdf/Moderate_Mixed_Days/` | Remaining moderate / mixed sessions so 100% of trading dates are archived |

* Master Index CSV: `reports_pdf/regime_classification_index.csv`

---

## Live Market Viewer & Daily Automation

* **Live Interactive Viewer (`Port 8091`)**: Launch `start_8091.bat` (or `python main.py`) and open `http://127.0.0.1:8091`.
  * **Live Market (`< 15:50`)**: Strictly reads `SQLite WAL` (`stocks_sqlite` & `nifty_BN_sensex_sqlite`) with 60-second auto-polling and pre-market auto-recovery.
  * **Backtesting (`Past Dates` / `>= 15:50`)**: Automatically switches to `DuckDB` (`stocks_db` & `nifty_BN_sensex_db`) with an interactive minute-by-minute time slider.
  * **Keyboard Shortcuts**: `1/C` Combined Chart | `2/G` Side-by-Side Stocks Grid | `3/T` Breakdown Table | `Z` Zoom Stock | `←/→` Cycle Stocks in Zoom.
* **Daily Incremental 7-Page PDF Update + Auto Futures Capture + Auto GitHub Push**:
  * Run `run_daily_pdf_update.bat` after market close (`>= 15:55 IST`).
  * Automatically: (1) syncs new 1-minute Zerodha candles, (2) auto-launches Chrome with your saved GoCharting Pro profile to capture any missing 1-min Nifty Futures chart (`fut_charts/YYYY-MM-DD_NIFTY_FUT_1m.png`) and closes Chrome cleanly when done, (3) generates only new 7-page PDFs + refreshes the previous day's `Next Working Day` chart, and (4) pushes all newly added/updated files to this GitHub repository automatically via `git_sync.py`.
  * Pass `--skip-fut-capture` to `python daily_update_pdfs.py --skip-fut-capture` if you ever want to skip GoCharting capture.
  * Run `push_to_github.bat` anytime to manually flush any pending files queued in `pending_git_uploads.json`.

---

## Security & Privacy
* **No API keys, passwords, or tokens are stored in this repository.** All secrets (`credentials.json`, `.env`, `*.key`, `logs/`) are strictly excluded via `.gitignore`.
