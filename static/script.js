/**
 * Nifty Heavyweights Combined OI Viewer - Frontend Controller (Port 8091)
 *
 * Tabs:
 * 1. Combined CE vs PE Chart (Full-screen 2-line combined heavyweight OI + Nifty 50 Spot overlay)
 * 2. Side-by-Side Stocks Grid (1 2 / 3 4 / 5 6 layout with 2-row metric header above every stock chart,
 *    Breadth Summary Bar, Sort by Weight/Dominance/Activity, Display Units toggle, and Zoom modal)
 * 3. Heavyweights Breakdown & Weightages Table
 */

let metaData = null;
let currentPayload = null;
let activeTab = "CHART";
let customSymbolsList = [];
let pollIntervalId = null;
let gridColumns = 2;
let zoomedSymbol = null;
let lastZoomedSymbol = null;
let lastTimestamp = null;
let isLegacyMode = false;
let activeFetchRequestId = 0;
let isPollingInFlight = false;
let loadedContextKey = null;

function getTodayStr() {
    const d = new Date();
    const year = d.getFullYear();
    const month = String(d.getMonth() + 1).padStart(2, "0");
    const day = String(d.getDate()).padStart(2, "0");
    return `${year}-${month}-${day}`;
}

// DOM Elements
const dateSelect = document.getElementById("date-select");
const expirySelect = document.getElementById("expiry-select");
const basketSelect = document.getElementById("basket-select");
const windowSelect = document.getElementById("window-select");
const metricSelect = document.getElementById("metric-select");
const methodSelect = document.getElementById("method-select");

const chkShowCE = document.getElementById("chk-show-ce");
const chkShowPE = document.getElementById("chk-show-pe");
const chkShowNet = document.getElementById("chk-show-net");
const chkShowSpot = document.getElementById("chk-show-spot");

const backtestToggle = document.getElementById("backtest-toggle");
const sliderBox = document.getElementById("slider-box");
const timeSlider = document.getElementById("time-slider");
const timeDisplay = document.getElementById("time-display");

const gridSortSelect = document.getElementById("grid-sort-select");
const gridUnitSelect = document.getElementById("grid-unit-select");

const statusBar = document.getElementById("status-bar");
const weightBadge = document.getElementById("weight-badge");

function formatIndianNumber(val, decimals = 1) {
    if (val === null || val === undefined || isNaN(val)) return "—";
    const num = Number(val);
    const abs = Math.abs(num);
    const sign = num < 0 ? "-" : "";
    if (abs >= 1e7) return sign + (abs / 1e7).toFixed(decimals) + " Cr";
    if (abs >= 1e5) return sign + (abs / 1e5).toFixed(decimals) + " L";
    if (abs >= 1e3) return sign + (abs / 1e3).toFixed(decimals) + " K";
    return Number.isInteger(num) ? num.toString() : num.toFixed(decimals);
}

function switchTab(tabName) {
    activeTab = tabName;
    document.getElementById("tab-chart-btn").classList.toggle("active", tabName === "CHART");
    document.getElementById("tab-grid-btn").classList.toggle("active", tabName === "GRID");
    document.getElementById("tab-table-btn").classList.toggle("active", tabName === "TABLE");

    document.getElementById("tab-chart-view").classList.toggle("hidden", tabName !== "CHART");
    document.getElementById("tab-grid-view").classList.toggle("hidden", tabName !== "GRID");
    document.getElementById("tab-table-view").classList.toggle("hidden", tabName !== "TABLE");

    updateView();
}

function setGridColumns(cols) {
    gridColumns = cols;
    document.getElementById("col-btn-2").classList.toggle("active", cols === 2);
    document.getElementById("col-btn-3").classList.toggle("active", cols === 3);
    const container = document.getElementById("stocks-grid-container");
    container.classList.toggle("cols-2", cols === 2);
    container.classList.toggle("cols-3", cols === 3);
    // Trigger Plotly resize on all visible mini-charts
    setTimeout(() => {
        document.querySelectorAll(".stock-mini-chart").forEach(div => {
            if (div.data) Plotly.Plots.resize(div);
        });
    }, 60);
}

async function initApp() {
    try {
        statusBar.textContent = "Loading metadata...";
        const res = await fetch("/api/meta");
        metaData = await res.json();

        // Exactly like CE_PE_strike_Viewer: default date input to Today on startup
        const todayStr = getTodayStr();
        dateSelect.value = todayStr;
        customSymbolsList = metaData.presets.TOP10.symbols.slice();

        await loadExpiries();
        startPolling();

        // Bind top control listeners
        dateSelect.addEventListener("change", async () => {
            lastTimestamp = null;
            currentPayload = null;
            await loadExpiries();
            await fetchCombinedOIData(true);
        });
        expirySelect.addEventListener("change", () => fetchCombinedOIData(true));
        basketSelect.addEventListener("change", () => {
            const b = basketSelect.value;
            if (b !== "CUSTOM" && metaData.presets[b]) {
                customSymbolsList = metaData.presets[b].symbols.slice();
            }
            fetchCombinedOIData(true);
        });
        windowSelect.addEventListener("change", () => fetchCombinedOIData(true));

        // Instant client-side re-render on Metric, Formula, Grid Sort/Unit, or Checkbox toggle
        metricSelect.addEventListener("change", () => updateView());
        methodSelect.addEventListener("change", () => updateView());
        chkShowCE.addEventListener("change", () => updateView());
        chkShowPE.addEventListener("change", () => updateView());
        chkShowNet.addEventListener("change", () => updateView());
        chkShowSpot.addEventListener("change", () => updateView());

        if (gridSortSelect) gridSortSelect.addEventListener("change", () => renderStocksGrid());
        if (gridUnitSelect) gridUnitSelect.addEventListener("change", () => {
            renderStocksGrid();
            if (zoomedSymbol) renderZoomModalChart(zoomedSymbol);
        });

        backtestToggle.addEventListener("change", () => {
            toggleBacktestMode();
        });

        timeSlider.addEventListener("input", () => {
            if (!currentPayload || !currentPayload.times.length) return;
            const idx = Number(timeSlider.value);
            timeDisplay.textContent = currentPayload.times[idx] || "—";
            updateView();
        });

        window.addEventListener("resize", () => {
            if (activeTab === "CHART") {
                const c = document.getElementById("chart");
                if (c && c.data) Plotly.Plots.resize(c);
            } else if (activeTab === "GRID") {
                document.querySelectorAll(".stock-mini-chart").forEach(div => {
                    if (div.data) Plotly.Plots.resize(div);
                });
            }
        });
    } catch (err) {
        console.error("Failed to initialize viewer:", err);
        statusBar.textContent = "Init Error";
    }
}

function toggleBacktestMode() {
    const isBt = backtestToggle.checked;
    sliderBox.classList.toggle("hidden", !isBt);
    if (isBt) {
        if (pollIntervalId) {
            clearInterval(pollIntervalId);
            pollIntervalId = null;
        }
        statusBar.textContent = "Mode: Backtest";
        statusBar.style.color = "#a1a1aa";
    } else {
        if (currentPayload && currentPayload.times.length > 0) {
            timeSlider.max = currentPayload.times.length - 1;
            timeSlider.value = currentPayload.times.length - 1;
            timeDisplay.textContent = currentPayload.times[Number(timeSlider.value)];
        }
        startPolling();
    }
    updateView();
}

function startPolling() {
    if (pollIntervalId) clearInterval(pollIntervalId);
    fetchCombinedOIData(false);
    // 60,000 ms (1 minute) polling interval matching CE_PE_strike_Viewer
    pollIntervalId = setInterval(() => fetchCombinedOIData(false), 60000);
}

async function loadExpiries() {
    const d = dateSelect.value;
    if (!d) return;
    try {
        const res = await fetch(`/api/expiries?date_str=${encodeURIComponent(d)}`);
        const data = await res.json();
        expirySelect.innerHTML = "";
        if (data.mode !== "none" && data.expiries && data.expiries.length > 0) {
            isLegacyMode = false;
            expirySelect.disabled = false;
            data.expiries.forEach(exp => {
                const opt = document.createElement("option");
                opt.value = exp;
                opt.textContent = exp;
                if (exp === data.default_expiry) opt.selected = true;
                expirySelect.appendChild(opt);
            });
        } else {
            isLegacyMode = true;
            const opt = document.createElement("option");
            opt.value = "";
            opt.textContent = "No Expiries Found";
            expirySelect.appendChild(opt);
            expirySelect.disabled = true;
        }
    } catch (e) {
        console.error("Error loading expiries:", e);
        isLegacyMode = true;
        expirySelect.innerHTML = '<option value="">No Expiries Found</option>';
        expirySelect.disabled = true;
    }
}

async function fetchCombinedOIData(fullReload = false) {
    // Auto-recover expiries if opened early in pre-market (09:12-09:14) before DB/expiries were populated
    if (isLegacyMode || !expirySelect.value) {
        await loadExpiries();
    }

    const d = dateSelect.value;
    if (!d) return;

    const basket = basketSelect.value;
    const expiry = expirySelect.value;
    const strikeWin = windowSelect.value;
    const customKey = basket === "CUSTOM" ? customSymbolsList.join(",") : "";
    const contextKey = `${d}|${basket}|${customKey}|${expiry}|${strikeWin}`;

    const isContextSwitch = (contextKey !== loadedContextKey);
    if (isContextSwitch) {
        fullReload = true;
    }

    if (!fullReload && isPollingInFlight) {
        return;
    }

    const today = getTodayStr();
    // Auto-enable Backtest mode when a past date (< today) is selected (matching CE_PE_strike_Viewer)
    if (d < today && !backtestToggle.checked) {
        backtestToggle.checked = true;
        sliderBox.classList.remove("hidden");
        if (pollIntervalId) {
            clearInterval(pollIntervalId);
            pollIntervalId = null;
        }
    }

    if (fullReload) {
        lastTimestamp = null;
        loadedContextKey = contextKey;
    }

    let url = `/api/combined_oi?date_str=${encodeURIComponent(d)}&basket=${encodeURIComponent(basket)}&strike_window=${encodeURIComponent(strikeWin)}`;
    if (expiry && !isLegacyMode) url += `&expiry=${encodeURIComponent(expiry)}`;
    if (basket === "CUSTOM" && customSymbolsList.length > 0) {
        url += `&custom_symbols=${encodeURIComponent(customSymbolsList.join(","))}`;
    }
    if (lastTimestamp && !fullReload) {
        url += `&after=${encodeURIComponent(lastTimestamp)}`;
    }

    const reqId = ++activeFetchRequestId;
    isPollingInFlight = true;

    try {
        const res = await fetch(url);
        if (!res.ok) throw new Error("No data yet");
        const data = await res.json();
        if (reqId !== activeFetchRequestId) return;

        if (data.no_new_data) {
            if (currentPayload && currentPayload.times && currentPayload.times.length > 0) {
                statusBar.textContent = `Live: Polling... Last data at ${lastTimestamp}`;
                statusBar.style.color = "#22c55e";
            }
            return;
        }

        if (!data.times || data.times.length === 0) {
            if (currentPayload && currentPayload.times && currentPayload.times.length > 0) {
                statusBar.textContent = `Live: Polling... Last data at ${lastTimestamp}`;
                statusBar.style.color = "#22c55e";
            } else {
                statusBar.textContent = "Data empty. Waiting for market...";
                statusBar.style.color = "#eab308";
            }
            return;
        }

        currentPayload = data;
        loadedContextKey = contextKey;
        const maxIdx = Math.max(0, data.times.length - 1);
        lastTimestamp = data.times[maxIdx];

        const prevMax = Number(timeSlider.max);
        timeSlider.max = maxIdx;
        if (!backtestToggle.checked || fullReload || Number(timeSlider.value) >= prevMax) {
            timeSlider.value = maxIdx;
        }
        timeDisplay.textContent = data.times[Number(timeSlider.value)] || "—";

        weightBadge.textContent = `${data.active_stocks_count} Stocks | Nifty Weight: ${data.total_weight_covered}%`;

        if (backtestToggle.checked) {
            statusBar.textContent = `Mode: Backtest (${data.mode.toUpperCase()}) | Last: ${lastTimestamp}`;
            statusBar.style.color = "#a1a1aa";
        } else {
            statusBar.textContent = `Live (${data.mode.toUpperCase()}): Last update at ${lastTimestamp}`;
            statusBar.style.color = "#22c55e";
        }

        if (d === today && lastTimestamp >= "15:50") {
            statusBar.textContent = "Market Closed (15:50). Refresh Stopped.";
            statusBar.style.color = "#ef4444";
            if (pollIntervalId) {
                clearInterval(pollIntervalId);
                pollIntervalId = null;
            }
        }

        updateView();
    } catch (err) {
        if (currentPayload && currentPayload.times && currentPayload.times.length > 0) {
            statusBar.textContent = `Live: Polling... Last data at ${lastTimestamp}`;
            statusBar.style.color = "#22c55e";
        } else {
            statusBar.textContent = "Waiting for data/files...";
            statusBar.style.color = "#a1a1aa";
            Plotly.purge("chart");
            document.getElementById("stocks-grid-container").innerHTML = "";
        }
    } finally {
        if (reqId === activeFetchRequestId) {
            isPollingInFlight = false;
        }
    }
}

function getActiveCutoffIndex() {
    if (!currentPayload || !currentPayload.times.length) return 0;
    if (backtestToggle.checked) {
        return Math.min(Number(timeSlider.value), currentPayload.times.length - 1);
    }
    return currentPayload.times.length - 1;
}

function updateView() {
    if (!currentPayload) return;
    updateTopCards();
    if (activeTab === "CHART") {
        renderChart();
    } else if (activeTab === "GRID") {
        renderStocksGrid();
    } else {
        renderBreakdownTable();
    }
    if (zoomedSymbol) {
        renderZoomModalChart(zoomedSymbol);
    }
}

function getUnitSuffix(methodKey) {
    if (methodKey === "NORM_WEIGHT") return "%";
    if (methodKey === "VAL_WEIGHT") return " Cr";
    return " Lots";
}

function updateTopCards() {
    const idx = getActiveCutoffIndex();
    const metricKey = metricSelect.value;
    const methodKey = methodSelect.value;
    const block = currentPayload.series?.[metricKey]?.[methodKey];
    if (!block) return;

    const t = currentPayload.times[idx] || "—";
    const ceVal = block.ce[idx] ?? 0;
    const peVal = block.pe[idx] ?? 0;
    const netVal = block.net[idx] ?? 0; // PE - CE
    const spotVal = currentPayload.nifty_spot?.[idx] ?? 0;
    const unit = getUnitSuffix(methodKey);

    document.getElementById("card-time").textContent = t;
    document.getElementById("card-ce").textContent = formatIndianNumber(ceVal, 2) + unit;
    document.getElementById("card-pe").textContent = formatIndianNumber(peVal, 2) + unit;

    const netEl = document.getElementById("card-net");
    netEl.textContent = (netVal > 0 ? "+" : "") + formatIndianNumber(netVal, 2) + unit;
    netEl.className = "gex-metric-value " + (netVal >= 0 ? "pe-text" : "ce-text");

    const regEl = document.getElementById("card-regime");
    if (ceVal > peVal * 1.05) {
        regEl.textContent = "CE Heavy (Bearish Call Writing)";
        regEl.className = "gex-metric-value ce-text";
    } else if (peVal > ceVal * 1.05) {
        regEl.textContent = "PE Heavy (Bullish Put Writing)";
        regEl.className = "gex-metric-value pe-text";
    } else {
        regEl.textContent = "Balanced Fight";
        regEl.className = "gex-metric-value";
    }

    document.getElementById("card-spot").textContent = spotVal > 0 ? spotVal.toFixed(1) : "—";
}

/* =========================================================================
   TAB 1: Combined Heavyweights CE vs PE Chart
   ========================================================================= */
function renderChart() {
    if (!currentPayload || activeTab !== "CHART") return;

    const cutoffIdx = getActiveCutoffIndex();
    const times = currentPayload.times.slice(0, cutoffIdx + 1);
    const metricKey = metricSelect.value;
    const methodKey = methodSelect.value;
    const block = currentPayload.series?.[metricKey]?.[methodKey];
    if (!block) return;

    const ceArr = block.ce.slice(0, cutoffIdx + 1);
    const peArr = block.pe.slice(0, cutoffIdx + 1);
    const netArr = block.net.slice(0, cutoffIdx + 1);
    const spotArr = (currentPayload.nifty_spot || []).slice(0, cutoffIdx + 1);

    const traces = [];

    if (chkShowCE.checked) {
        traces.push({
            x: times,
            y: ceArr,
            name: "Combined CE OI",
            type: "scatter",
            mode: "lines",
            line: { color: "#22c55e", width: 2.8 },
            hovertemplate: "<b>Combined CE</b>: %{y:,.2f}<extra></extra>"
        });
    }

    if (chkShowPE.checked) {
        traces.push({
            x: times,
            y: peArr,
            name: "Combined PE OI",
            type: "scatter",
            mode: "lines",
            line: { color: "#ef4444", width: 2.8 },
            hovertemplate: "<b>Combined PE</b>: %{y:,.2f}<extra></extra>"
        });
    }

    if (chkShowNet.checked) {
        traces.push({
            x: times,
            y: netArr,
            name: "Net Diff (PE − CE)",
            type: "scatter",
            mode: "lines",
            fill: "tozeroy",
            fillcolor: "rgba(6, 182, 212, 0.10)",
            line: { color: "#06b6d4", width: 1.8, dash: "dot" },
            hovertemplate: "<b>Net (PE − CE)</b>: %{y:,.2f}<extra></extra>"
        });
    }

    const hasValidSpot = spotArr.some(v => v > 0);
    if (chkShowSpot.checked && hasValidSpot) {
        traces.push({
            x: times,
            y: spotArr,
            name: "Nifty 50 Spot",
            type: "scatter",
            mode: "lines",
            yaxis: "y2",
            line: { color: "rgba(250, 250, 250, 0.75)", width: 1.8, dash: "solid" },
            hovertemplate: "<b>Nifty 50 Spot</b>: %{y:,.1f}<extra></extra>"
        });
    }

    const metricLabel = metricSelect.options[metricSelect.selectedIndex].text;
    const methodLabel = methodSelect.options[methodSelect.selectedIndex].text;

    const layout = {
        paper_bgcolor: "#09090b",
        plot_bgcolor: "#09090b",
        font: { color: "#fafafa", family: "Segoe UI, sans-serif", size: 12 },
        margin: { l: 65, r: 65, t: 36, b: 45 },
        title: {
            text: `Nifty Heavyweights (${currentPayload.active_stocks_count} Stocks, ${currentPayload.total_weight_covered}% Wt) — ${metricLabel} [${methodLabel}]`,
            font: { size: 13, color: "#a1a1aa" },
            x: 0.01,
            xanchor: "left"
        },
        hovermode: "x unified",
        hoverlabel: {
            bgcolor: "#18181b",
            bordercolor: "#3f3f46",
            font: { color: "#fafafa", size: 12 }
        },
        legend: {
            orientation: "h",
            x: 0.5,
            xanchor: "center",
            y: 1.04,
            bgcolor: "rgba(0,0,0,0)"
        },
        xaxis: {
            gridcolor: "#18181b",
            linecolor: "#27272a",
            nticks: 18,
            tickfont: { color: "#a1a1aa" }
        },
        yaxis: {
            title: methodLabel,
            gridcolor: "#18181b",
            zerolinecolor: "#3f3f46",
            linecolor: "#27272a",
            tickfont: { color: "#fafafa" }
        },
        yaxis2: {
            title: "Nifty 50 Spot",
            overlaying: "y",
            side: "right",
            showgrid: false,
            linecolor: "#27272a",
            tickfont: { color: "#a1a1aa" }
        }
    };

    Plotly.react("chart", traces, layout, {
        responsive: true,
        displayModeBar: true,
        modeBarButtonsToRemove: ["lasso2d", "select2d"]
    });
}

/* =========================================================================
   TAB 2: Side-by-Side Stocks Grid (1 2 / 3 4 / 5 6)
   ========================================================================= */

function getStockArraysForUnit(stock, metricKey, unitKey) {
    const lot = stock.lot_size || 1;
    let ceBaseLots, peBaseLots, ceNorm, peNorm;

    if (metricKey === "TOT_OI") {
        ceBaseLots = stock.ce_oi_lots;
        peBaseLots = stock.pe_oi_lots;
        ceNorm = stock.ce_oi_norm || stock.ce_norm_contrib;
        peNorm = stock.pe_oi_norm || stock.pe_norm_contrib;
    } else if (metricKey === "INTRA_OI") {
        ceBaseLots = stock.ce_intra_lots;
        peBaseLots = stock.pe_intra_lots;
        ceNorm = stock.ce_intra_norm || stock.ce_norm_contrib;
        peNorm = stock.pe_intra_norm || stock.pe_norm_contrib;
    } else {
        ceBaseLots = stock.ce_chg_lots;
        peBaseLots = stock.pe_chg_lots;
        ceNorm = stock.ce_norm_contrib;
        peNorm = stock.pe_norm_contrib;
    }

    if (unitKey === "SHARES") {
        return {
            ce: ceBaseLots.map(v => v * lot),
            pe: peBaseLots.map(v => v * lot),
            unitLabel: "Shares",
            decimals: 1
        };
    } else if (unitKey === "SCORE") {
        return {
            ce: ceNorm,
            pe: peNorm,
            unitLabel: "% Wt Score",
            decimals: 2
        };
    }
    return {
        ce: ceBaseLots,
        pe: peBaseLots,
        unitLabel: "Lots",
        decimals: 1
    };
}

function classifyStockBuildup(stock, idx) {
    const openSpot = stock.open_spot || stock.spot[0] || 0;
    const curSpot = stock.spot[idx] || openSpot;
    const spotPct = openSpot > 0 ? ((curSpot - openSpot) / openSpot) * 100.0 : 0.0;

    const ceChg = stock.ce_chg_lots[idx] || 0;
    const peChg = stock.pe_chg_lots[idx] || 0;

    // Determine dominance between CE Change and PE Change
    if (ceChg > peChg * 1.08 && ceChg > 0) {
        const tag = spotPct <= 0.15 ? "Call Writing (Bearish)" : "Call Buildup (Res)";
        return { regime: "BEAR", label: tag, spotPct };
    } else if (peChg > ceChg * 1.08 && peChg > 0) {
        const tag = spotPct >= -0.15 ? "Put Writing (Bullish)" : "Put Buildup (Sup)";
        return { regime: "BULL", label: tag, spotPct };
    } else if (ceChg < 0 && peChg > ceChg) {
        return { regime: "BULL", label: "Call Unwinding (Bullish)", spotPct };
    } else if (peChg < 0 && ceChg > peChg) {
        return { regime: "BEAR", label: "Put Unwinding (Bearish)", spotPct };
    }
    return { regime: "NEUT", label: "Balanced / Neutral", spotPct };
}

function buildStockCardHeaderHTML(stock, rankNum, idx, unitKey, isModal = false) {
    const lot = stock.lot_size || 1;
    const mult = unitKey === "SHARES" ? lot : 1;
    const unitSuffix = unitKey === "SHARES" ? "" : " L";

    const curSpot = stock.spot[idx] ?? 0;
    const info = classifyStockBuildup(stock, idx);
    const spotSign = info.spotPct >= 0 ? "+" : "";
    const spotColorClass = info.spotPct >= 0 ? "ce-text" : "pe-text";

    const ovCe = (stock.ce_oi_lots[idx] ?? 0) * mult;
    const ovPe = (stock.pe_oi_lots[idx] ?? 0) * mult;
    const chgCe = (stock.ce_chg_lots[idx] ?? 0) * mult;
    const chgPe = (stock.pe_chg_lots[idx] ?? 0) * mult;

    const pcrOv = ovCe > 0 ? (ovPe / ovCe).toFixed(2) : "—";
    const pcrChg = chgCe > 0 ? (chgPe / chgCe).toFixed(2) : "—";

    const ceWall = stock.ce_wall_ov?.[idx] || stock.atm_strike || "—";
    const peWall = stock.pe_wall_ov?.[idx] || stock.atm_strike || "—";

    const pillClass = info.regime === "BULL" ? "signal-bull" : (info.regime === "BEAR" ? "signal-bear" : "signal-neut");
    const totalCount = currentPayload && currentPayload.stocks ? currentPayload.stocks.length : 0;
    const actionBtn = isModal
        ? `<button class="expand-card-btn" title="Previous Stock (Left Arrow ←)" onclick="cycleZoomStock(-1)">◀ Prev</button>
           <span class="card-meta-pill" style="color:#93c5fd;">${rankNum} / ${totalCount}</span>
           <button class="expand-card-btn" title="Next Stock (Right Arrow →)" onclick="cycleZoomStock(1)">Next ▶</button>
           <button class="expand-card-btn" title="Switch to Combined CE vs PE Chart (Press 1 or C)" onclick="closeZoomModal(); switchTab('CHART');">📈 Combined [1]</button>
           <button class="expand-card-btn" title="Close Zoom (Esc or Z)" onclick="closeZoomModal()">✕ Esc</button>`
        : `<button class="expand-card-btn" title="Maximize ${stock.symbol} Chart (Shortcut: Z)" onclick="openZoomModal('${stock.symbol}')">⛶ Zoom</button>`;

    return `
        <div class="card-row-top">
            <div class="card-title-group">
                <span class="card-rank-badge">#${rankNum}</span>
                <span class="card-symbol">${stock.symbol}</span>
                <span class="card-meta-pill wt-pill">Wt: ${stock.weight.toFixed(2)}%</span>
                <span class="card-meta-pill">Lot: ${stock.lot_size}</span>
                <span class="card-spot-badge">₹${curSpot.toFixed(1)} <span class="${spotColorClass}">(${spotSign}${info.spotPct.toFixed(2)}%)</span></span>
                <span class="card-meta-pill" title="Selected Near-ATM Strike Range">ATM ${stock.atm_strike} (${stock.num_strikes} stk)</span>
            </div>
            <div class="card-right-badges">
                <span class="signal-pill ${pillClass}">${info.label}</span>
                ${actionBtn}
            </div>
        </div>
        <div class="card-row-metrics">
            <div class="metric-pair" title="Overall CE OI vs PE OI in selected strikes">
                <span class="metric-lbl">Ov OI:</span>
                <span class="ce-text">CE ${formatIndianNumber(ovCe, 1)}${unitSuffix}</span>
                <span style="color:#52525b;">/</span>
                <span class="pe-text">PE ${formatIndianNumber(ovPe, 1)}${unitSuffix}</span>
            </div>
            <div class="metric-pair" title="Change in CE OI vs PE OI in selected strikes">
                <span class="metric-lbl">Chg OI:</span>
                <span class="ce-text">CE ${chgCe > 0 ? "+" : ""}${formatIndianNumber(chgCe, 1)}${unitSuffix}</span>
                <span style="color:#52525b;">/</span>
                <span class="pe-text">PE ${chgPe > 0 ? "+" : ""}${formatIndianNumber(chgPe, 1)}${unitSuffix}</span>
            </div>
            <div class="metric-pair" title="Put-Call Ratio (Overall | Change)">
                <span class="metric-lbl">PCR:</span>
                <span style="color:#fafafa;">${pcrOv}</span>
                <span style="color:#71717a;">(Chg: ${pcrChg})</span>
            </div>
            <div class="metric-pair" title="Highest Call OI Strike (Resistance) & Highest Put OI Strike (Support)">
                <span class="metric-lbl">Walls:</span>
                <span class="ce-text">C:${ceWall}</span>
                <span style="color:#52525b;">|</span>
                <span class="pe-text">P:${peWall}</span>
            </div>
        </div>
    `;
}

function renderStocksGrid() {
    if (!currentPayload || activeTab !== "GRID") return;

    const idx = getActiveCutoffIndex();
    const metricKey = metricSelect.value;
    const unitKey = gridUnitSelect ? gridUnitSelect.value : "LOTS";
    const sortKey = gridSortSelect ? gridSortSelect.value : "WEIGHT";
    const t = currentPayload.times[idx] || "—";

    document.getElementById("grid-time-badge").textContent = `@ ${t}`;

    const stocksList = (currentPayload.stocks || []).slice();

    // Update Heavyweight Breadth Summary Bar
    let bullCount = 0, bearCount = 0, neutCount = 0;
    let bullWt = 0, bearWt = 0, neutWt = 0;

    stocksList.forEach(s => {
        const info = classifyStockBuildup(s, idx);
        s._regime = info;
        if (info.regime === "BULL") {
            bullCount++;
            bullWt += s.weight;
        } else if (info.regime === "BEAR") {
            bearCount++;
            bearWt += s.weight;
        } else {
            neutCount++;
            neutWt += s.weight;
        }
    });

    const totWt = (bullWt + bearWt + neutWt) || 1;
    document.getElementById("breadth-bull-label").textContent = `PE Heavy (Bullish): ${bullCount} stk (${bullWt.toFixed(1)}% Wt)`;
    document.getElementById("breadth-bear-label").textContent = `CE Heavy (Bearish): ${bearCount} stk (${bearWt.toFixed(1)}% Wt)`;
    document.getElementById("breadth-neut-label").textContent = `Neutral: ${neutCount} stk (${neutWt.toFixed(1)}% Wt)`;

    document.getElementById("breadth-bar-bull").style.width = `${((bullWt / totWt) * 100).toFixed(1)}%`;
    document.getElementById("breadth-bar-neut").style.width = `${((neutWt / totWt) * 100).toFixed(1)}%`;
    document.getElementById("breadth-bar-bear").style.width = `${((bearWt / totWt) * 100).toFixed(1)}%`;

    // Sort stocks according to user choice
    stocksList.sort((a, b) => {
        if (sortKey === "BULL_DOM") {
            const netA = (a.pe_norm_contrib[idx] || 0) - (a.ce_norm_contrib[idx] || 0);
            const netB = (b.pe_norm_contrib[idx] || 0) - (b.ce_norm_contrib[idx] || 0);
            return netB - netA;
        } else if (sortKey === "BEAR_DOM") {
            const netA = (a.ce_norm_contrib[idx] || 0) - (a.pe_norm_contrib[idx] || 0);
            const netB = (b.ce_norm_contrib[idx] || 0) - (b.pe_norm_contrib[idx] || 0);
            return netB - netA;
        } else if (sortKey === "ACTIVITY") {
            const actA = Math.abs(a.ce_chg_lots[idx] || 0) + Math.abs(a.pe_chg_lots[idx] || 0);
            const actB = Math.abs(b.ce_chg_lots[idx] || 0) + Math.abs(b.pe_chg_lots[idx] || 0);
            return actB - actA;
        }
        return b.weight - a.weight;
    });

    const container = document.getElementById("stocks-grid-container");
    const existingOrder = Array.from(container.children).map(el => el.getAttribute("data-symbol"));
    const newOrder = stocksList.map(s => s.symbol);
    const sameDOMOrder = existingOrder.length === newOrder.length && existingOrder.every((sym, i) => sym === newOrder[i]);

    if (!sameDOMOrder) {
        container.innerHTML = "";
        stocksList.forEach((stock, i) => {
            const card = document.createElement("div");
            card.className = "stock-grid-card";
            card.setAttribute("data-symbol", stock.symbol);
            card.innerHTML = `
                <div class="stock-card-header" id="hdr-${stock.symbol}"></div>
                <div class="stock-mini-chart" id="mini-chart-${stock.symbol}"></div>
            `;
            container.appendChild(card);
        });
    }

    const times = currentPayload.times.slice(0, idx + 1);

    stocksList.forEach((stock, i) => {
        const card = container.children[i];
        const info = stock._regime || classifyStockBuildup(stock, idx);
        card.className = "stock-grid-card " + (info.regime === "BEAR" ? "dom-bear" : (info.regime === "BULL" ? "dom-bull" : ""));

        const hdrEl = document.getElementById(`hdr-${stock.symbol}`);
        if (hdrEl) {
            hdrEl.innerHTML = buildStockCardHeaderHTML(stock, i + 1, idx, unitKey, false);
        }

        const chartDivId = `mini-chart-${stock.symbol}`;
        renderSingleStockPlotly(chartDivId, stock, times, idx, metricKey, unitKey, false);
    });
}

function renderSingleStockPlotly(divId, stock, times, cutoffIdx, metricKey, unitKey, isModal = false) {
    const arrs = getStockArraysForUnit(stock, metricKey, unitKey);
    const ceSlice = arrs.ce.slice(0, cutoffIdx + 1);
    const peSlice = arrs.pe.slice(0, cutoffIdx + 1);
    const spotSlice = stock.spot.slice(0, cutoffIdx + 1);

    const traces = [];

    if (chkShowCE.checked) {
        traces.push({
            x: times,
            y: ceSlice,
            name: `CE (${arrs.unitLabel})`,
            type: "scatter",
            mode: "lines",
            line: { color: "#22c55e", width: isModal ? 2.6 : 2.0 },
            hovertemplate: `<b>CE</b>: %{y:,.${arrs.decimals}f}<extra></extra>`
        });
    }

    if (chkShowPE.checked) {
        traces.push({
            x: times,
            y: peSlice,
            name: `PE (${arrs.unitLabel})`,
            type: "scatter",
            mode: "lines",
            line: { color: "#ef4444", width: isModal ? 2.6 : 2.0 },
            hovertemplate: `<b>PE</b>: %{y:,.${arrs.decimals}f}<extra></extra>`
        });
    }

    if (chkShowNet.checked) {
        const netSlice = peSlice.map((p, k) => Number((p - (ceSlice[k] || 0)).toFixed(2)));
        traces.push({
            x: times,
            y: netSlice,
            name: "Net (PE − CE)",
            type: "scatter",
            mode: "lines",
            fill: "tozeroy",
            fillcolor: "rgba(6, 182, 212, 0.09)",
            line: { color: "#06b6d4", width: 1.4, dash: "dot" },
            hovertemplate: `<b>Net</b>: %{y:,.${arrs.decimals}f}<extra></extra>`
        });
    }

    if (chkShowSpot.checked && spotSlice.some(v => v > 0)) {
        traces.push({
            x: times,
            y: spotSlice,
            name: `${stock.symbol} Spot`,
            type: "scatter",
            mode: "lines",
            yaxis: "y2",
            line: { color: "rgba(250, 250, 250, 0.65)", width: 1.4, dash: "dot" },
            hovertemplate: "<b>Spot</b>: ₹%{y:,.1f}<extra></extra>"
        });
    }

    const layout = {
        paper_bgcolor: "#18181b",
        plot_bgcolor: "#18181b",
        font: { color: "#d4d4d8", family: "Segoe UI, sans-serif", size: isModal ? 12 : 10 },
        margin: isModal ? { l: 60, r: 60, t: 24, b: 40 } : { l: 46, r: 44, t: 8, b: 26 },
        showlegend: isModal,
        legend: { orientation: "h", x: 0.5, xanchor: "center", y: 1.04 },
        hovermode: "x unified",
        hoverlabel: {
            bgcolor: "#09090b",
            bordercolor: "#3f3f46",
            font: { color: "#fafafa", size: 11 }
        },
        xaxis: {
            gridcolor: "#222226",
            linecolor: "#27272a",
            nticks: isModal ? 16 : 8,
            tickfont: { color: "#a1a1aa", size: isModal ? 11 : 9 }
        },
        yaxis: {
            gridcolor: "#222226",
            zerolinecolor: "#3f3f46",
            linecolor: "#27272a",
            tickfont: { color: "#fafafa", size: isModal ? 11 : 9 }
        },
        yaxis2: {
            overlaying: "y",
            side: "right",
            showgrid: false,
            linecolor: "#27272a",
            tickfont: { color: "#a1a1aa", size: isModal ? 11 : 9 }
        }
    };

    Plotly.react(divId, traces, layout, {
        responsive: true,
        displayModeBar: isModal
    });
}

function getSortedStocksList() {
    if (!currentPayload || !currentPayload.stocks) return [];
    const idx = getActiveCutoffIndex();
    const sortKey = gridSortSelect ? gridSortSelect.value : "WEIGHT";
    const list = currentPayload.stocks.slice();
    list.sort((a, b) => {
        if (sortKey === "BULL_DOM") {
            const netA = (a.pe_norm_contrib[idx] || 0) - (a.ce_norm_contrib[idx] || 0);
            const netB = (b.pe_norm_contrib[idx] || 0) - (b.ce_norm_contrib[idx] || 0);
            return netB - netA;
        } else if (sortKey === "BEAR_DOM") {
            const netA = (a.ce_norm_contrib[idx] || 0) - (a.pe_norm_contrib[idx] || 0);
            const netB = (b.ce_norm_contrib[idx] || 0) - (b.pe_norm_contrib[idx] || 0);
            return netB - netA;
        } else if (sortKey === "ACTIVITY") {
            const actA = Math.abs(a.ce_chg_lots[idx] || 0) + Math.abs(a.pe_chg_lots[idx] || 0);
            const actB = Math.abs(b.ce_chg_lots[idx] || 0) + Math.abs(b.pe_chg_lots[idx] || 0);
            return actB - actA;
        }
        return b.weight - a.weight;
    });
    return list;
}

function openZoomModal(symbol) {
    const sorted = getSortedStocksList();
    if (!sorted.length) return;
    const target = symbol || lastZoomedSymbol || sorted[0].symbol;
    zoomedSymbol = target;
    lastZoomedSymbol = target;
    document.getElementById("zoom-modal").classList.remove("hidden");
    renderZoomModalChart(target);
}

function cycleZoomStock(step) {
    const sorted = getSortedStocksList();
    if (!sorted.length) return;
    let curIdx = sorted.findIndex(s => s.symbol === zoomedSymbol);
    if (curIdx === -1) curIdx = 0;
    const nextIdx = (curIdx + step + sorted.length) % sorted.length;
    openZoomModal(sorted[nextIdx].symbol);
}

function closeZoomModal(event) {
    if (event && event.target && event.target.id !== "zoom-modal") return;
    zoomedSymbol = null;
    document.getElementById("zoom-modal").classList.add("hidden");
    Plotly.purge("zoom-modal-chart");
}

function renderZoomModalChart(symbol) {
    if (!currentPayload || !symbol) return;
    const sorted = getSortedStocksList();
    const posIdx = sorted.findIndex(s => s.symbol === symbol);
    const stock = posIdx !== -1 ? sorted[posIdx] : (currentPayload.stocks || []).find(s => s.symbol === symbol);
    if (!stock) return;

    const idx = getActiveCutoffIndex();
    const metricKey = metricSelect.value;
    const unitKey = gridUnitSelect ? gridUnitSelect.value : "LOTS";
    const times = currentPayload.times.slice(0, idx + 1);
    const rankIdx = posIdx !== -1 ? posIdx + 1 : 1;

    document.getElementById("zoom-modal-header").innerHTML = buildStockCardHeaderHTML(stock, rankIdx, idx, unitKey, true);
    renderSingleStockPlotly("zoom-modal-chart", stock, times, idx, metricKey, unitKey, true);
}

// Global Keyboard Shortcuts
document.addEventListener("keydown", (e) => {
    const tag = (e.target && e.target.tagName) ? e.target.tagName.toUpperCase() : "";
    if (tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA") {
        // Allow Escape even when focus is on an input/select
        if (e.key === "Escape" && zoomedSymbol) {
            e.preventDefault();
            closeZoomModal();
        }
        return;
    }

    const key = e.key;

    // 1. When inside Zoom Modal: Left / Right arrows cycle stocks, Esc closes
    if (zoomedSymbol) {
        if (key === "ArrowRight" || key === "ArrowDown") {
            e.preventDefault();
            cycleZoomStock(1);
            return;
        }
        if (key === "ArrowLeft" || key === "ArrowUp") {
            e.preventDefault();
            cycleZoomStock(-1);
            return;
        }
        if (key === "Escape") {
            e.preventDefault();
            closeZoomModal();
            return;
        }
    }

    // 2. Direct jump between Combined CE vs PE Chart and Zoomed Stock Chart
    if (key === "1" || key === "c" || key === "C") {
        e.preventDefault();
        if (zoomedSymbol) closeZoomModal();
        switchTab("CHART");
        return;
    }

    if (key === "2" || key === "g" || key === "G") {
        e.preventDefault();
        if (zoomedSymbol) closeZoomModal();
        switchTab("GRID");
        return;
    }

    if (key === "3" || key === "t" || key === "T") {
        e.preventDefault();
        if (zoomedSymbol) closeZoomModal();
        switchTab("TABLE");
        return;
    }

    // 3. 'Z' toggles Zoom Modal directly from ANY tab (Combined Chart or Grid)
    if (key === "z" || key === "Z") {
        e.preventDefault();
        if (zoomedSymbol) {
            closeZoomModal();
        } else {
            openZoomModal(lastZoomedSymbol);
        }
        return;
    }

    // 4. If not zoomed, Left / Right arrows on Combined Chart or Grid can open Zoom & step through stocks
    if (!zoomedSymbol && (key === "ArrowRight" || key === "ArrowLeft")) {
        if (backtestToggle.checked) {
            // In backtest mode without zoom, step the time slider by 1 minute
            e.preventDefault();
            const cur = Number(timeSlider.value);
            const max = Number(timeSlider.max);
            const next = key === "ArrowRight" ? Math.min(max, cur + 1) : Math.max(0, cur - 1);
            timeSlider.value = next;
            timeDisplay.textContent = currentPayload?.times?.[next] || "—";
            updateView();
        }
    }
});

/* =========================================================================
   TAB 3: Heavyweights Breakdown Table
   ========================================================================= */
function renderBreakdownTable() {
    if (!currentPayload || !metaData) return;
    const tbody = document.getElementById("weights-tbody");
    tbody.innerHTML = "";

    const idx = getActiveCutoffIndex();
    const t = currentPayload.times[idx] || "—";
    document.getElementById("table-time-label").textContent = `@ ${t}`;

    const stockMap = {};
    (currentPayload.stocks || []).forEach(s => {
        stockMap[s.symbol] = s;
    });

    const activeSet = new Set(customSymbolsList);

    metaData.stocks.forEach((meta, i) => {
        const s = stockMap[meta.symbol];
        const tr = document.createElement("tr");

        const isChecked = activeSet.has(meta.symbol);
        const spotVal = s ? s.spot[idx] : null;
        const ceOiLots = s ? s.ce_oi_lots[idx] : null;
        const peOiLots = s ? s.pe_oi_lots[idx] : null;
        const ceChgLots = s ? s.ce_chg_lots[idx] : null;
        const peChgLots = s ? s.pe_chg_lots[idx] : null;
        const netLots = (peChgLots !== null && ceChgLots !== null) ? (peChgLots - ceChgLots) : null;
        const ceScore = s ? s.ce_norm_contrib[idx] : null;
        const peScore = s ? s.pe_norm_contrib[idx] : null;
        const ceWall = s ? s.ce_wall_ov?.[idx] : null;
        const peWall = s ? s.pe_wall_ov?.[idx] : null;

        let signalHtml = `<span style="color:#71717a;">Not in Basket</span>`;
        if (s) {
            const info = classifyStockBuildup(s, idx);
            const cls = info.regime === "BULL" ? "signal-bull" : (info.regime === "BEAR" ? "signal-bear" : "signal-neut");
            signalHtml = `<span class="signal-pill ${cls}">${info.label}</span>`;
        }

        tr.innerHTML = `
            <td><input type="checkbox" class="stock-row-chk" data-symbol="${meta.symbol}" ${isChecked ? "checked" : ""}></td>
            <td>#${i + 1}</td>
            <td style="font-weight:700; color:#fafafa; cursor:pointer;" onclick="openZoomModal('${meta.symbol}')">${meta.symbol}</td>
            <td>${meta.name}</td>
            <td style="color:#a1a1aa;">${meta.sector}</td>
            <td style="font-weight:700; color:#93c5fd;">${meta.weight.toFixed(2)}%</td>
            <td>${s ? s.norm_weight_pct.toFixed(1) + "%" : "—"}</td>
            <td>${meta.lot_size}</td>
            <td>${spotVal !== null ? "₹" + spotVal.toFixed(2) : "—"}</td>
            <td>${s ? `ATM ${s.atm_strike} (${s.num_strikes} stk)` : "—"}</td>
            <td>${s ? `<span class="ce-text">${formatIndianNumber(ceOiLots, 1)}</span> / <span class="pe-text">${formatIndianNumber(peOiLots, 1)}</span>` : "—"}</td>
            <td class="ce-text">${ceChgLots !== null ? ceChgLots.toLocaleString() : "—"}</td>
            <td class="pe-text">${peChgLots !== null ? peChgLots.toLocaleString() : "—"}</td>
            <td class="${netLots >= 0 ? "pe-text" : "ce-text"}">${netLots !== null ? (netLots > 0 ? "+" : "") + netLots.toLocaleString() : "—"}</td>
            <td>${s ? `<span class="ce-text">C:${ceWall}</span> | <span class="pe-text">P:${peWall}</span>` : "—"}</td>
            <td>${s ? `<span class="ce-text">${ceScore.toFixed(2)}%</span> / <span class="pe-text">${peScore.toFixed(2)}%</span>` : "—"}</td>
            <td>${signalHtml}</td>
        `;
        tbody.appendChild(tr);
    });
}

function selectPresetCheckboxes(count) {
    const chks = document.querySelectorAll(".stock-row-chk");
    chks.forEach((chk, idx) => {
        chk.checked = idx < count;
    });
}

function applyCustomSelection() {
    const chks = document.querySelectorAll(".stock-row-chk:checked");
    const selected = Array.from(chks).map(c => c.getAttribute("data-symbol"));
    if (selected.length === 0) {
        alert("Please select at least 1 stock.");
        return;
    }
    customSymbolsList = selected;
    basketSelect.value = "CUSTOM";
    switchTab("GRID");
    fetchCombinedOIData(true);
}

document.addEventListener("DOMContentLoaded", initApp);
