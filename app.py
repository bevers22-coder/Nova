
import json
import hmac
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components
from requests.exceptions import RequestException

from config.news_sources import NEWS_SOURCES
from data.news import (
    clear_news_cache,
    fetch_news,
    last_news_error,
    last_successful_update,
    relative_time,
)
from data.weather import get_weather_for_location
from db.storage import (
    add_dividend,
    add_radar_item,
    add_transaction,
    clear_radar_items,
    get_dividends,
    get_radar_tickers,
    get_transactions,
    initialize_radar_storage,
    remove_radar_item,
)
from modules.backtesting import BACKTEST_ENGINE_VERSION, VeyroBacktester
from modules.live_tasks import submit_live_task
from modules.market_engine import MarketDataUnavailable, market_engine
from modules.market_schedule import get_us_market_schedule
from modules.portfolio import (
    build_portfolio_performance,
    calculate_dividend_income,
    calculate_portfolio_analytics,
    calculate_transaction_ledger,
    reconcile_display_values,
)
from modules.screener import apply_screener_filters
from modules.storage import (
    get_app_setting,
    get_backtest_runs,
    get_holdings as load_persisted_holdings,
    get_watchlist,
    initialize_storage,
    normalize_ticker,
    remove_holding,
    save_backtest_run,
    save_holding,
    set_app_setting,
)
from modules.voice_commands import parse_voice_command
from ui.components import count_up_metric, tile_selector
from ui.theme import apply_theme

# -----------------------------------------
# NOVA — MARKET INTELLIGENCE
# -----------------------------------------

st.set_page_config(
    page_title="Nova | Market Intelligence",
    page_icon="✦",
    layout="wide",
    initial_sidebar_state="collapsed"
)

access_password = os.environ.get("NOVA_ACCESS_PASSWORD", "").strip()
try:
    access_password = access_password or str(
        st.secrets.get("NOVA_ACCESS_PASSWORD", "")
    ).strip()
except (FileNotFoundError, AttributeError):
    pass

if access_password:
    if not st.session_state.get("nova_authenticated"):
        st.title("NOVA / SECURE ACCESS")
        entered_password = st.text_input("Access password", type="password")
        if st.button("UNLOCK NOVA", type="primary"):
            if hmac.compare_digest(entered_password, access_password):
                st.session_state.nova_authenticated = True
                st.rerun()
            else:
                st.error("Access denied.")
        st.stop()

try:
    initialize_storage()
    initialize_radar_storage(get_watchlist())
except (OSError, sqlite3.Error, ValueError) as error:
    st.error(f"Nova's private local storage could not be opened: {error}")
    st.stop()

if not access_password:
    st.warning(
        "PUBLIC MODE: no NOVA_ACCESS_PASSWORD is configured. Anyone who can "
        "access this app may view portfolio positions."
    )

voice_component = components.declare_component(
    "nova_voice",
    path=str(Path(__file__).parent / "voice_component")
)

reduce_motion_enabled = get_app_setting("reduce_motion", "0") == "1"
apply_theme(reduce_motion=reduce_motion_enabled)

# -----------------------------------------
# DATA FUNCTIONS
# -----------------------------------------

@st.cache_data(ttl=300)
def get_stock_data(ticker, period="5y"):
    data = market_engine.download(
        ticker,
        period=period,
        auto_adjust=True,
        progress=False
    )

    if isinstance(data.columns, pd.MultiIndex):
        data.columns = data.columns.get_level_values(0)

    if data.empty or "Close" not in data.columns:
        return pd.DataFrame()

    data.attrs["price_adjustment"] = (
        f'{data.attrs.get("source", "Configured provider")} auto_adjust=True; '
        "OHLC adjusted for splits and dividends"
    )
    data["Returns"] = data["Close"].pct_change()
    data["SMA20"] = data["Close"].rolling(20).mean()
    data["SMA50"] = data["Close"].rolling(50).mean()
    data["SMA200"] = data["Close"].rolling(200).mean()
    data["EMA20"] = data["Close"].ewm(span=20, adjust=False).mean()
    data["EMA50"] = data["Close"].ewm(span=50, adjust=False).mean()
    data["BB_Middle"] = data["Close"].rolling(20).mean()
    data["BB_Std"] = data["Close"].rolling(20).std()
    data["BB_Upper"] = data["BB_Middle"] + 2 * data["BB_Std"]
    data["BB_Lower"] = data["BB_Middle"] - 2 * data["BB_Std"]
    data["MACD"] = data["Close"].ewm(span=12, adjust=False).mean() - data["Close"].ewm(span=26, adjust=False).mean()
    data["MACD_Signal"] = data["MACD"].ewm(span=9, adjust=False).mean()
    data["MACD_Histogram"] = data["MACD"] - data["MACD_Signal"]
    data["Volatility"] = data["Returns"].rolling(20).std() * np.sqrt(252)
    delta = data["Close"].diff()
    average_gain = delta.clip(lower=0).rolling(14).mean()
    average_loss = -delta.clip(upper=0).rolling(14).mean()
    relative_strength = average_gain / average_loss.replace(0, np.nan)
    data["RSI14"] = 100 - (100 / (1 + relative_strength))
    data.loc[(average_loss == 0) & (average_gain > 0), "RSI14"] = 100
    data.loc[(average_loss == 0) & (average_gain == 0), "RSI14"] = 50
    data["AverageVolume20"] = data["Volume"].rolling(20).mean()

    return data.dropna(subset=["Close"])


@st.cache_data(ttl=60, show_spinner=False)
def get_market_indices():
    symbols = {
        "S&P 500": "^GSPC",
        "Nasdaq Composite": "^IXIC",
        "Dow Jones": "^DJI",
        "Russell 2000": "^RUT",
    }
    data = market_engine.download(
        list(symbols.values()),
        period="5d",
        interval="1d",
        auto_adjust=False,
        progress=False,
        group_by="column",
        threads=False,
        timeout=15,
    )
    if data.empty:
        return {}
    if isinstance(data.columns, pd.MultiIndex):
        if "Close" in data.columns.get_level_values(0):
            close = data["Close"]
        elif "Close" in data.columns.get_level_values(1):
            close = data.xs("Close", axis=1, level=1)
        else:
            return {}
    elif "Close" in data:
        close = data[["Close"]].rename(columns={"Close": symbols["S&P 500"]})
    else:
        return {}
    if isinstance(close, pd.Series):
        close = close.to_frame()
    snapshot = {}
    for label, ticker in symbols.items():
        if ticker not in close:
            continue
        prices = close[ticker].dropna()
        if prices.empty:
            continue
        previous = float(prices.iloc[-2]) if len(prices) > 1 else None
        latest = float(prices.iloc[-1])
        snapshot[label] = {
            "ticker": ticker,
            "price": latest,
            "change_pct": (
                (latest / previous - 1) * 100
                if previous is not None and previous else None
            ),
            "as_of": pd.Timestamp(prices.index[-1]),
            "source": data.attrs.get("source", "Unknown provider"),
            "fetched_at": data.attrs.get("fetched_at"),
            "timing": data.attrs.get("timing", "HISTORICAL"),
        }
    return snapshot


@st.cache_data(ttl=300)
def get_chart_data(ticker, period):
    range_settings = {
        "1d": ("1d", "5m"),
        "1w": ("5d", "15m"),
        "1mo": ("1mo", "1d"),
        "3mo": ("3mo", "1d"),
        "6mo": ("6mo", "1d"),
        "1y": ("1y", "1d"),
        "5y": ("5y", "1d"),
    }
    data_period, interval = range_settings[period]
    data = market_engine.download(
        ticker,
        period=data_period,
        interval=interval,
        auto_adjust=True,
        progress=False,
        timeout=15,
    )
    if isinstance(data.columns, pd.MultiIndex):
        data.columns = data.columns.get_level_values(0)
    if data.empty or "Close" not in data:
        return pd.DataFrame()
    data["SMA20"] = data["Close"].rolling(20).mean()
    data["SMA50"] = data["Close"].rolling(50).mean()
    data["SMA200"] = data["Close"].rolling(200).mean()
    data["EMA20"] = data["Close"].ewm(span=20, adjust=False).mean()
    data["BB_Middle"] = data["Close"].rolling(20).mean()
    data["BB_Std"] = data["Close"].rolling(20).std()
    data["BB_Upper"] = data["BB_Middle"] + 2 * data["BB_Std"]
    data["BB_Lower"] = data["BB_Middle"] - 2 * data["BB_Std"]
    data["MACD"] = data["Close"].ewm(span=12, adjust=False).mean() - data["Close"].ewm(span=26, adjust=False).mean()
    data["MACD_Signal"] = data["MACD"].ewm(span=9, adjust=False).mean()
    data["MACD_Histogram"] = data["MACD"] - data["MACD_Signal"]
    delta = data["Close"].diff()
    average_gain = delta.clip(lower=0).rolling(14).mean()
    average_loss = -delta.clip(upper=0).rolling(14).mean()
    relative_strength = average_gain / average_loss.replace(0, np.nan)
    data["RSI14"] = 100 - (100 / (1 + relative_strength))
    data["AverageVolume20"] = data["Volume"].rolling(20).mean()
    return data.dropna(subset=["Close"])


@st.cache_data(ttl=900, show_spinner=False)
def get_company_fundamentals(ticker):
    info = market_engine.company_info(ticker)
    if not isinstance(info, dict):
        return {}
    return {
        "Company": info.get("longName") or info.get("shortName"),
        "Market capitalization": info.get("marketCap"),
        "Trailing P/E": info.get("trailingPE"),
        "Forward P/E": info.get("forwardPE"),
        "EPS (TTM)": info.get("trailingEps"),
        "EPS growth": info.get("earningsGrowth"),
        "Revenue (TTM)": info.get("totalRevenue"),
        "Revenue growth": info.get("revenueGrowth"),
        "Profit margin": info.get("profitMargins"),
        "Debt / equity": info.get("debtToEquity"),
        "Return on equity": info.get("returnOnEquity"),
        "Return on assets": info.get("returnOnAssets"),
        "Dividend yield": info.get("dividendYield"),
        "Analyst target (mean)": info.get("targetMeanPrice"),
        "52-week high": info.get("fiftyTwoWeekHigh"),
        "52-week low": info.get("fiftyTwoWeekLow"),
        "Sector": info.get("sector"),
        "Industry": info.get("industry"),
    }


SCREENER_FILTER_COUNT = 13
SCREENER_CONFIG_KEYS = [
    "screener_universe",
    "screener_min_price",
    "screener_min_avg_volume",
    "screener_min_dollar_volume",
    "screener_rsi_range",
    "screener_min_one_month_return",
    "screener_min_three_month_return",
    "screener_max_volatility",
    "screener_min_relative_volume",
    "screener_max_atr",
    "screener_require_sma20",
    "screener_require_sma50",
    "screener_require_sma200",
    "screener_require_macd",
    "screener_limit_beta",
    "screener_beta_range",
    "screener_sort_by",
    "screener_ascending",
    "screener_sector",
    "screener_industry",
]
for _filter_index in range(SCREENER_FILTER_COUNT):
    SCREENER_CONFIG_KEYS.extend([
        f"screener_filter_{_filter_index}_field",
        f"screener_filter_{_filter_index}_operator",
        f"screener_filter_{_filter_index}_lower",
        f"screener_filter_{_filter_index}_upper",
    ])

SCREENER_CONFIG_DEFAULTS = {
    "screener_universe": "NVDA, AAPL, MSFT, AMZN, GOOGL, META, TSLA, AMD, ORCL, PLTR",
    "screener_min_price": 0.0,
    "screener_min_avg_volume": 0,
    "screener_min_dollar_volume": 0,
    "screener_rsi_range": (0, 100),
    "screener_min_one_month_return": -100.0,
    "screener_min_three_month_return": -100.0,
    "screener_max_volatility": 200.0,
    "screener_min_relative_volume": 0.0,
    "screener_max_atr": 100.0,
    "screener_require_sma20": False,
    "screener_require_sma50": False,
    "screener_require_sma200": False,
    "screener_require_macd": False,
    "screener_limit_beta": False,
    "screener_beta_range": (0.0, 2.0),
    "screener_sort_by": "3M (%)",
    "screener_ascending": False,
    "screener_sector": "",
    "screener_industry": "",
}
for _filter_index in range(SCREENER_FILTER_COUNT):
    SCREENER_CONFIG_DEFAULTS.update({
        f"screener_filter_{_filter_index}_field": "— Off —",
        f"screener_filter_{_filter_index}_operator": "≥",
        f"screener_filter_{_filter_index}_lower": 0.0,
        f"screener_filter_{_filter_index}_upper": 100.0,
    })


@st.cache_data(ttl=300)
def get_portfolio_data(ticker, period="10y"):
    data = market_engine.download(
        ticker,
        period=period,
        auto_adjust=False,
        actions=True,
        progress=False,
        group_by="column",
    )

    if isinstance(data.columns, pd.MultiIndex):
        if "Close" in data.columns.get_level_values(0):
            data.columns = data.columns.get_level_values(0)
        elif "Close" in data.columns.get_level_values(1):
            data.columns = data.columns.get_level_values(1)

    if data.empty or "Close" not in data.columns:
        return pd.DataFrame()

    columns = ["Close"]
    for action_or_price in (
        "Adj Close",
        "Stock Splits",
        "Dividends",
    ):
        if action_or_price in data.columns:
            columns.append(action_or_price)
    result = data[columns].dropna(subset=["Close"])
    result.attrs.update(data.attrs)
    if "Adj Close" in result:
        result.attrs["price_adjustment"] = (
            "Raw close for valuation; adjusted close for total-return analysis"
        )
    else:
        result.attrs["price_adjustment_warning"] = (
            "Split/dividend adjustment unavailable from this provider"
        )
    return result


@st.cache_data(ttl=60)
def get_portfolio_intraday_data(tickers):
    if not tickers:
        return pd.DataFrame()

    data = market_engine.download(
        list(tickers),
        period="5d",
        interval="1m",
        auto_adjust=False,
        progress=False,
        group_by="column",
    )
    if data.empty:
        return pd.DataFrame()

    if isinstance(data.columns, pd.MultiIndex):
        if "Close" in data.columns.get_level_values(0):
            prices = data["Close"]
        elif "Close" in data.columns.get_level_values(1):
            prices = data.xs("Close", axis=1, level=1)
        else:
            return pd.DataFrame()
    elif len(tickers) == 1 and "Close" in data.columns:
        prices = data[["Close"]].rename(columns={"Close": tickers[0]})
    else:
        return pd.DataFrame()

    if isinstance(prices, pd.Series):
        prices = prices.to_frame(name=tickers[0])
    result = prices.dropna(how="all")
    result.attrs.update(data.attrs)
    return result


def discover_stock(query):
    try:
        results = market_engine.search(query, max_results=8)
        equities = [
            x for x in results
            if x.get("quoteType") in ["EQUITY", "ETF"]
            and x.get("symbol")
        ]

        if not equities:
            return None

        exact = [
            x for x in equities
            if x.get("symbol", "").upper() == query.upper()
        ]

        return exact[0] if exact else equities[0]

    except MarketDataUnavailable as error:
        raise RuntimeError(f"Market data asset search failed: {error}") from error


def calculate_metrics(data):
    prices = data["Close"].dropna()
    returns = prices.pct_change().dropna()

    if len(prices) < 2:
        return {}

    years = len(returns) / 252
    total_return = (prices.iloc[-1] / prices.iloc[0] - 1) * 100

    cagr = (
        ((prices.iloc[-1] / prices.iloc[0]) ** (1 / years) - 1) * 100
        if years > 0 else 0
    )

    volatility = returns.std() * np.sqrt(252) * 100
    sharpe = (
        returns.mean() / returns.std() * np.sqrt(252)
        if returns.std() else 0
    )
    downside_deviation = np.sqrt(np.square(returns.clip(upper=0)).mean())
    sortino = (
        returns.mean() / downside_deviation * np.sqrt(252)
        if downside_deviation else 0
    )

    drawdown = (
        (prices / prices.cummax() - 1).min() * 100
    )

    one_month_return = (
        (prices.iloc[-1] / prices.iloc[-22] - 1) * 100
        if len(prices) >= 22 else np.nan
    )
    year_prices = prices.tail(252)
    year_high = float(year_prices.max())
    year_low = float(year_prices.min())
    latest = float(prices.iloc[-1])

    return {
        "Latest Price": latest,
        "Daily Change": float(returns.iloc[-1] * 100) if len(returns) else 0,
        "1M Return": float(one_month_return),
        "RSI (14)": float(data["RSI14"].iloc[-1]),
        "52W High": year_high,
        "52W Low": year_low,
        "From 52W High": float((latest / year_high - 1) * 100),
        "Average Volume (20D)": float(data["AverageVolume20"].iloc[-1]),
        "Total Return": float(total_return),
        "CAGR": float(cagr),
        "Volatility": float(volatility),
        "Sharpe": float(sharpe),
        "Sortino": float(sortino),
        "Max Drawdown": float(drawdown)
    }


def price_chart(data, ticker):
    fig = go.Figure()

    fig.add_trace(go.Scatter(
        x=data.index,
        y=data["BB_Upper"],
        name="Bollinger upper",
        line=dict(color="rgba(61,123,255,.28)", width=1, dash="dot"),
        hovertemplate="%{x|%b %d, %Y}<br>Upper band: $%{y:,.2f}<extra></extra>"
    ))
    fig.add_trace(go.Scatter(
        x=data.index,
        y=data["BB_Lower"],
        name="Bollinger lower",
        line=dict(color="rgba(61,123,255,.28)", width=1, dash="dot"),
        fill="tonexty",
        fillcolor="rgba(61,123,255,.035)",
        hovertemplate="%{x|%b %d, %Y}<br>Lower band: $%{y:,.2f}<extra></extra>"
    ))
    fig.add_trace(go.Scatter(
        x=data.index,
        y=data["Close"],
        name="Price",
        line=dict(color="#3D7BFF", width=2),
        hovertemplate="%{x|%b %d, %Y}<br>Close: $%{y:,.2f}<extra></extra>"
    ))

    for column, color in [
        ("EMA20", "#38BDF8"),
        ("SMA50", "#3D7BFF"),
        ("SMA200", "#F43F5E")
    ]:
        fig.add_trace(go.Scatter(
            x=data.index,
            y=data[column],
            name=column,
            line=dict(color=color, width=1.2),
            hovertemplate=f"%{{x|%b %d, %Y}}<br>{column}: $%{{y:,.2f}}<extra></extra>"
        ))

    fig.update_layout(
        title=f"{ticker} // PRICE, TREND & VOLATILITY BANDS",
        template="nova",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="#0E1030",
        height=480,
        hovermode="x unified",
        margin=dict(l=55, r=25, t=70, b=45),
        legend=dict(orientation="h", y=1.12, font=dict(size=10)),
        font=dict(family="IBM Plex Mono, monospace", color="#E6E9FF", size=10),
        xaxis=dict(title="SESSION DATE", showgrid=True, gridcolor="rgba(61,123,255,.09)", tickformat="%b %y"),
        yaxis=dict(title="PRICE (USD)", showgrid=True, gridcolor="rgba(61,123,255,.09)", tickprefix="$", tickformat=",.2f", separatethousands=True)
    )

    return fig


def volume_chart(data, ticker):
    fig = go.Figure(go.Bar(
        x=data.index,
        y=data["Volume"],
        name="Volume",
        marker_color="#38BDF8",
        opacity=0.8
    ))
    fig.add_trace(go.Scatter(
        x=data.index,
        y=data["AverageVolume20"],
        name="20D average",
        line=dict(color="#38BDF8", width=1.5)
    ))
    fig.update_layout(
        title=f"{ticker} // DAILY VOLUME",
        template="nova",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="#0E1030",
        height=300,
        margin=dict(l=60, r=25, t=65, b=45),
        hovermode="x unified",
        font=dict(family="IBM Plex Mono, monospace", color="#E6E9FF", size=10),
        xaxis=dict(title="SESSION DATE", showgrid=True, gridcolor="rgba(61,123,255,.09)", tickformat="%b %y"),
        yaxis=dict(title="SHARES", showgrid=True, gridcolor="rgba(61,123,255,.09)", tickformat=",.3s")
    )
    return fig


def momentum_chart(data, ticker):
    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=data.index, y=data["RSI14"], name="RSI (14)",
        line=dict(color="#3D7BFF", width=1.7),
        hovertemplate="%{x|%b %d, %Y}<br>RSI: %{y:.2f}<extra></extra>"
    ))
    fig.add_hline(y=70, line_dash="dot", line_color="#F43F5E", annotation_text="70")
    fig.add_hline(y=30, line_dash="dot", line_color="#38BDF8", annotation_text="30")
    fig.add_trace(go.Scatter(
        x=data.index, y=data["MACD"], name="MACD",
        line=dict(color="#3D7BFF", width=1.4), yaxis="y2",
        hovertemplate="%{x|%b %d, %Y}<br>MACD: %{y:.4f}<extra></extra>"
    ))
    fig.add_trace(go.Scatter(
        x=data.index, y=data["MACD_Signal"], name="Signal",
        line=dict(color="#38BDF8", width=1.2, dash="dash"), yaxis="y2",
        hovertemplate="%{x|%b %d, %Y}<br>Signal: %{y:.4f}<extra></extra>"
    ))
    fig.add_trace(go.Bar(
        x=data.index, y=data["MACD_Histogram"], name="MACD histogram",
        marker_color="#38BDF8", opacity=.55, yaxis="y2",
        hovertemplate="%{x|%b %d, %Y}<br>Histogram: %{y:.4f}<extra></extra>"
    ))
    fig.update_layout(
        title=f"{ticker} // MOMENTUM: RSI & MACD",
        template="nova",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="#0E1030",
        height=370,
        margin=dict(l=60, r=60, t=65, b=45),
        hovermode="x unified",
        font=dict(family="IBM Plex Mono, monospace", color="#E6E9FF", size=10),
        legend=dict(orientation="h", y=1.12, font=dict(size=10)),
        xaxis=dict(title="SESSION DATE", showgrid=True, gridcolor="rgba(61,123,255,.09)", tickformat="%b %y"),
        yaxis=dict(title="RSI (0–100)", range=[0, 100], showgrid=True, gridcolor="rgba(61,123,255,.09)", tickformat=".0f"),
        yaxis2=dict(title="MACD", overlaying="y", side="right", showgrid=False, tickformat=".3f")
    )
    return fig


def screen_ticker(ticker, benchmark_returns=None):
    data = get_stock_data(ticker, "1y")
    if data.empty or len(data) < 22:
        return None

    metrics = calculate_metrics(data)
    latest = data.iloc[-1]
    close = data["Close"]
    true_range = pd.concat(
        [
            data["High"] - data["Low"],
            (data["High"] - data["Close"].shift()).abs(),
            (data["Low"] - data["Close"].shift()).abs()
        ],
        axis=1
    ).max(axis=1)
    average_true_range = true_range.rolling(14).mean().iloc[-1]
    paired_returns = None
    if benchmark_returns is not None:
        paired_returns = pd.concat(
            [data["Returns"].rename("asset"), benchmark_returns.rename("benchmark")],
            axis=1
        ).dropna()
    benchmark_variance = (
        paired_returns["benchmark"].var()
        if paired_returns is not None and len(paired_returns) > 1
        else 0
    )
    beta = (
        float(paired_returns["asset"].cov(paired_returns["benchmark"]) / benchmark_variance)
        if benchmark_variance > 0 else np.nan
    )
    fundamentals = get_company_fundamentals(ticker)
    profile_checked_at = datetime.now().astimezone().isoformat(timespec="seconds")

    def numeric_fundamental(name, scale=1):
        value = fundamentals.get(name)
        try:
            value = float(value) * scale
        except (TypeError, ValueError):
            return np.nan
        return value if np.isfinite(value) else np.nan

    return {
        "Ticker": ticker,
        "Price data as of": pd.Timestamp(data.index[-1]).isoformat(),
        "Profile checked at": profile_checked_at,
        "Price ($)": metrics["Latest Price"],
        "Market Cap ($B)": numeric_fundamental("Market capitalization", 1e-9),
        "P/E": numeric_fundamental("Trailing P/E"),
        "Forward P/E": numeric_fundamental("Forward P/E"),
        "EPS growth (%)": numeric_fundamental("EPS growth", 100),
        "Revenue growth (%)": numeric_fundamental("Revenue growth", 100),
        "Dividend yield (%)": numeric_fundamental("Dividend yield", 100),
        "Debt / equity (%)": numeric_fundamental("Debt / equity"),
        "Profit margin (%)": numeric_fundamental("Profit margin", 100),
        "Return on equity (%)": numeric_fundamental("Return on equity", 100),
        "Return on assets (%)": numeric_fundamental("Return on assets", 100),
        "Sector": fundamentals.get("Sector") or "Unavailable",
        "Industry": fundamentals.get("Industry") or "Unavailable",
        "Day (%)": metrics["Daily Change"],
        "1M (%)": metrics["1M Return"],
        "3M (%)": float((close.iloc[-1] / close.iloc[-64] - 1) * 100) if len(close) >= 64 else np.nan,
        "6M (%)": float((close.iloc[-1] / close.iloc[-127] - 1) * 100) if len(close) >= 127 else np.nan,
        "1Y (%)": metrics["Total Return"],
        "RSI (14)": metrics["RSI (14)"],
        "Volatility (%)": metrics["Volatility"],
        "Avg Volume (20D)": metrics["Average Volume (20D)"],
        "Avg $ Volume (20D)": float((data["Close"] * data["Volume"]).rolling(20).mean().iloc[-1]),
        "Rel. Volume": (
            float(latest["Volume"] / latest["AverageVolume20"])
            if latest["AverageVolume20"] > 0 else np.nan
        ),
        "From 52W High (%)": metrics["From 52W High"],
        "From 52W Low (%)": float((metrics["Latest Price"] / float(close.tail(252).min()) - 1) * 100),
        "ATR (14) (%)": float(average_true_range / metrics["Latest Price"] * 100),
        "Max Drawdown (%)": metrics["Max Drawdown"],
        "Beta vs SPY": beta,
        "Price vs SMA20 (%)": float((latest["Close"] / latest["SMA20"] - 1) * 100),
        "Price vs SMA50 (%)": float((latest["Close"] / latest["SMA50"] - 1) * 100),
        "Price vs SMA200 (%)": float((latest["Close"] / latest["SMA200"] - 1) * 100),
        "MACD Bullish": bool(latest["MACD"] > latest["MACD_Signal"]),
        "Above SMA20": bool(latest["Close"] > latest["SMA20"]),
        "Above SMA50": bool(latest["Close"] > latest["SMA50"]),
        "Above SMA200": bool(latest["Close"] > latest["SMA200"])
    }


def describe_weather_code(code):
    descriptions = {
        0: "Clear sky", 1: "Mostly clear", 2: "Partly cloudy",
        3: "Overcast", 45: "Fog", 48: "Rime fog",
        51: "Light drizzle", 53: "Drizzle", 55: "Heavy drizzle",
        56: "Freezing drizzle", 57: "Freezing drizzle",
        61: "Light rain", 63: "Rain", 65: "Heavy rain",
        66: "Freezing rain", 67: "Freezing rain",
        71: "Light snow", 73: "Snow", 75: "Heavy snow", 77: "Snow grains",
        80: "Rain showers", 81: "Rain showers", 82: "Heavy showers",
        85: "Snow showers", 86: "Heavy snow showers",
        95: "Thunderstorm", 96: "Thunderstorm / hail", 99: "Thunderstorm / hail"
    }
    return descriptions.get(int(code), "Conditions unavailable")


def weather_icon(code):
    weather_code = int(code)
    if weather_code == 0:
        return "☀"
    if weather_code in {1, 2, 3}:
        return "☁"
    if weather_code in {45, 48}:
        return "〰"
    if weather_code in {51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82}:
        return "☂"
    if weather_code in {71, 73, 75, 77, 85, 86}:
        return "❄"
    if weather_code in {95, 96, 99}:
        return "ϟ"
    return "•"


@st.fragment(run_every="15s")
def render_market_schedule():
    schedule = get_us_market_schedule()
    hours, seconds = divmod(schedule.seconds_to_event, 3600)
    minutes, seconds = divmod(seconds, 60)
    countdown = f"{hours:02d}:{minutes:02d}:{seconds:02d}"
    st.markdown(
        f'<div class="nova-hud-strip">US EQUITY SCHEDULE / '
        f'{escape(schedule.status)} &nbsp; / &nbsp; '
        f'{escape(schedule.event_label)} {countdown} '
        '<span class="nova-status-badge nova-status-real-time">REAL-TIME</span>'
        '</div>',
        unsafe_allow_html=True,
    )
    st.caption(
        f"Source: New York system clock • updated "
        f"{schedule.current.strftime('%b %d, %I:%M:%S %p %Z')} • "
        "weekday-hours estimate; holidays and special sessions may differ."
    )


def _retry_is_due(session_key):
    retry_at = st.session_state.get(session_key)
    return (
        not retry_at
        or datetime.now(timezone.utc)
        >= datetime.fromisoformat(retry_at).astimezone(timezone.utc)
    )


@st.fragment(run_every="5s")
def render_market_pulse():
    if st.button("REFRESH MARKET INDEX DATA", key="refresh_market_indices"):
        get_market_indices.clear()
        future = st.session_state.get("_market_snapshot_future")
        if future is not None:
            future.cancel()
            st.session_state.pop("_market_snapshot_future", None)
        st.session_state.pop("_market_snapshot_error", None)
        st.session_state.pop("_market_snapshot_retry_at", None)

    future = st.session_state.get("_market_snapshot_future")
    if future is not None and future.done():
        try:
            snapshot = future.result()
        except (MarketDataUnavailable, ValueError, TypeError) as error:
            st.session_state["_market_snapshot_error"] = str(error)
            st.session_state["_market_snapshot_retry_at"] = (
                datetime.now(timezone.utc) + timedelta(seconds=60)
            ).isoformat(timespec="seconds")
        else:
            st.session_state.market_snapshot = snapshot
            st.session_state.market_snapshot_updated_at = datetime.now(
                timezone.utc
            ).isoformat(timespec="seconds")
            if snapshot:
                st.session_state.pop("_market_snapshot_error", None)
                st.session_state.pop("_market_snapshot_retry_at", None)
            else:
                st.session_state["_market_snapshot_error"] = (
                    "The provider returned no usable index prices."
                )
                st.session_state["_market_snapshot_retry_at"] = (
                    datetime.now(timezone.utc) + timedelta(seconds=60)
                ).isoformat(timespec="seconds")
        st.session_state.pop("_market_snapshot_future", None)

    if (
        st.session_state.get("_market_snapshot_future") is None
        and _retry_is_due("_market_snapshot_retry_at")
    ):
        st.session_state["_market_snapshot_requested_at"] = (
            datetime.now(timezone.utc).isoformat(timespec="seconds")
        )
        st.session_state["_market_snapshot_future"] = submit_live_task(
            get_market_indices
        )

    market_snapshot = st.session_state.get("market_snapshot", {})
    if market_snapshot:
        index_columns = st.columns(4)
        for column, (label, quote) in zip(index_columns, market_snapshot.items()):
            with column:
                count_up_metric(
                    label,
                    quote["price"],
                    decimals=2,
                    reduce_motion=reduce_motion_enabled,
                )
                if quote["change_pct"] is not None:
                    column.caption(f'{quote["change_pct"]:+.2f}%')
        latest_index_time = max(
            quote["as_of"] for quote in market_snapshot.values()
        )
        first_quote = next(iter(market_snapshot.values()))
        st.caption(
            f'{escape(str(first_quote["source"]))} • data through '
            f'{escape(str(latest_index_time))} • fetched '
            f'{escape(str(first_quote["fetched_at"] or "time unavailable"))} • '
            f'<span class="nova-status-badge nova-status-historical">HISTORICAL</span>',
            unsafe_allow_html=True,
        )
        if st.session_state.get("_market_snapshot_error"):
            st.warning(
                "The latest index refresh failed; showing the previous "
                f"snapshot. ({st.session_state['_market_snapshot_error']})"
            )
    elif st.session_state.get("_market_snapshot_error"):
        st.warning(
            "Market index data is unavailable: "
            f'{st.session_state["_market_snapshot_error"]}'
        )
        st.caption(
            "Yahoo Finance • request time "
            f'{st.session_state.get("_market_snapshot_requested_at", "unavailable")} • '
            '<span class="nova-status-badge nova-status-historical">HISTORICAL</span>',
            unsafe_allow_html=True,
        )
    else:
        st.caption(
            "Yahoo Finance • request started "
            f'{st.session_state.get("_market_snapshot_requested_at", "just now")} • '
            '<span class="nova-status-badge nova-status-historical">HISTORICAL</span>',
            unsafe_allow_html=True,
        )


def _fetch_watchlist_quotes(symbols):
    prices = get_portfolio_intraday_data(tuple(symbols))
    if prices.empty:
        raise MarketDataUnavailable("No intraday quote data was returned.")

    quotes = []
    for symbol in symbols:
        if symbol not in prices:
            quotes.append({"ticker": symbol, "price": None, "as_of": None})
            continue
        series = prices[symbol].dropna()
        quotes.append({
            "ticker": symbol,
            "price": float(series.iloc[-1]) if not series.empty else None,
            "as_of": pd.Timestamp(series.index[-1]) if not series.empty else None,
        })
    return {
        "quotes": quotes,
        "source": prices.attrs.get("source", "Yahoo Finance"),
        "fetched_at": prices.attrs.get(
            "fetched_at",
            datetime.now(timezone.utc).isoformat(timespec="seconds"),
        ),
    }


@st.fragment(run_every="5s")
def render_watchlist_ticker():
    symbols = tuple(dict.fromkeys([
        *st.session_state.portfolio,
        *st.session_state.radar,
    ]))
    future = st.session_state.get("_watchlist_quote_future")
    future_symbols = st.session_state.get("_watchlist_quote_symbols")
    if future_symbols != symbols:
        if future is not None:
            future.cancel()
        st.session_state.pop("_watchlist_quote_snapshot", None)
        st.session_state.pop("_watchlist_quote_error", None)
        st.session_state.pop("_watchlist_quote_retry_at", None)
        st.session_state["_watchlist_quote_symbols"] = symbols
        st.session_state.pop("_watchlist_quote_future", None)
        future = None

    if future is not None and future.done():
        try:
            snapshot = future.result()
        except (MarketDataUnavailable, ValueError, TypeError) as error:
            st.session_state["_watchlist_quote_error"] = str(error)
            st.session_state["_watchlist_quote_retry_at"] = (
                datetime.now(timezone.utc) + timedelta(seconds=60)
            ).isoformat(timespec="seconds")
            st.session_state.pop("_watchlist_quote_snapshot", None)
        else:
            st.session_state["_watchlist_quote_snapshot"] = snapshot
            st.session_state.pop("_watchlist_quote_error", None)
            st.session_state.pop("_watchlist_quote_retry_at", None)
        st.session_state.pop("_watchlist_quote_future", None)
        future = None

    if (
        symbols and future is None
        and _retry_is_due("_watchlist_quote_retry_at")
    ):
        st.session_state["_watchlist_quote_requested_at"] = (
            datetime.now(timezone.utc).isoformat(timespec="seconds")
        )
        st.session_state["_watchlist_quote_future"] = submit_live_task(
            _fetch_watchlist_quotes,
            symbols,
        )

    snapshot = st.session_state.get("_watchlist_quote_snapshot", {})
    if st.session_state.get("_watchlist_quote_symbols") != symbols:
        snapshot = {}
    if not symbols:
        st.caption("Ticker tape is idle until you add holdings or radar symbols.")
        return
    if snapshot.get("quotes"):
        ticker_parts = []
        for quote in snapshot["quotes"]:
            price_text = (
                f'${quote["price"]:,.2f}'
                if quote["price"] is not None else "DATA UNAVAILABLE"
            )
            ticker_parts.append(
                f'<span class="nova-ticker-item">'
                f'<strong>{escape(quote["ticker"])}</strong> '
                f'{price_text}</span>'
            )
        ticker_text = "".join(ticker_parts)
        animation_phase = datetime.now(timezone.utc).timestamp() % 54
        st.markdown(
            '<div class="nova-headline-rail nova-ticker-rail">'
            f'<div class="nova-headline-track" style="animation-delay:-{animation_phase:.2f}s">'
            f'{ticker_text}{ticker_text}</div></div>',
            unsafe_allow_html=True,
        )
        as_of = max(
            (quote["as_of"] for quote in snapshot["quotes"] if quote["as_of"] is not None),
            default=None,
        )
        st.caption(
            f'{escape(str(snapshot["source"]))} • latest bar '
            f'{escape(str(as_of or "unavailable"))} • '
            f'fetched {escape(str(snapshot["fetched_at"]))} • '
            '<span class="nova-status-badge nova-status-delayed">DELAYED</span> '
            "Free intraday data is not guaranteed to be real-time.",
            unsafe_allow_html=True,
        )
    elif st.session_state.get("_watchlist_quote_error"):
        st.warning(
            "Watchlist quotes are unavailable: "
            f'{st.session_state["_watchlist_quote_error"]}'
        )
        st.caption(
            "Yahoo Finance • request time "
            f'{st.session_state.get("_watchlist_quote_requested_at", "unavailable")} • '
            '<span class="nova-status-badge nova-status-delayed">DELAYED</span>',
            unsafe_allow_html=True,
        )
    else:
        st.caption(
            "Yahoo Finance • request started "
            f'{st.session_state.get("_watchlist_quote_requested_at", "just now")} • '
            '<span class="nova-status-badge nova-status-delayed">DELAYED</span>',
            unsafe_allow_html=True,
        )


@st.fragment(run_every="5s")
def render_naperville_context():
    weather_col, clock_col = st.columns([1.5, 1])
    with clock_col:
        st.markdown(
            '<div class="nova-small">LIVE LOCAL SYSTEM TIME // '
            'SOURCE: BROWSER CLOCK &nbsp; '
            '<span class="nova-status-badge nova-status-real-time">REAL-TIME</span>'
            '</div>',
            unsafe_allow_html=True,
        )
        st.html(
            """<div style="font:700 2rem Rajdhani,sans-serif;color:#38BDF8;line-height:1.05"
                         id="nova-clock-time"></div>
               <div style="font:600 .68rem 'IBM Plex Mono',monospace;color:#8A90C2"
                    id="nova-clock-date"></div>
               <script>
                 const timeNode = document.getElementById("nova-clock-time");
                 const dateNode = document.getElementById("nova-clock-date");
                 const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone || "local";
                 function updateNovaClock() {
                   const now = new Date();
                   timeNode.textContent = new Intl.DateTimeFormat(undefined, {
                     hour: "2-digit", minute: "2-digit", second: "2-digit",
                     hour12: true
                   }).format(now);
                   dateNode.textContent = new Intl.DateTimeFormat(undefined, {
                     weekday: "long", month: "long", day: "2-digit", year: "numeric"
                   }).format(now) + " / " + timezone;
                 }
                 updateNovaClock();
                 window.setInterval(updateNovaClock, 1000);
               </script>""",
            unsafe_allow_javascript=True,
        )

    with weather_col:
        location = st.session_state.get("weather_location", "Naperville, Illinois")
        if st.button("REFRESH WEATHER", key="refresh_local_weather"):
            get_weather_for_location.clear()
            st.session_state.pop("_weather_retry_at", None)
            future = st.session_state.get("_weather_future")
            if future is not None:
                future.cancel()
                st.session_state.pop("_weather_future", None)

        future = st.session_state.get("_weather_future")
        future_location = st.session_state.get("_weather_future_location")
        if future is not None and future_location != location:
            future.cancel()
            st.session_state.pop("_weather_future", None)
            future = None

        if future is not None and future.done():
            try:
                weather_result = future.result()
            except (OSError, RequestException, ValueError, KeyError, TypeError) as error:
                st.session_state.weather_error = str(error)
                st.session_state["_weather_retry_at"] = (
                    datetime.now(timezone.utc) + timedelta(seconds=60)
                ).isoformat(timespec="seconds")
            else:
                st.session_state.weather_data = weather_result
                st.session_state.weather_loaded_location = location
                st.session_state.weather_error = ""
                st.session_state.pop("_weather_retry_at", None)
            st.session_state.pop("_weather_future", None)
            st.session_state.pop("_weather_future_location", None)
            future = None

        weather = st.session_state.get("weather_data")
        if st.session_state.get("weather_loaded_location") != location:
            weather = None
        fetched_at = weather.get("fetched_at") if weather else None
        stale = True
        if fetched_at:
            stale = (
                datetime.now(timezone.utc)
                - datetime.fromisoformat(fetched_at).astimezone(timezone.utc)
            ).total_seconds() >= 600
        retry_at = st.session_state.get("_weather_retry_at")
        retry_allowed = (
            not retry_at
            or datetime.now(timezone.utc)
            >= datetime.fromisoformat(retry_at).astimezone(timezone.utc)
        )
        if future is None and (weather is None or stale) and retry_allowed:
            st.session_state["_weather_request_started_at"] = (
                datetime.now(timezone.utc).isoformat(timespec="seconds")
            )
            st.session_state["_weather_future_location"] = location
            st.session_state["_weather_future"] = submit_live_task(
                get_weather_for_location,
                location,
            )
            future = st.session_state["_weather_future"]

        st.markdown(
            f'<div class="nova-small">LOCAL WEATHER // '
            f'{escape(location.upper())}</div>',
            unsafe_allow_html=True,
        )
        if weather:
            current = weather["current"]
            weather_summary = (
                f'<span class="nova-weather-icon">'
                f'{weather_icon(current["weather_code"])}</span>'
                f'<span class="nova-weather-temp">'
                f'{current["temperature_2m"]:.0f}°F</span>'
                f' &nbsp; {escape(describe_weather_code(current["weather_code"]))}'
            )
            st.markdown(weather_summary, unsafe_allow_html=True)
            fetched_text = pd.Timestamp(weather["fetched_at"]).to_pydatetime()
            fetched_label = fetched_text.astimezone().strftime(
                "%b %d, %I:%M %p %Z"
            )
            provider_time = escape(str(current.get("time", "unavailable")))
            provider_timezone = escape(str(weather.get("timezone", "local time")))
            st.caption(
                f'Open-Meteo • CC BY 4.0 • fetched {fetched_label} • '
                f'provider time {provider_time} {provider_timezone} • '
                '<span class="nova-status-badge nova-status-delayed">DELAYED</span>',
                unsafe_allow_html=True,
            )
            metrics = st.columns(4)
            metrics[0].markdown(
                f'<div class="nova-small">FEELS LIKE</div>'
                f'{current["apparent_temperature"]:.0f}°F',
                unsafe_allow_html=True,
            )
            metrics[1].markdown(
                f'<div class="nova-small">HUMIDITY</div>'
                f'{current["relative_humidity_2m"]:.0f}%',
                unsafe_allow_html=True,
            )
            metrics[2].markdown(
                f'<div class="nova-small">WIND</div>'
                f'{current["wind_speed_10m"]:.0f} mph',
                unsafe_allow_html=True,
            )
            metrics[3].markdown(
                f'<div class="nova-small">PRECIP.</div>'
                f'{current["precipitation"]:.2f} in',
                unsafe_allow_html=True,
            )
            forecast = weather["daily"]
            forecast_columns = st.columns(3)
            for index, day in enumerate(forecast["time"][:3]):
                with forecast_columns[index]:
                    st.markdown(
                        '<div class="nova-weather-day">'
                        f'<strong>{datetime.fromisoformat(day).strftime("%a")}</strong><br>'
                        f'{forecast["temperature_2m_min"][index]:.0f}° / '
                        f'{forecast["temperature_2m_max"][index]:.0f}°<br>'
                        f'{escape(describe_weather_code(forecast["weather_code"][index]))}'
                        '</div>',
                        unsafe_allow_html=True,
                    )
            if st.session_state.get("weather_error"):
                st.warning(
                    "Weather refresh failed; showing the last successful "
                    f"forecast. ({st.session_state.weather_error})"
                )
        elif future is not None:
            st.caption(
                "Open-Meteo • request started "
                f'{st.session_state.get("_weather_request_started_at", "just now")} • '
                '<span class="nova-status-badge nova-status-delayed">DELAYED</span>',
                unsafe_allow_html=True,
            )
        elif st.session_state.get("weather_error"):
            st.warning(
                f'Weather unavailable: {st.session_state.weather_error}'
            )
            st.caption(
                "Open-Meteo • last request "
                f'{st.session_state.get("_weather_request_started_at", "unavailable")} • '
                '<span class="nova-status-badge nova-status-delayed">DELAYED</span>',
                unsafe_allow_html=True,
            )
        else:
            st.caption(
                "Open-Meteo • refresh queued • "
                '<span class="nova-status-badge nova-status-delayed">DELAYED</span>',
                unsafe_allow_html=True,
            )


@st.fragment(run_every="5s")
def render_news_panel():
    category = tile_selector(
        tuple(NEWS_SOURCES),
        key="news_category",
        fragment=True,
    )
    future = st.session_state.get("_news_future")
    future_category = st.session_state.get("_news_future_category")
    if future is not None and future_category != category:
        future.cancel()
        st.session_state.pop("_news_future", None)
        future = None

    refresh = st.button("REFRESH NEWS", key="refresh_news")
    if refresh:
        if future is not None:
            future.cancel()
        clear_news_cache()
        st.session_state.pop("_news_future", None)
        st.session_state[f"_news_loaded_{category}"] = False
        st.session_state.pop(f"_news_retry_at_{category}", None)
        future = None

    if future is not None and future.done():
        try:
            stories = future.result()
        except (RuntimeError, ValueError, RequestException) as error:
            st.session_state[f"_news_error_{category}"] = str(error)
            st.session_state[f"_news_stories_{category}"] = []
            st.session_state[f"_news_retry_at_{category}"] = (
                datetime.now(timezone.utc) + timedelta(seconds=60)
            ).isoformat(timespec="seconds")
        else:
            st.session_state[f"_news_stories_{category}"] = stories
            st.session_state[f"_news_error_{category}"] = ""
            updated_at = last_successful_update(category)
            if stories and updated_at:
                setting_key = f"news_last_success_{category.lower()}"
                updated_text = updated_at.isoformat(timespec="seconds")
                if get_app_setting(setting_key) != updated_text:
                    set_app_setting(setting_key, updated_text)
                st.session_state.pop(f"_news_retry_at_{category}", None)
            elif not stories:
                st.session_state[f"_news_retry_at_{category}"] = (
                    datetime.now(timezone.utc) + timedelta(seconds=60)
                ).isoformat(timespec="seconds")
        st.session_state[f"_news_loaded_{category}"] = True
        st.session_state.pop("_news_future", None)
        st.session_state.pop("_news_future_category", None)
        future = None

    if future is None and _retry_is_due(f"_news_retry_at_{category}"):
        st.session_state["_news_future_category"] = category
        st.session_state[f"_news_request_started_at_{category}"] = (
            datetime.now(timezone.utc).isoformat(timespec="seconds")
        )
        st.session_state["_news_future"] = submit_live_task(
            fetch_news,
            category,
            15,
        )
        future = st.session_state["_news_future"]

    stories = st.session_state.get(f"_news_stories_{category}", [])
    updated_at = last_successful_update(category)
    setting_key = f"news_last_success_{category.lower()}"
    updated_text = (
        updated_at.isoformat(timespec="seconds")
        if updated_at else get_app_setting(setting_key)
    )
    loaded = st.session_state.get(f"_news_loaded_{category}", False)
    if not stories and not loaded:
        sources = ", ".join(
            source["source"] for source in NEWS_SOURCES[category]
        )
        request_started = st.session_state.get(
            f"_news_request_started_at_{category}",
            "just now",
        )
        st.caption(
            f"{sources} • request started "
            f"{request_started} • "
            '<span class="nova-status-badge nova-status-delayed">DELAYED</span>',
            unsafe_allow_html=True,
        )
        return
    if not stories:
        last_success = (
            pd.Timestamp(updated_text).to_pydatetime().astimezone().strftime(
                "%b %d, %I:%M %p %Z"
            )
            if updated_text else "not available yet"
        )
        error = (
            st.session_state.get(f"_news_error_{category}")
            or last_news_error(category)
        )
        details = f" {escape(error)}" if error else ""
        sources = escape(", ".join(
            source["source"] for source in NEWS_SOURCES[category]
        ))
        st.markdown(
            '<div class="nova-news-unavailable"><strong>News unavailable</strong>'
            f'<br>{escape(category)} headlines could not be loaded.{details}'
            f'<br><span>{sources} • Last successful update: '
            f'{escape(last_success)}</span> '
            '<span class="nova-status-badge nova-status-delayed">DELAYED</span></div>',
            unsafe_allow_html=True,
        )
        return

    news_columns = st.columns(3)
    for index, story in enumerate(stories):
        title = escape(story["title"])
        source = escape(story["source"])
        link = escape(story["link"], quote=True)
        age = escape(relative_time(story["published"]))
        with news_columns[index % len(news_columns)]:
            st.markdown(
                f'<a class="nova-news-card" href="{link}" target="_blank" '
                f'rel="noopener noreferrer">{title}'
                f'<span class="nova-news-meta">{source} &nbsp; / &nbsp; '
                f'{age}</span></a>',
                unsafe_allow_html=True,
            )

    last_updated = (
        pd.Timestamp(updated_text).to_pydatetime().astimezone().strftime(
            "%b %d, %I:%M %p %Z"
        )
        if updated_text else "time unavailable"
    )
    st.caption(
        f"RSS sources: {', '.join(source['source'] for source in NEWS_SOURCES[category])} "
        f"• Last updated: {last_updated} • "
        '<span class="nova-status-badge nova-status-delayed">DELAYED</span>',
        unsafe_allow_html=True,
    )


# -----------------------------------------
# PORTFOLIO CONFIGURATION
# -----------------------------------------

if "portfolio" not in st.session_state:
    st.session_state.portfolio = {}

if "radar" not in st.session_state:
    st.session_state.radar = []

persisted_holdings = load_persisted_holdings()
persisted_transactions = get_transactions()
transaction_share_totals = {}
for _transaction in persisted_transactions:
    _direction = 1 if _transaction["type"] == "BUY" else -1
    transaction_share_totals[_transaction["ticker"]] = (
        transaction_share_totals.get(_transaction["ticker"], 0.0)
        + _direction * _transaction["shares"]
    )
if "weather_location" not in st.session_state:
    st.session_state.weather_location = get_app_setting(
        "weather_location", "Naperville, Illinois"
    )
st.session_state.portfolio = {
    ticker: holding["shares"] for ticker, holding in persisted_holdings.items()
}
for _ticker, _shares in transaction_share_totals.items():
    if _shares > 0:
        st.session_state.portfolio.setdefault(_ticker, _shares)
st.session_state.radar = get_radar_tickers()

if "asset_command" not in st.session_state:
    st.session_state.asset_command = ""
if "active_page" not in st.session_state:
    st.session_state.active_page = "Command Center"

pages = [
    ("Command Center", "⌂\nCOMMAND"),
    ("Stock Intelligence", "◉\nSTOCKS"),
    ("Market Screener", "▤\nSCREENER"),
    ("Backtesting Lab", "↗\nBACKTEST"),
    ("Galaxy Radar", "◎\nRADAR"),
    ("Portfolio Analytics", "◈\nPORTFOLIO"),
    ("System Information", "⚙\nSYSTEM")
]
if st.session_state.active_page not in {page_name for page_name, _ in pages}:
    st.session_state.active_page = "Command Center"

st.markdown(
    '<div class="nova-command-header">'
    '<div class="nova-command-brand"><span>✦</span> NOVA '
    '<span>//</span> COMMAND DECK</div>'
    '<div class="nova-spectrum" aria-label="Animated system activity">'
    + "".join("<span></span>" for _ in range(13))
    + '</div></div>',
    unsafe_allow_html=True
)

voice_col, voice_status_col = st.columns([1.1, 2])
with voice_col:
    voice_result = voice_component(
        key="nova_voice_control",
        default={"status": "idle", "transcript": ""}
    )
with voice_status_col:
    st.markdown(
        '<div class="nova-small">VOICE LINK / CLICK MIC TO SPEAK</div>'
        '<div class="nova-console-note">Say a page name to navigate, or speak '
        'a company or ticker. Browser microphone permission is required.</div>',
        unsafe_allow_html=True
    )
if not isinstance(voice_result, dict):
    voice_result = {"status": "idle", "transcript": ""}
transcript = voice_result.get("transcript", "")
voice_notice = ""
if transcript and transcript != st.session_state.get("last_voice_transcript"):
    st.session_state.last_voice_transcript = transcript
    action, value = parse_voice_command(
        transcript, st.session_state.active_page
    )
    if action == "navigate":
        st.session_state.active_page = value
        voice_notice = f"Voice command opened {value}."
    elif action == "research":
        st.session_state.active_page = "Stock Intelligence"
        st.session_state.stock_search_query = value.upper()
        st.session_state.stock_analysis = None
        st.session_state.voice_research_pending = True
        voice_notice = f"Research request opened for {value.upper()}."
    else:
        st.session_state.active_page = "Command Center"
        st.session_state.asset_command = value
        voice_notice = f"Voice input captured: “{value}”"

# -----------------------------------------
# CONTROL-DECK NAVIGATION
# -----------------------------------------

if voice_result.get("status") == "error":
    st.warning(
        "Voice recognition could not start. Check microphone permission and "
        f"browser support. ({voice_result.get('message', 'unknown error')})"
    )
elif voice_notice:
    st.caption(voice_notice)

with st.container(key="nova-nav-console"):
    st.markdown(
        '<div class="nova-nav-label">NOVA MODULES / SELECT A DESTINATION</div>',
        unsafe_allow_html=True
    )
    tile_selector(pages, key="active_page")

page = st.session_state.active_page

# -----------------------------------------
# COMMAND CENTER
# -----------------------------------------

if page == "Command Center":

    st.markdown('<p class="nova-eyebrow">NOVA // MARKET INTELLIGENCE SYSTEM</p>', unsafe_allow_html=True)
    st.title("NOVA / Command Center")
    st.markdown(
        '<div class="nova-terminal-bar">'
        '<span>TERMINAL / MARKET RESEARCH</span>'
        '<span><strong>LOCAL TIME / BROWSER CLOCK</strong></span>'
        '</div>',
        unsafe_allow_html=True
    )
    st.markdown(
        '<div class="nova-hud-strip">NOVA ONLINE &nbsp; / &nbsp; '
        'YAHOO FINANCE DATA / ON DEMAND &nbsp; / &nbsp; RESEARCH MODE &nbsp; / &nbsp; '
        'NO TRADE EXECUTION</div>',
        unsafe_allow_html=True
    )
    st.markdown('<div class="nova-panel"><strong>MARKET RESEARCH CONSOLE</strong><br>'
                'Discover an asset, inspect its signals, or scan a custom universe.</div>',
                unsafe_allow_html=True)

    render_naperville_context()

    st.subheader("Market Pulse / Major Indices")
    render_market_pulse()
    render_market_schedule()
    st.subheader("Watchlist / Portfolio Quote Tape")
    render_watchlist_ticker()

    st.markdown("### SYSTEM STATUS")

    col1, col2, col3 = st.columns(3)

    col1.metric("Research Modules", str(len(pages)))
    col2.metric("Portfolio Assets", len(st.session_state.portfolio))
    col3.metric("Radar Assets", len(st.session_state.radar))

    portfolio_symbols = ", ".join(
        escape(symbol) for symbol in st.session_state.portfolio
    ) or "No holdings configured"
    radar_symbols = ", ".join(
        escape(symbol) for symbol in st.session_state.radar
    ) or "Radar is waiting for assets"
    left_panel, reactor_panel, right_panel = st.columns([1, 1.2, 1])
    with left_panel:
        st.markdown(
            '<div class="nova-console-panel">'
            '<div class="nova-console-title">Signal channels / 01</div>'
            '<div class="nova-console-row"><span>PRICE HISTORY</span><strong>ON DEMAND</strong></div>'
            '<div class="nova-console-row"><span>MARKET SCREENER</span><strong>READY</strong></div>'
            '<div class="nova-console-row"><span>HEADLINE FEEDS</span><strong>RSS</strong></div>'
            '<div class="nova-console-row"><span>VOICE LINK</span><strong>CLICK TO START</strong></div>'
            '<div class="nova-console-note">Research tools only. Data availability '
            'depends on the external providers.</div>'
            '</div>',
            unsafe_allow_html=True
        )
    with reactor_panel:
        st.markdown(
            '<div class="nova-orbit-wrap"><div class="nova-reactor">'
            '<div class="nova-reactor-label top">NOVA / COMMAND DECK</div>'
            '<div class="nova-reactor-core">NOVA</div>'
            '<div class="nova-reactor-label bottom">MARKET // RESEARCH</div>'
            '</div></div>',
            unsafe_allow_html=True
        )
    with right_panel:
        st.markdown(
            '<div class="nova-console-panel">'
            '<div class="nova-console-title">Active watch / 02</div>'
            f'<div class="nova-console-row"><span>PORTFOLIO</span>'
            f'<strong>{len(st.session_state.portfolio):02d} ASSETS</strong></div>'
            f'<div class="nova-watchlist">{portfolio_symbols}</div>'
            f'<div class="nova-console-row"><span>GALAXY RADAR</span>'
            f'<strong>{len(st.session_state.radar):02d} SIGNALS</strong></div>'
            f'<div class="nova-watchlist">{radar_symbols}</div>'
            '</div>',
            unsafe_allow_html=True
        )

    st.divider()

    st.subheader("Voice / Asset Discovery")
    st.caption(
        "Use the command-deck microphone for ticker lookup or say a page "
        "name such as “market screener” to navigate. Microphone starts only "
        "after your click and requires browser permission."
    )
    if voice_notice:
        st.info(voice_notice)
    command = st.text_input(
        "Enter a company name or ticker",
        placeholder="Example: NVIDIA, AAPL, Microsoft...",
        key="asset_command"
    )

    if st.button("RESOLVE ASSET", use_container_width=True):
        if command:
            try:
                match = discover_stock(command)
            except RuntimeError as error:
                st.error(str(error))
            else:
                if match:
                    st.session_state.selected_ticker = match["symbol"]
                    st.session_state.selected_name = (
                        match.get("longname")
                        or match.get("shortname")
                        or match["symbol"]
                    )
                    st.success(
                        f"Resolved: {st.session_state.selected_name} "
                        f"({match['symbol']})"
                    )
                    st.info("Open Stock Intelligence to inspect the asset.")
                else:
                    st.error("No matching listed stock or ETF was found.")

    st.divider()

    st.subheader("Portfolio Watchlist")

    portfolio_table = pd.DataFrame([
        {"Ticker": ticker, "Shares": shares}
        for ticker, shares in st.session_state.portfolio.items()
    ])

    st.dataframe(portfolio_table, use_container_width=True, hide_index=True)
    if st.button("LOAD HOLDINGS / RADAR MOVERS", key="load_watchlist_movers"):
        mover_rows = []
        for symbol in dict.fromkeys(
            [*st.session_state.portfolio, *st.session_state.radar]
        ):
            try:
                history = get_stock_data(symbol, "5d")
                if len(history) > 1:
                    prior = float(history["Close"].iloc[-2])
                    latest = float(history["Close"].iloc[-1])
                    mover_rows.append({
                        "Ticker": symbol,
                        "Latest Price": latest,
                        "Change (%)": (latest / prior - 1) * 100 if prior else np.nan,
                        "Last Updated": str(history.index[-1]),
                    })
            except Exception:
                continue
        st.session_state.command_movers = mover_rows
    movers = st.session_state.get("command_movers", [])
    if movers:
        st.dataframe(
            pd.DataFrame(movers).sort_values("Change (%)", ascending=False),
            hide_index=True,
            use_container_width=True,
            column_config={
                "Latest Price": st.column_config.NumberColumn(format="$%.2f"),
                "Change (%)": st.column_config.NumberColumn(format="%.2f%%"),
            },
        )
        st.caption("Movers are limited to your saved holdings and radar assets; values use available historical market data.")
    st.divider()
    st.subheader("Live Market News")
    render_news_panel()
    st.markdown(
        '<div class="nova-small">COMMAND DECK &nbsp; • &nbsp; '
        'STOCK INTELLIGENCE &nbsp; • &nbsp; MARKET SCREENER &nbsp; • &nbsp; '
        'BACKTESTING &nbsp; • &nbsp; GALAXY RADAR &nbsp; • &nbsp; '
        'PORTFOLIO &nbsp; • &nbsp; SYSTEM SETTINGS</div>',
        unsafe_allow_html=True
    )

# -----------------------------------------
# STOCK INTELLIGENCE
# -----------------------------------------

elif page == "Stock Intelligence":

    st.markdown('<p class="nova-eyebrow">NOVA // ASSET ANALYSIS</p>', unsafe_allow_html=True)
    st.title("Stock Intelligence")
    st.caption("PRICE ACTION / TREND / MOMENTUM / RISK")

    if "stock_search_query" not in st.session_state:
        st.session_state.stock_search_query = st.session_state.get(
            "selected_ticker", "NVDA"
        )
    query = st.text_input("Company name or ticker", key="stock_search_query")
    period = st.selectbox(
        "Chart period",
        ["1d", "1w", "1mo", "3mo", "6mo", "1y", "5y"],
        index=5,
        key="stock_chart_period",
    )

    voice_research_pending = bool(
        st.session_state.pop("voice_research_pending", False)
    )
    if st.button("ANALYZE ASSET", use_container_width=True) or voice_research_pending:
        st.session_state.stock_analysis = None
        if not query.strip():
            st.warning("Enter a company name or ticker.")
        else:
            try:
                match = discover_stock(query)
                if match:
                    st.session_state.stock_analysis = {
                        "query": query.strip().casefold(),
                        "ticker": match["symbol"],
                        "name": match.get("longname") or match.get("shortname") or match["symbol"],
                    }
                    st.session_state.selected_ticker = match["symbol"]
                else:
                    st.error("Could not identify that stock. Try its ticker symbol.")
            except Exception as error:
                st.error(f"Asset lookup failed: {error}")

    analysis = st.session_state.get("stock_analysis")
    if analysis and analysis["query"] == query.strip().casefold():
        ticker = analysis["ticker"]
        try:
            data = get_stock_data(ticker, "1y")
            chart_data = get_chart_data(ticker, period)
        except Exception as error:
            data, chart_data = pd.DataFrame(), pd.DataFrame()
            st.error(f"Market data request failed: {error}")

        if data.empty:
            st.error("No usable historical price data was returned by the configured providers.")
        else:
            metrics = calculate_metrics(data)
            st.success(f"{analysis['name']} ({ticker})")
            a, b, c = st.columns(3)
            a.metric("Latest Available Price", f"${metrics['Latest Price']:,.2f}")
            b.metric("1-Year Historical Return", f"{metrics['Total Return']:.2f}%")
            c.metric("Annualized Return (CAGR)", f"{metrics['CAGR']:.2f}%")

            d, e, f = st.columns(3)
            d.metric("Day Change", f"{metrics['Daily Change']:.2f}%")
            e.metric("1-Month Return", f"{metrics['1M Return']:.2f}%")
            f.metric("RSI (14)", f"{metrics['RSI (14)']:.1f}")

            g, h, i = st.columns(3)
            g.metric("Annualized Volatility", f"{metrics['Volatility']:.2f}%")
            h.metric("Sharpe Ratio", f"{metrics['Sharpe']:.2f}")
            i.metric("Sortino Ratio", f"{metrics['Sortino']:.2f}")

            j, k, l = st.columns(3)
            j.metric("Maximum Drawdown", f"{metrics['Max Drawdown']:.2f}%")
            j.caption("Calculated from the last year of available data.")
            k.metric("52-Week Range", f"${metrics['52W Low']:,.2f} – ${metrics['52W High']:,.2f}")
            l.metric("From 52-Week High", f"{metrics['From 52W High']:.2f}%")

            latest = data.iloc[-1]
            indicators = st.columns(4)
            indicators[0].metric("EMA (20)", f"${latest['EMA20']:,.2f}")
            indicators[1].metric("SMA (50)", f"${latest['SMA50']:,.2f}")
            indicators[2].metric("SMA (200)", f"${latest['SMA200']:,.2f}")
            indicators[3].metric("MACD", f"{latest['MACD']:.3f}")

            if not chart_data.empty:
                st.plotly_chart(price_chart(chart_data, ticker), use_container_width=True)
                st.plotly_chart(momentum_chart(chart_data, ticker), use_container_width=True)
                if "Volume" in chart_data:
                    st.plotly_chart(volume_chart(chart_data, ticker), use_container_width=True)
                st.caption(
                    f'Chart period: {period} • '
                    f'{chart_data.attrs.get("source", "Unknown provider")} • '
                    f'{chart_data.attrs.get("timing", "HISTORICAL")} • latest point '
                    f"{chart_data.index[-1]} (provider timestamps may be delayed)."
                )
            else:
                st.info(f"No chart data was returned for the selected {period} period.")

            fundamental_col, radar_col = st.columns([1.3, 1])
            with fundamental_col:
                st.subheader("Company Fundamentals")
                if st.button("LOAD AVAILABLE FUNDAMENTALS", key="load_fundamentals"):
                    try:
                        st.session_state.fundamental_data = get_company_fundamentals(ticker)
                        st.session_state.fundamental_ticker = ticker
                        st.session_state.fundamental_loaded_at = datetime.now().astimezone().isoformat(timespec="seconds")
                    except MarketDataUnavailable as error:
                        st.session_state.fundamental_data = {}
                        st.warning(f"Fundamentals are unavailable: {error}")
                if st.session_state.get("fundamental_ticker") == ticker:
                    fundamentals = st.session_state.get("fundamental_data", {})
                    fundamental_rows = []
                    for label, value in fundamentals.items():
                        if value is None:
                            display = "Unavailable"
                        elif label in {
                            "EPS growth", "Revenue growth", "Profit margin",
                            "Dividend yield", "Return on equity", "Return on assets",
                        }:
                            display = f"{value * 100:.2f}%" if isinstance(value, (int, float)) else "Unavailable"
                        elif label == "Market capitalization" or label == "Revenue (TTM)":
                            display = f"${value:,.0f}" if isinstance(value, (int, float)) else "Unavailable"
                        elif label in {"Trailing P/E", "Forward P/E", "EPS (TTM)", "Analyst target (mean)", "52-week high", "52-week low", "Debt / equity"}:
                            display = f"{value:,.2f}" if isinstance(value, (int, float)) else "Unavailable"
                        else:
                            display = str(value)
                        fundamental_rows.append({"Metric": label, "Value": display})
                    if fundamental_rows:
                        st.dataframe(pd.DataFrame(fundamental_rows), hide_index=True, use_container_width=True)
                        st.caption(
                            "Source: Yahoo Finance company profile • retrieved "
                            f"{st.session_state.get('fundamental_loaded_at', 'time unavailable')}. "
                            "Unavailable means the provider did not supply the metric."
                        )
                else:
                    st.caption("Company metrics load on request; some may be unavailable from the provider.")
            with radar_col:
                st.subheader("Galaxy Radar")
                if st.button("ADD TO GALAXY RADAR", key="add_analyzed_asset"):
                    add_radar_item(ticker)
                    st.session_state.radar = get_radar_tickers()
                    st.success(f"{ticker} saved to the persistent radar watchlist.")

            st.caption(
                f'Price history source: {data.attrs.get("source", "Unknown provider")} • '
                f'{data.attrs.get("timing", "HISTORICAL")} • last daily data point '
                f"{data.index[-1].date()}. Historical measurements are not predictions."
            )

# -----------------------------------------
# MARKET SCREENER
# -----------------------------------------

elif page == "Market Screener":

    st.markdown('<p class="nova-eyebrow">NOVA // MARKET SCAN</p>', unsafe_allow_html=True)
    st.title("Market Screener")
    st.caption(
        "Combine company fundamentals with historical price, liquidity, "
        "momentum, and risk filters across a custom ticker universe."
    )

    try:
        saved_screens = json.loads(get_app_setting("saved_screens", "{}"))
        if not isinstance(saved_screens, dict):
            raise ValueError("Saved screener configurations must be an object.")
    except (json.JSONDecodeError, TypeError, ValueError) as error:
        saved_screens = {}
        st.error(f"Saved screener configurations could not be loaded: {error}")

    config_notice = st.session_state.pop("screen_config_notice", "")
    if config_notice:
        st.success(config_notice)

    saved_names = sorted(
        name for name, config in saved_screens.items()
        if isinstance(name, str) and isinstance(config, dict)
    )
    config_col, load_col, delete_col = st.columns([3, 1, 1])
    selected_config = config_col.selectbox(
        "Saved screening configurations",
        ["Select a saved configuration", *saved_names],
        key="saved_screen_choice",
    )
    if load_col.button(
        "LOAD",
        key="load_screen_config",
        disabled=selected_config == "Select a saved configuration",
    ):
        for key in SCREENER_CONFIG_KEYS:
            if key in saved_screens[selected_config]:
                st.session_state[key] = saved_screens[selected_config][key]
        st.rerun()
    if delete_col.button(
        "DELETE",
        key="delete_screen_config",
        disabled=selected_config == "Select a saved configuration",
    ):
        del saved_screens[selected_config]
        set_app_setting("saved_screens", json.dumps(saved_screens))
        st.session_state.screen_config_notice = (
            f"Deleted saved configuration: {selected_config}."
        )
        st.rerun()

    for key, default in SCREENER_CONFIG_DEFAULTS.items():
        st.session_state.setdefault(key, default)

    universe = st.text_input(
        "Ticker universe",
        key="screener_universe",
        help="Enter comma-separated stock or ETF tickers. Screening is limited to this list."
    )

    with st.expander("Screening criteria", expanded=True):
        first, second, third = st.columns(3)
        min_price = first.number_input(
            "Minimum price ($)", min_value=0.0, step=5.0,
            key="screener_min_price",
        )
        min_avg_volume = second.number_input(
            "Minimum average daily volume",
            min_value=0,
            step=100_000,
            key="screener_min_avg_volume",
        )
        min_dollar_volume = third.number_input(
            "Minimum average dollar volume ($)",
            min_value=0,
            step=1_000_000,
            key="screener_min_dollar_volume",
        )
        fourth, fifth, sixth = st.columns(3)
        rsi_min, rsi_max = fourth.slider(
            "RSI (14) range",
            min_value=0,
            max_value=100,
            key="screener_rsi_range",
        )
        min_one_month_return = fifth.number_input(
            "Minimum 1-month return (%)",
            step=5.0,
            key="screener_min_one_month_return",
        )
        min_three_month_return = sixth.number_input(
            "Minimum 3-month return (%)",
            step=5.0,
            key="screener_min_three_month_return",
        )
        seventh, eighth, ninth = st.columns(3)
        max_volatility = seventh.number_input(
            "Maximum annualized volatility (%)",
            min_value=0.0,
            step=10.0,
            key="screener_max_volatility",
        )
        min_relative_volume = eighth.number_input(
            "Minimum relative volume",
            min_value=0.0,
            step=0.1,
            key="screener_min_relative_volume",
        )
        max_atr = ninth.number_input(
            "Maximum ATR (14) / price (%)",
            min_value=0.0,
            step=1.0,
            key="screener_max_atr",
        )
        tenth, eleventh, twelfth, thirteenth = st.columns(4)
        require_sma20 = tenth.checkbox(
            "Price above 20-day average", key="screener_require_sma20"
        )
        require_sma50 = eleventh.checkbox(
            "Price above 50-day average", key="screener_require_sma50"
        )
        require_sma200 = twelfth.checkbox(
            "Price above 200-day average", key="screener_require_sma200"
        )
        require_macd = thirteenth.checkbox(
            "MACD bullish", key="screener_require_macd"
        )
        limit_beta = st.checkbox(
            "Limit beta versus SPY", key="screener_limit_beta"
        )
        if limit_beta:
            beta_min, beta_max = st.slider(
                "Beta range",
                min_value=-2.0,
                max_value=4.0,
                step=0.1,
                key="screener_beta_range",
            )
        else:
            beta_min, beta_max = (0.0, 2.0)
        sort_by = st.selectbox(
            "Rank results by",
            ["3M (%)", "1M (%)", "1Y (%)", "RSI (14)", "Rel. Volume",
             "Avg $ Volume (20D)", "Beta vs SPY", "Max Drawdown (%)",
             "Market Cap ($B)", "P/E", "Revenue growth (%)"],
            key="screener_sort_by",
        )
        ascending = st.checkbox(
            "Sort low to high", key="screener_ascending"
        )
        st.markdown("#### Fundamental & additional filters")
        st.caption(
            "Yahoo Finance company-profile data is optional and may be unavailable. "
            "An active filter excludes assets where its value is missing."
        )
        filter_options = [
            "— Off —",
            "Market cap ($B)",
            "Share price ($)",
            "Trailing P/E",
            "Forward P/E",
            "EPS growth (%)",
            "Revenue growth (%)",
            "Dividend yield (%)",
            "Debt / equity (%)",
            "Profit margin (%)",
            "Return on equity (%)",
            "Return on assets (%)",
            "Relative strength / RSI (14)",
            "Average trading volume (20D)",
        ]
        field_columns = {
            "Market cap ($B)": "Market Cap ($B)",
            "Share price ($)": "Price ($)",
            "Trailing P/E": "P/E",
            "Forward P/E": "Forward P/E",
            "EPS growth (%)": "EPS growth (%)",
            "Revenue growth (%)": "Revenue growth (%)",
            "Dividend yield (%)": "Dividend yield (%)",
            "Debt / equity (%)": "Debt / equity (%)",
            "Profit margin (%)": "Profit margin (%)",
            "Return on equity (%)": "Return on equity (%)",
            "Return on assets (%)": "Return on assets (%)",
            "Relative strength / RSI (14)": "RSI (14)",
            "Average trading volume (20D)": "Avg Volume (20D)",
        }
        filter_criteria = []
        for filter_index in range(SCREENER_FILTER_COUNT):
            fields = st.columns([2.2, 1.1, 1, 1])
            field = fields[0].selectbox(
                f"Metric {filter_index + 1}",
                filter_options,
                key=f"screener_filter_{filter_index}_field",
            )
            operator = fields[1].selectbox(
                "Condition",
                ["≥", "≤", "Between"],
                key=f"screener_filter_{filter_index}_operator",
            )
            lower = fields[2].number_input(
                "Threshold",
                key=f"screener_filter_{filter_index}_lower",
            )
            upper = fields[3].number_input(
                "Upper bound",
                key=f"screener_filter_{filter_index}_upper",
            )
            if field != "— Off —":
                filter_criteria.append({
                    "field": field_columns[field],
                    "operator": operator,
                    "lower": lower,
                    "upper": upper,
                })
        sector_filter_col, industry_filter_col = st.columns(2)
        sector_contains = sector_filter_col.text_input(
            "Sector contains",
            key="screener_sector",
            placeholder="Optional",
        )
        industry_contains = industry_filter_col.text_input(
            "Industry contains",
            key="screener_industry",
            placeholder="Optional",
        )

    save_name_col, save_config_col = st.columns([3, 1])
    save_name = save_name_col.text_input(
        "Save current screening configuration as",
        key="screener_save_name",
        placeholder="e.g. Large-cap growth",
    )
    if save_config_col.button("SAVE CONFIGURATION", key="save_screen_config"):
        clean_name = save_name.strip()
        if not clean_name:
            st.error("Enter a name for this screening configuration.")
        else:
            saved_screens[clean_name[:100]] = {
                key: st.session_state.get(key)
                for key in SCREENER_CONFIG_KEYS
                if key in st.session_state
            }
            set_app_setting("saved_screens", json.dumps(saved_screens))
            st.session_state.screen_config_notice = (
                f"Saved screening configuration: {clean_name[:100]}."
            )
            st.rerun()

    if st.button("RUN MARKET SCAN", use_container_width=True):
        tickers = list(dict.fromkeys(
            ticker.strip().upper()
            for ticker in universe.split(",")
            if ticker.strip()
        ))

        if not tickers:
            st.error("Enter at least one ticker to scan.")
        else:
            screen_rows = []
            unavailable = []
            try:
                benchmark_data = get_stock_data("SPY", "1y")
            except Exception as error:
                benchmark_data = pd.DataFrame()
                st.warning(f"SPY benchmark data is unavailable: {error}")
            benchmark_returns = (
                benchmark_data["Returns"] if not benchmark_data.empty else None
            )
            progress = st.progress(0, text="Scanning ticker universe...")

            for index, ticker in enumerate(tickers):
                try:
                    result = screen_ticker(ticker, benchmark_returns)
                    if result is None:
                        unavailable.append(f"{ticker} (no usable history)")
                    else:
                        screen_rows.append(result)
                except Exception as error:
                    unavailable.append(f"{ticker} ({error})")
                progress.progress(
                    (index + 1) / len(tickers),
                    text=f"Scanning {ticker} ({index + 1}/{len(tickers)})"
                )

            progress.empty()

            if screen_rows:
                results = pd.DataFrame(screen_rows)
                filtered = results[
                    (results["Price ($)"] >= min_price)
                    & (results["Avg Volume (20D)"] >= min_avg_volume)
                    & (results["Avg $ Volume (20D)"] >= min_dollar_volume)
                    & results["RSI (14)"].between(rsi_min, rsi_max)
                    & (results["1M (%)"] >= min_one_month_return)
                    & (results["3M (%)"] >= min_three_month_return)
                    & (results["Volatility (%)"] <= max_volatility)
                    & (results["Rel. Volume"] >= min_relative_volume)
                    & (results["ATR (14) (%)"] <= max_atr)
                ]
                try:
                    filtered = apply_screener_filters(
                        filtered,
                        filter_criteria,
                        sector_contains,
                        industry_contains,
                    )
                except ValueError as error:
                    st.error(f"Additional screener filters could not be applied: {error}")
                    filtered = results.iloc[0:0]
                if limit_beta:
                    filtered = filtered[
                        filtered["Beta vs SPY"].between(beta_min, beta_max)
                    ]
                if require_sma20:
                    filtered = filtered[filtered["Above SMA20"]]
                if require_sma50:
                    filtered = filtered[filtered["Above SMA50"]]
                if require_sma200:
                    filtered = filtered[filtered["Above SMA200"]]
                if require_macd:
                    filtered = filtered[filtered["MACD Bullish"]]

                st.markdown(
                    f"**{len(filtered)} of {len(results)} assets match** "
                    f"the active criteria."
                )
                st.dataframe(
                    filtered.sort_values(sort_by, ascending=ascending, na_position="last"),
                    use_container_width=True,
                    hide_index=True,
                    column_config={
                        "Price ($)": st.column_config.NumberColumn(format="$%.2f"),
                        "Market Cap ($B)": st.column_config.NumberColumn(format="$%.2fB"),
                        "P/E": st.column_config.NumberColumn(format="%.2f"),
                        "Forward P/E": st.column_config.NumberColumn(format="%.2f"),
                        "EPS growth (%)": st.column_config.NumberColumn(format="%.2f%%"),
                        "Revenue growth (%)": st.column_config.NumberColumn(format="%.2f%%"),
                        "Dividend yield (%)": st.column_config.NumberColumn(format="%.2f%%"),
                        "Debt / equity (%)": st.column_config.NumberColumn(format="%.2f"),
                        "Profit margin (%)": st.column_config.NumberColumn(format="%.2f%%"),
                        "Return on equity (%)": st.column_config.NumberColumn(format="%.2f%%"),
                        "Return on assets (%)": st.column_config.NumberColumn(format="%.2f%%"),
                        "Day (%)": st.column_config.NumberColumn(format="%.2f%%"),
                        "1M (%)": st.column_config.NumberColumn(format="%.2f%%"),
                        "3M (%)": st.column_config.NumberColumn(format="%.2f%%"),
                        "6M (%)": st.column_config.NumberColumn(format="%.2f%%"),
                        "1Y (%)": st.column_config.NumberColumn(format="%.2f%%"),
                        "RSI (14)": st.column_config.NumberColumn(format="%.1f"),
                        "Volatility (%)": st.column_config.NumberColumn(format="%.2f%%"),
                        "Avg Volume (20D)": st.column_config.NumberColumn(format="%,.0f"),
                        "Avg $ Volume (20D)": st.column_config.NumberColumn(format="$%,.0f"),
                        "Rel. Volume": st.column_config.NumberColumn(format="%.2fx"),
                        "From 52W High (%)": st.column_config.NumberColumn(format="%.2f%%"),
                        "From 52W Low (%)": st.column_config.NumberColumn(format="%.2f%%"),
                        "ATR (14) (%)": st.column_config.NumberColumn(format="%.2f%%"),
                        "Max Drawdown (%)": st.column_config.NumberColumn(format="%.2f%%"),
                        "Beta vs SPY": st.column_config.NumberColumn(format="%.2f"),
                        "Price vs SMA20 (%)": st.column_config.NumberColumn(format="%.2f%%"),
                        "Price vs SMA50 (%)": st.column_config.NumberColumn(format="%.2f%%"),
                        "Price vs SMA200 (%)": st.column_config.NumberColumn(format="%.2f%%")
                    }
                )
                st.caption(
                    "Price history uses configured market data providers; company "
                    "profiles use Yahoo Finance. Price date and profile lookup time "
                    "are shown per row; profiles may be cached for up to 15 minutes. "
                    "Missing metrics are unavailable."
                )
                if filtered.empty:
                    st.info("No assets match all selected criteria.")
            else:
                st.error("No usable market data was returned for the entered tickers.")

            if unavailable:
                st.warning(f"Skipped tickers with unavailable data: {', '.join(unavailable)}")

    st.caption(
        "Scan universe is user-defined. Metrics use recent historical data; "
        "beta is estimated against SPY and these screens are not investment advice."
    )

# -----------------------------------------
# GALAXY RADAR
# -----------------------------------------

elif page == "Galaxy Radar":

    st.title("Galaxy Intelligence Radar")
    st.caption("DISCOVERED ASSETS / RESEARCH WATCHLIST")

    new_ticker = st.text_input(
        "Add a company or ticker",
        placeholder="Example: AMD"
    )

    if st.button("DISCOVER AND ADD"):
        try:
            match = discover_stock(new_ticker)
            if match:
                ticker = match["symbol"]
                add_radar_item(ticker)
                st.session_state.radar = get_radar_tickers()
                st.success(
                    f"{match.get('longname') or match.get('shortname')} "
                    f"({ticker}) saved to the radar."
                )
            else:
                st.error("No matching stock found.")
        except Exception as error:
            st.error(f"Asset search failed: {error}")

    if st.session_state.radar:
        radar_rows = []
        radar_points = []
        radar_errors = []
        for ticker in st.session_state.radar:
            try:
                data = get_stock_data(ticker, "1y")
                if data.empty:
                    radar_errors.append(f"{ticker}: no current price history")
                    radar_rows.append({
                        "Ticker": ticker,
                        "Latest Price": None,
                        "Day Change (%)": None,
                        "1Y Return (%)": None,
                        "Volatility (%)": None,
                        "Sharpe": None,
                        "Last Updated": "unavailable",
                        "Status": "DATA UNAVAILABLE",
                    })
                    continue
                metrics = calculate_metrics(data)
                radar_rows.append({
                    "Ticker": ticker,
                    "Latest Price": metrics["Latest Price"],
                    "Day Change (%)": metrics["Daily Change"],
                    "1Y Return (%)": metrics["Total Return"],
                    "Volatility (%)": metrics["Volatility"],
                    "Sharpe": metrics["Sharpe"],
                    "Last Updated": str(data.index[-1]),
                    "Status": "Available",
                })
                daily_angle = np.radians((metrics["Daily Change"] + 10) * 18)
                distance = 18 + min(abs(metrics["Total Return"]), 80) / 100 * 28
                radar_points.append(
                    f'<span class="nova-radar-point" title="{escape(ticker)} / '
                    f'day {metrics["Daily Change"]:+.2f}% / '
                    f'1Y {metrics["Total Return"]:+.2f}%" '
                    f'style="left:{50 + distance * np.sin(daily_angle):.1f}%;'
                    f'top:{50 - distance * np.cos(daily_angle):.1f}%">'
                    f'{escape(ticker)}</span>'
                )
            except Exception as error:
                radar_errors.append(f"{ticker}: {error}")
                radar_rows.append({
                    "Ticker": ticker,
                    "Latest Price": None,
                    "Day Change (%)": None,
                    "1Y Return (%)": None,
                    "Volatility (%)": None,
                    "Sharpe": None,
                    "Last Updated": "unavailable",
                    "Status": f"DATA UNAVAILABLE: {error}",
                })

        if radar_points:
            st.markdown(
                '<div class="nova-radar-display">'
                '<div class="nova-radar-crosshair"></div>'
                + "".join(radar_points)
                + '</div>',
                unsafe_allow_html=True,
            )
            st.caption(
                "Live radar sweep • marker direction follows the latest daily move; "
                "distance reflects the magnitude of the 1-year return. This is a "
                "visualization of historical prices, not a trading signal."
            )
        st.dataframe(
            pd.DataFrame(radar_rows),
            use_container_width=True,
            hide_index=True,
        )
        if radar_errors:
            st.warning("Some radar assets are unavailable: " + "; ".join(radar_errors))
        st.caption("Source and latest available history date are shown per row; values are historical, not real-time.")
        st.subheader("Manage radar assets")
        for ticker in st.session_state.radar:
            label_col, remove_col = st.columns([5, 1])
            label_col.write(ticker)
            if remove_col.button("REMOVE", key=f"remove_radar_{ticker}"):
                remove_radar_item(ticker)
                st.session_state.radar = get_radar_tickers()
                st.session_state.pop("_radar_clear_all_confirm", None)
                st.rerun()

        if st.button("CLEAR ALL RADAR ASSETS", key="start_radar_clear_all"):
            st.session_state["_radar_clear_all_confirm"] = True
            st.rerun()
        if st.session_state.get("_radar_clear_all_confirm"):
            st.warning("Confirm that you want to remove every radar asset.")
            confirm_col, cancel_col = st.columns(2)
            if confirm_col.button(
                "CONFIRM CLEAR ALL",
                key="confirm_radar_clear_all",
                type="primary",
            ):
                clear_radar_items()
                st.session_state.radar = []
                st.session_state.pop("_radar_clear_all_confirm", None)
                st.rerun()
            if cancel_col.button("CANCEL", key="cancel_radar_clear_all"):
                st.session_state.pop("_radar_clear_all_confirm", None)
                st.rerun()
    else:
        st.info("Your galaxy radar is waiting for its first asset.")

# -----------------------------------------
# PORTFOLIO ANALYTICS
# -----------------------------------------

elif page == "Portfolio Analytics":

    with st.container(key="portfolio-dashboard"):
        st.markdown(
            '<p class="nova-eyebrow">NOVA // PORTFOLIO SYSTEM</p>',
            unsafe_allow_html=True
        )
        st.title("Portfolio Intelligence")
        st.caption("HOLDINGS / ALLOCATION / HISTORICAL RISK & PERFORMANCE")

        st.caption(
            "Enter the shares in your account below. Nova is not connected to a "
            "brokerage and does not import positions or transactions."
        )
        st.subheader("Edit Holdings")
        holdings_now = load_persisted_holdings()
        edit_choice = st.selectbox(
            "Select a holding or add a new one",
            ["Add new holding", *sorted(holdings_now)],
            key="portfolio_edit_choice",
        )
        current_holding = holdings_now.get(edit_choice, {})
        ticker_input = st.text_input(
            "Ticker symbol",
            value="" if edit_choice == "Add new holding" else edit_choice,
            key=f"portfolio_ticker_{edit_choice}",
            disabled=edit_choice != "Add new holding",
        )
        shares_input = st.number_input(
            "Number of shares",
            min_value=0.0,
            value=float(current_holding.get("shares", 0.0)),
            step=0.01,
            format="%.4f",
            key=f"portfolio_shares_{edit_choice}",
        )
        cost_input = st.text_input(
            "Average purchase price per share (optional, USD)",
            value=(
                f'{current_holding["cost_basis"]:.4f}'
                if current_holding.get("cost_basis") is not None else ""
            ),
            key=f"portfolio_cost_{edit_choice}",
            help="Leave blank until you know the cost basis. Nova will not estimate it.",
        )
        save_col, remove_col = st.columns(2)
        if save_col.button("SAVE HOLDING", type="primary", use_container_width=True):
            try:
                ticker = normalize_ticker(ticker_input)
                cost_basis = float(cost_input) if cost_input.strip() else None
                save_holding(ticker, shares_input, cost_basis)
                st.session_state.portfolio_edit_choice = ticker
                st.session_state.pop("sector_exposure", None)
                st.success(f"{ticker} saved to persistent portfolio storage.")
                st.rerun()
            except ValueError as error:
                st.error(str(error))
        if remove_col.button(
            "REMOVE SELECTED",
            use_container_width=True,
            disabled=edit_choice == "Add new holding",
        ):
            remove_holding(edit_choice)
            st.session_state.portfolio_edit_choice = "Add new holding"
            st.session_state.pop("sector_exposure", None)
            st.success(f"{edit_choice} removed from the portfolio.")
            st.rerun()

        portfolio_transactions = get_transactions()
        portfolio_dividends = get_dividends()
        cost_basis_method = get_app_setting(
            "portfolio_cost_basis_method", "Average cost"
        )
        if cost_basis_method not in {"Average cost", "FIFO"}:
            cost_basis_method = "Average cost"
        portfolio_tickers = sorted(
            set(persisted_holdings)
            | {transaction["ticker"] for transaction in portfolio_transactions}
        )
        price_history = {}
        data_errors = {}
        for ticker in portfolio_tickers:
            try:
                data = get_portfolio_data(ticker)
                if data.empty:
                    data_errors[ticker] = "No closing-price history was returned."
                else:
                    price_history[ticker] = data
            except Exception as error:
                data_errors[ticker] = str(error)
        benchmark_error = None
        try:
            benchmark_history = get_portfolio_data("SPY")
            if not benchmark_history.empty:
                price_history["SPY"] = benchmark_history
            else:
                benchmark_error = "SPY history was empty."
        except Exception as error:
            benchmark_error = str(error)

        split_events = {}
        provider_dividends = []
        corporate_action_warnings = []
        for ticker, history in price_history.items():
            if "Stock Splits" in history:
                splits = pd.to_numeric(
                    history["Stock Splits"], errors="coerce"
                )
                split_events[ticker] = [
                    {"date": pd.Timestamp(day).date().isoformat(), "ratio": float(ratio)}
                    for day, ratio in splits.items()
                    if pd.notna(ratio) and ratio > 0 and ratio != 1
                ]
                if ticker in persisted_holdings and split_events[ticker]:
                    corporate_action_warnings.append(
                        f"{ticker}: legacy shares have no purchase date; "
                        "their split-adjusted share count and entered cost basis "
                        "need manual review."
                    )
            elif (
                any(transaction["ticker"] == ticker for transaction in portfolio_transactions)
                and history.attrs.get("source") == "Stooq"
            ):
                corporate_action_warnings.append(
                    f"{ticker}: provider does not supply split data; review shares manually."
                )
            if "Dividends" in history:
                dividend_series = pd.to_numeric(
                    history["Dividends"], errors="coerce"
                ).dropna()
                provider_dividends.extend(
                    {
                        "ticker": ticker,
                        "amount_per_share": float(amount),
                        "date": pd.Timestamp(day).date().isoformat(),
                    }
                    for day, amount in dividend_series.items()
                    if amount > 0
                )
        all_dividends = list(portfolio_dividends)
        known_dividends = {
            (
                item["ticker"],
                item["date"],
                item["amount_per_share"],
            )
            for item in all_dividends
        }
        all_dividends.extend(
            item for item in provider_dividends
            if (
                item["ticker"],
                item["date"],
                item["amount_per_share"],
            ) not in known_dividends
        )
        ledger_valid = True
        try:
            ledger_holdings, transaction_rows = calculate_transaction_ledger(
                portfolio_transactions,
                cost_basis_method,
                split_events=split_events,
                opening_positions=persisted_holdings,
            )
        except ValueError as error:
            ledger_valid = False
            ledger_holdings = pd.DataFrame()
            transaction_rows = pd.DataFrame()
            st.error(f"Portfolio transaction history is invalid: {error}")
        ledger_by_ticker = (
            ledger_holdings.set_index("Ticker").to_dict(orient="index")
            if not ledger_holdings.empty else {}
        )
        portfolio_positions = {
            ticker: details["Shares"]
            for ticker, details in ledger_by_ticker.items()
            if details["Shares"] > 0
        }
        st.session_state.portfolio = portfolio_positions

        if data_errors:
            unavailable = ", ".join(
                f"{ticker} ({reason})" for ticker, reason in data_errors.items()
            )
            st.warning(
                "Portfolio data is incomplete; unavailable holdings are excluded "
                f"from the estimates: {unavailable}"
            )

        st.subheader("Transaction Ledger")
        selected_cost_method = st.selectbox(
            "Cost basis method",
            ["Average cost", "FIFO"],
            index=0 if cost_basis_method == "Average cost" else 1,
            key="portfolio_cost_basis_method_selector",
        )
        if selected_cost_method != cost_basis_method:
            set_app_setting("portfolio_cost_basis_method", selected_cost_method)
            st.rerun()
        st.caption(
            f"Current lots use {cost_basis_method}. Legacy manually entered shares "
            "remain opening positions; their purchase dates and unknown costs are "
            "not invented."
        )
        with st.form("portfolio_add_transaction", clear_on_submit=True):
            transaction_fields = st.columns(6)
            transaction_ticker = transaction_fields[0].text_input(
                "Ticker",
                key="portfolio_transaction_ticker",
            )
            transaction_type = transaction_fields[1].selectbox(
                "Type",
                ["BUY", "SELL"],
                key="portfolio_transaction_type",
            )
            transaction_shares = transaction_fields[2].number_input(
                "Shares",
                min_value=0.0001,
                value=1.0,
                step=1.0,
                format="%.4f",
                key="portfolio_transaction_shares",
            )
            transaction_price = transaction_fields[3].number_input(
                "Price ($)",
                min_value=0.0001,
                value=1.0,
                step=1.0,
                key="portfolio_transaction_price",
            )
            transaction_fees = transaction_fields[4].number_input(
                "Fees ($)",
                min_value=0.0,
                value=0.0,
                step=0.25,
                key="portfolio_transaction_fees",
            )
            transaction_date = transaction_fields[5].date_input(
                "Date",
                value=datetime.now().date(),
                key="portfolio_transaction_date",
            )
            transaction_submitted = st.form_submit_button("SAVE TRANSACTION")
        if transaction_submitted:
            try:
                transaction_symbol = normalize_ticker(transaction_ticker)
                search_results = market_engine.search(
                    transaction_symbol,
                    max_results=8,
                )
                if not any(
                    str(item.get("symbol", "")).upper() == transaction_symbol
                    and item.get("quoteType") in {"EQUITY", "ETF"}
                    for item in search_results
                ):
                    raise ValueError(
                        f"{transaction_symbol} was not verified as an equity or ETF."
                    )
                candidate = {
                    "id": max(
                        (item["id"] for item in portfolio_transactions),
                        default=0,
                    ) + 1,
                    "ticker": transaction_symbol,
                    "type": transaction_type,
                    "shares": transaction_shares,
                    "price": transaction_price,
                    "fees": transaction_fees,
                    "date": transaction_date.isoformat(),
                }
                calculate_transaction_ledger(
                    [*portfolio_transactions, candidate],
                    cost_basis_method,
                    split_events=split_events,
                    opening_positions=persisted_holdings,
                )
                add_transaction(
                    transaction_symbol,
                    transaction_type,
                    transaction_shares,
                    transaction_price,
                    transaction_fees,
                    transaction_date,
                )
                st.success(
                    f"{transaction_type} transaction for {transaction_symbol} saved."
                )
                st.rerun()
            except (MarketDataUnavailable, RuntimeError, ValueError) as error:
                st.error(f"Transaction was not saved: {error}")

        with st.form("portfolio_add_dividend", clear_on_submit=True):
            dividend_fields = st.columns(3)
            dividend_ticker = dividend_fields[0].text_input(
                "Dividend ticker",
                key="portfolio_dividend_ticker",
            )
            dividend_amount = dividend_fields[1].number_input(
                "Dividend per share ($)",
                min_value=0.0001,
                value=0.01,
                step=0.01,
                key="portfolio_dividend_amount",
            )
            dividend_date = dividend_fields[2].date_input(
                "Ex-dividend date",
                value=datetime.now().date(),
                key="portfolio_dividend_date",
            )
            dividend_submitted = st.form_submit_button("RECORD DIVIDEND")
        if dividend_submitted:
            try:
                dividend_symbol = normalize_ticker(dividend_ticker)
                search_results = market_engine.search(
                    dividend_symbol,
                    max_results=8,
                )
                if not any(
                    str(item.get("symbol", "")).upper() == dividend_symbol
                    and item.get("quoteType") in {"EQUITY", "ETF"}
                    for item in search_results
                ):
                    raise ValueError(
                        f"{dividend_symbol} was not verified as an equity or ETF."
                    )
                add_dividend(
                    dividend_symbol,
                    dividend_amount,
                    dividend_date,
                )
                st.success(f"Dividend for {dividend_symbol} recorded.")
                st.rerun()
            except (MarketDataUnavailable, RuntimeError, ValueError) as error:
                st.error(f"Dividend was not saved: {error}")

        if corporate_action_warnings:
            st.warning(
                "Corporate-action review required: "
                + "; ".join(corporate_action_warnings)
            )
        history_starts = {
            ticker: pd.Timestamp(history.index[0]).date()
            for ticker, history in price_history.items()
            if ticker != "SPY" and not history.empty
        }
        uncovered_transactions = [
            f'{transaction["ticker"]} ({transaction["date"]})'
            for transaction in portfolio_transactions
            if transaction["ticker"] in history_starts
            and pd.Timestamp(transaction["date"]).date()
            < history_starts[transaction["ticker"]]
        ]
        if uncovered_transactions:
            st.warning(
                "Some transactions predate available corporate-action and price "
                "history: " + ", ".join(uncovered_transactions)
            )

        if portfolio_tickers and ledger_valid:
            price_sources = sorted({
                str(history.attrs.get("source", "Unknown provider"))
                for ticker, history in price_history.items()
                if ticker != "SPY"
            })
            price_dates = [
                pd.Timestamp(history.index[-1])
                for ticker, history in price_history.items()
                if ticker != "SPY"
                if not history.empty
            ]
            if price_dates:
                st.caption(
                    f'Source: {", ".join(price_sources)} • HISTORICAL • '
                    f"latest daily price date: {max(price_dates).date()}."
                )
            intraday_errors = []
            try:
                intraday_data = get_portfolio_intraday_data(
                    tuple(portfolio_positions)
                )
            except Exception as error:
                intraday_data = pd.DataFrame()
                intraday_errors.append(str(error))

            intraday_history = {
                ticker: intraday_data[[ticker]].rename(columns={ticker: "Close"})
                for ticker in portfolio_positions
                if ticker in intraday_data.columns
            }
            fallback_tickers = sorted(
                set(portfolio_positions) - set(intraday_history)
            )
            if intraday_errors:
                st.warning(
                    "Intraday quotes are unavailable; the portfolio uses the "
                    f"latest daily closes instead ({intraday_errors[0]})."
                )
            elif fallback_tickers:
                st.caption(
                    "Using the latest daily close where an intraday quote is "
                    f"unavailable: {', '.join(fallback_tickers)}."
                )

            try:
                analytics = calculate_portfolio_analytics(
                    st.session_state.portfolio,
                    price_history,
                    intraday_history
                )
            except ValueError as error:
                st.warning(f"Portfolio analytics could not be calculated: {error}")
            else:
                frame = analytics.holdings.copy()
                frame["Cost Basis"] = frame["Ticker"].map(
                    lambda symbol: ledger_by_ticker.get(symbol, {}).get("Cost Basis")
                )
                frame["Average Cost / Share"] = frame["Ticker"].map(
                    lambda symbol: ledger_by_ticker.get(symbol, {}).get(
                        "Average Cost / Share"
                    )
                )
                frame["Realized P/L"] = frame["Ticker"].map(
                    lambda symbol: ledger_by_ticker.get(symbol, {}).get(
                        "Realized P/L"
                    )
                )
                frame["Unrealized P/L"] = frame.apply(
                    lambda row: (
                        float(row["Market Value"]) - float(row["Cost Basis"])
                        if pd.notna(row["Market Value"])
                        and pd.notna(row["Cost Basis"])
                        else None
                    ),
                    axis=1,
                )
                frame["Unrealized Return (%)"] = frame.apply(
                    lambda row: (
                        float(row["Unrealized P/L"]) / float(row["Cost Basis"]) * 100
                        if pd.notna(row["Unrealized P/L"])
                        and pd.notna(row["Cost Basis"])
                        and float(row["Cost Basis"]) != 0
                        else None
                    ),
                    axis=1,
                )
                transaction_holdings, _ = calculate_transaction_ledger(
                    portfolio_transactions,
                    cost_basis_method,
                    split_events=split_events,
                    opening_positions=persisted_holdings,
                )
                transaction_positions = {
                    row["Ticker"]: float(row["Shares"])
                    for _, row in transaction_holdings.iterrows()
                    if float(row["Shares"]) > 0
                }
                available_positions = {
                    row["Ticker"]: float(row["Shares"])
                    for _, row in analytics.holdings.iterrows()
                    if row["Status"] == "Available"
                }
                performance = build_portfolio_performance(
                    portfolio_transactions,
                    price_history,
                    available_positions,
                    all_dividends,
                    split_events,
                    opening_positions=persisted_holdings,
                )
                unavailable_transaction_tickers = sorted(
                    set(transaction_positions)
                    & set(analytics.excluded_tickers)
                )
                if unavailable_transaction_tickers:
                    performance["time_weighted_return_pct"] = None
                    performance[
                        "time_weighted_return_without_dividends_pct"
                    ] = None
                    performance["money_weighted_return_pct"] = None
                    performance["volatility_pct"] = None
                    performance["max_drawdown_pct"] = None
                    performance["benchmark_correlation"] = None
                    performance["warnings"].append(
                        "Transaction performance is unavailable because current "
                        "prices are missing or stale for: "
                        + ", ".join(unavailable_transaction_tickers)
                    )
                ending_cash = float(performance["ending_cash"])
                if ending_cash > 0:
                    frame = pd.concat(
                        [
                            frame,
                            pd.DataFrame([{
                                "Ticker": "CASH",
                                "Shares": 1.0,
                                "Quote Date": None,
                                "Latest Price": 1.0,
                                "Day Change ($)": 0.0,
                                "Day Change (%)": 0.0,
                                "1Y Total Return (%)": None,
                                "Market Value": ending_cash,
                                "Weight (%)": None,
                                "Source": "Transaction ledger",
                                "Fetched At": None,
                                "Timing": "HISTORICAL",
                                "Status": "Available",
                                "Cost Basis": None,
                                "Average Cost / Share": None,
                                "Realized P/L": None,
                                "Unrealized P/L": None,
                                "Unrealized Return (%)": None,
                            }]),
                        ],
                        ignore_index=True,
                    )
                included_rows = frame["Status"].eq("Available")
                portfolio_total_value = analytics.total_value + ending_cash
                display_total = round(float(portfolio_total_value), 2)
                display_values, display_weights = reconcile_display_values(
                    frame.loc[included_rows, "Market Value"],
                    portfolio_total_value,
                )
                frame.loc[included_rows, "Market Value"] = display_values
                frame.loc[included_rows, "Weight (%)"] = display_weights
                a, b, c, d = st.columns(4)
                with a:
                    count_up_metric(
                        (
                            "Partial Portfolio Value"
                            if data_errors else "Estimated Portfolio Value"
                        ),
                        portfolio_total_value,
                        prefix="$",
                        reduce_motion=reduce_motion_enabled,
                    )
                b.metric(
                    "Today's P&L" if analytics.as_of is not None
                    and analytics.as_of.date()
                    == datetime.now(ZoneInfo("America/New_York")).date()
                    else "Last Session P&L",
                    (
                        f"${analytics.daily_change_amount:+,.2f}"
                        if analytics.daily_change_amount is not None else "N/A"
                    ),
                    delta=(
                        f"{analytics.daily_change_pct:+.2f}%"
                        if analytics.daily_change_pct is not None else None
                    ),
                )
                c.metric(
                    "Transaction TWR (with dividends)",
                    (
                        f'{performance["time_weighted_return_pct"]:.2f}%'
                        if performance["time_weighted_return_pct"] is not None
                        else "N/A"
                    )
                )
                d.metric(
                    "Transaction XIRR",
                    (
                        f'{performance["money_weighted_return_pct"] * 100:.2f}%'
                        if performance["money_weighted_return_pct"] is not None
                        else "N/A"
                    )
                )
                risk_cols = st.columns(5)
                risk_cols[0].metric(
                    "TWR without dividends",
                    (
                        f'{performance["time_weighted_return_without_dividends_pct"]:.2f}%'
                        if performance["time_weighted_return_without_dividends_pct"] is not None
                        else "N/A"
                    ),
                )
                positive_weights = frame.loc[
                    included_rows, "Weight (%)"
                ].dropna()
                if not positive_weights.empty:
                    concentration = st.columns(2)
                    concentration[0].metric(
                        "Top holding concentration",
                        f"{positive_weights.max():.2f}%",
                    )
                    concentration[1].metric(
                        "Portfolio HHI",
                        f"{((positive_weights / 100) ** 2).sum():.4f}",
                    )
                risk_cols[1].metric(
                    "Annualized volatility",
                    (
                        f'{performance["volatility_pct"]:.2f}%'
                        if performance["volatility_pct"] is not None else "N/A"
                    ),
                )
                risk_cols[2].metric(
                    "Maximum drawdown",
                    (
                        f'{performance["max_drawdown_pct"]:.2f}%'
                        if performance["max_drawdown_pct"] is not None else "N/A"
                    ),
                )
                risk_cols[3].metric(
                    "Benchmark return (SPY)",
                    (
                        f'{performance["benchmark_return_pct"]:.2f}%'
                        if performance["benchmark_return_pct"] is not None
                        else "N/A"
                    ),
                )
                risk_cols[4].metric(
                    "Benchmark correlation",
                    (
                        f'{performance["benchmark_correlation"]:.2f}'
                        if performance["benchmark_correlation"] is not None
                        else "N/A"
                    ),
                )
                quote_time = (
                    analytics.as_of.strftime("%b %d, %I:%M %p %Z")
                    if analytics.as_of is not None and analytics.as_of.tzinfo
                    else analytics.as_of.strftime("%b %d, %Y")
                    if analytics.as_of is not None
                    else "unavailable"
                )
                st.caption(
                    f"Prices through {quote_time} • {analytics.source} • "
                    f"{analytics.timing} • fetched "
                    f"{analytics.fetched_at or 'timestamp unavailable'}. "
                    "Portfolio performance uses raw closes with separately "
                    "recorded dividends and provider split actions; the SPY "
                    "benchmark uses adjusted closes. "
                    "Historical performance covers "
                    f"{performance['history'].index.min() if not performance['history'].empty else 'no dated transactions'} "
                    "through the latest available daily history. Undated legacy "
                    "positions are treated as present at this performance window's "
                    "start; XIRR is withheld when they are present."
                )
                if benchmark_error:
                    st.caption(f"SPY benchmark unavailable: {benchmark_error}")
                for performance_warning in performance["warnings"]:
                    st.warning(performance_warning)

                search_holdings = st.text_input(
                    "Search holdings", key="portfolio_search"
                ).strip().upper()
                sort_holdings = st.selectbox(
                    "Sort holdings by",
                    ["Market Value", "Ticker", "Day Change (%)", "Weight (%)"],
                    key="portfolio_sort",
                )
                visible_frame = frame[
                    frame["Ticker"].str.contains(search_holdings, regex=False)
                ] if search_holdings else frame
                st.dataframe(
                    visible_frame.sort_values(
                        sort_holdings,
                        ascending=(sort_holdings == "Ticker"),
                        na_position="last",
                    ),
                    use_container_width=True,
                    hide_index=True,
                    column_config={
                        "Latest Price": st.column_config.NumberColumn(format="$%.2f"),
                        "Day Change ($)": st.column_config.NumberColumn(format="$%.2f"),
                        "Day Change (%)": st.column_config.NumberColumn(format="%.2f%%"),
                        "1Y Total Return (%)": st.column_config.NumberColumn(
                            format="%.2f%%"
                        ),
                        "Market Value": st.column_config.NumberColumn(format="$%.2f"),
                        "Cost Basis": st.column_config.NumberColumn(format="$%.2f"),
                        "Average Cost / Share": st.column_config.NumberColumn(
                            format="$%.2f"
                        ),
                        "Realized P/L": st.column_config.NumberColumn(format="$%.2f"),
                        "Unrealized P/L": st.column_config.NumberColumn(format="$%.2f"),
                        "Unrealized Return (%)": st.column_config.NumberColumn(
                            format="%.2f%%"
                        ),
                        "Weight (%)": st.column_config.NumberColumn(format="%.2f%%"),
                    }
                )
                if not transaction_rows.empty:
                    st.subheader("Transaction History")
                    st.dataframe(
                        transaction_rows,
                        use_container_width=True,
                        hide_index=True,
                        column_config={
                            "price": st.column_config.NumberColumn(format="$%.2f"),
                            "fees": st.column_config.NumberColumn(format="$%.2f"),
                            "Realized P/L": st.column_config.NumberColumn(
                                format="$%.2f"
                            ),
                            "Cost Basis Removed": st.column_config.NumberColumn(
                                format="$%.2f"
                            ),
                        },
                    )

                included_frame = frame.loc[frame["Status"].eq("Available")]
                displayed_value_sum = float(
                    included_frame["Market Value"].fillna(0).sum()
                )
                displayed_weight_sum = float(
                    included_frame["Weight (%)"].fillna(0).sum()
                )
                weights_pass = (
                    not included_frame.empty
                    and abs(displayed_weight_sum - 100.0) < 0.005
                )
                totals_pass = abs(displayed_value_sum - display_total) < 0.005
                shares_pass = ledger_valid and (
                    ledger_holdings.empty
                    or bool((ledger_holdings["Shares"] >= 0).all())
                )
                unavailable_rows = frame.loc[~frame["Status"].eq("Available")]
                missing_price_pass = (
                    unavailable_rows["Market Value"].isna().all()
                    and abs(displayed_value_sum - display_total) < 0.005
                )
                with st.expander("VERIFY PORTFOLIO"):
                    for label, passed in (
                        ("Included holding weights sum to 100%", weights_pass),
                        ("Displayed total equals included holding rows", totals_pass),
                        ("No negative shares in the transaction ledger", shares_pass),
                        ("Unavailable prices are excluded, not counted as zero", missing_price_pass),
                    ):
                        st.write(f"{'PASS' if passed else 'FAIL'} — {label}")
                    if analytics.excluded_tickers:
                        st.warning(
                            "Excluded from current totals: "
                            + ", ".join(analytics.excluded_tickers)
                        )
                csv_frame = frame.copy()
                st.download_button(
                    "EXPORT HOLDINGS AND CALCULATIONS (CSV)",
                    data=csv_frame.to_csv(index=False).encode("utf-8"),
                    file_name="nova_portfolio_holdings.csv",
                    mime="text/csv",
                    key="export_portfolio_holdings",
                )
                if not transaction_rows.empty:
                    st.download_button(
                        "EXPORT TRANSACTION LEDGER (CSV)",
                        data=transaction_rows.to_csv(index=False).encode("utf-8"),
                        file_name="nova_portfolio_transactions.csv",
                        mime="text/csv",
                        key="export_portfolio_transactions",
                    )
                performance_summary = pd.DataFrame([
                    {
                        "Metric": "Period start",
                        "Value": (
                            str(performance["history"].index.min())
                            if not performance["history"].empty else "Unavailable"
                        ),
                    },
                    {
                        "Metric": "Period end",
                        "Value": (
                            str(performance["history"].index.max())
                            if not performance["history"].empty else "Unavailable"
                        ),
                    },
                    {
                        "Metric": "Time-weighted return with dividends (%)",
                        "Value": performance["time_weighted_return_pct"],
                    },
                    {
                        "Metric": "Time-weighted return without dividends (%)",
                        "Value": performance[
                            "time_weighted_return_without_dividends_pct"
                        ],
                    },
                    {
                        "Metric": "Money-weighted return / XIRR (%)",
                        "Value": (
                            performance["money_weighted_return_pct"] * 100
                            if performance["money_weighted_return_pct"] is not None
                            else None
                        ),
                    },
                    {
                        "Metric": "Benchmark return (SPY, adjusted close) (%)",
                        "Value": performance["benchmark_return_pct"],
                    },
                    {
                        "Metric": "Benchmark correlation",
                        "Value": performance["benchmark_correlation"],
                    },
                    {
                        "Metric": "Annualized volatility (%)",
                        "Value": performance["volatility_pct"],
                    },
                    {
                        "Metric": "Maximum drawdown (%)",
                        "Value": performance["max_drawdown_pct"],
                    },
                    {"Metric": "Ending cash ($)", "Value": ending_cash},
                    {
                        "Metric": "Dividend income ($)",
                        "Value": performance["dividend_income"],
                    },
                    {"Metric": "Price source", "Value": analytics.source},
                    {"Metric": "Price timing", "Value": analytics.timing},
                    {
                        "Metric": "Price fetched at",
                        "Value": analytics.fetched_at or "Unavailable",
                    },
                    {
                        "Metric": "Price adjustment",
                        "Value": (
                            "Raw closes + provider split actions + recorded dividends"
                        ),
                    },
                ])
                st.download_button(
                    "EXPORT PERFORMANCE CALCULATIONS (CSV)",
                    data=performance_summary.to_csv(index=False).encode("utf-8"),
                    file_name="nova_portfolio_performance.csv",
                    mime="text/csv",
                    key="export_portfolio_performance",
                )
                st.metric(
                    "Dividends received / recorded",
                    f"${calculate_dividend_income(portfolio_transactions, all_dividends, split_events):,.2f}",
                )
                with st.expander("ABOUT THESE NUMBERS"):
                    st.markdown(
                        "- **Market value** = shares × latest valid price; the "
                        "portfolio total also includes recorded transaction cash "
                        "from sale proceeds and dividends.\n"
                        "- **Cost basis** = remaining lot purchase cost plus buy fees, "
                        "reduced for sells using the selected cost method.\n"
                        "- **Unrealized P/L** = market value − remaining cost basis; "
                        "percentage = unrealized P/L ÷ cost basis.\n"
                        "- **Realized P/L** = sale proceeds less removed cost basis "
                        "and sale fees.\n"
                        "- **Day change** = shares × (latest quote − previous close); "
                        "unavailable if quote dates cannot be aligned.\n"
                        "- **Weight** = included row market value ÷ total portfolio "
                        "value. Displayed weights are adjusted by rounding residual "
                        "so they total 100.00%.\n"
                        "- **TWR** compounds daily returns after removing dated "
                        "transaction cash flows. Dividends are held as cash and "
                        "included in the with-dividends value.\n"
                        "- **XIRR** annualizes inferred external contributions and "
                        "ending market value plus retained cash; sale proceeds and "
                        "dividends remain in the cash balance unless later invested. "
                        "It is withheld for undated legacy holdings.\n"
                        "- **Volatility** = sample standard deviation of daily TWR "
                        "× √252.\n"
                        "- **Max drawdown** = minimum of (portfolio value ÷ running "
                        "peak − 1). **Correlation** = Pearson correlation between "
                        "aligned portfolio and SPY daily returns, requiring at least "
                        "20 shared returns.\n"
                        "- **SPY benchmark return** = ending adjusted close ÷ starting "
                        "adjusted close − 1 over the transaction period. **HHI** = "
                        "sum of squared holding weight fractions.\n"
                        "- Sector weight = sector market value ÷ included portfolio "
                        "value; missing provider sectors are labeled Unknown.\n"
                        "- Missing or stale quotes are excluded from totals. Legacy "
                        "opening shares have no purchase dates; TWR starts with them "
                        "at the first dated transaction, while XIRR is withheld. "
                        "Recorded sale proceeds and dividends remain as cash; no "
                        "external deposits or withdrawals are modeled."
                    )

                colors = [
                    "#3D7BFF", "#8B5CF6", "#3D7BFF", "#C026D3",
                    "#38BDF8", "#8B5CF6", "#8B5CF6", "#3D7BFF"
                ]
                fig = go.Figure(go.Pie(
                    labels=included_frame["Ticker"],
                    values=included_frame["Market Value"],
                    hole=0.62,
                    marker=dict(
                        colors=[colors[index % len(colors)] for index in range(len(included_frame))],
                        line=dict(color="#060818", width=2)
                    ),
                    hovertemplate="%{label}<br>$%{value:,.2f} (%{percent})<extra></extra>"
                ))
                fig.update_layout(
                    title="CURRENT ALLOCATION",
                    template="nova",
                    paper_bgcolor="rgba(0,0,0,0)",
                    plot_bgcolor="rgba(0,0,0,0)",
                    font=dict(color="#E6E9FF", family="IBM Plex Mono, monospace"),
                    title_font=dict(color="#38BDF8"),
                    legend=dict(font=dict(color="#E6E9FF"))
                )
                st.plotly_chart(fig, use_container_width=True)

                if st.button("LOAD SECTOR EXPOSURE", key="load_sector_exposure"):
                    sector_by_ticker = {}
                    sector_errors = []
                    with st.spinner("LOADING COMPANY SECTOR DATA..."):
                        for _, holding in included_frame.iterrows():
                            symbol = holding["Ticker"]
                            if symbol == "CASH":
                                sector_by_ticker[symbol] = "Cash"
                                continue
                            try:
                                fundamentals = get_company_fundamentals(symbol)
                            except MarketDataUnavailable as error:
                                sector_errors.append(f"{symbol}: {error}")
                                sector = "Unknown"
                            else:
                                sector = fundamentals.get("Sector") or "Unknown"
                            sector_by_ticker[symbol] = sector
                    st.session_state.sector_exposure = {
                        "sectors": sector_by_ticker,
                        "errors": sector_errors,
                    }
                exposure = st.session_state.get("sector_exposure")
                if exposure:
                    sector_values = {}
                    for _, holding in included_frame.iterrows():
                        sector = exposure.get("sectors", {}).get(
                            holding["Ticker"], "Unknown"
                        )
                        sector_values[sector] = (
                            sector_values.get(sector, 0.0)
                            + float(holding["Market Value"])
                        )
                    if sector_values:
                        sector_frame = pd.DataFrame([
                            {
                                "Sector": sector,
                                "Market Value": value,
                                "Weight (%)": value / display_total * 100
                                if display_total > 0 else None,
                            }
                            for sector, value in sector_values.items()
                        ]).sort_values("Market Value", ascending=False)
                        st.dataframe(
                            sector_frame,
                            hide_index=True,
                            use_container_width=True,
                            column_config={
                                "Market Value": st.column_config.NumberColumn(format="$%.2f"),
                                "Weight (%)": st.column_config.NumberColumn(format="%.2f%%"),
                            },
                        )
                    else:
                        st.info("The provider did not return sector data for these holdings.")
                    if exposure.get("errors"):
                        st.warning(
                            "Some provider requests failed: "
                            + "; ".join(exposure["errors"])
                        )

                if len(frame) > 1:
                    st.subheader("Holdings Correlation")
                    st.dataframe(
                        analytics.correlation,
                        use_container_width=True
                    )
        elif not ledger_valid:
            st.info(
                "Portfolio calculations are withheld until the transaction "
                "ledger issues above are corrected."
            )
        elif not data_errors:
            st.info("Price information is not available for the configured holdings yet.")

        st.caption(
            "Free provider data may be delayed or incomplete. Portfolio analytics "
            "are estimates, not brokerage records or investment advice."
        )

# -----------------------------------------
# BACKTESTING LAB
# -----------------------------------------

elif page == "Backtesting Lab":

    st.markdown('<p class="nova-eyebrow">NOVA // HISTORICAL SIMULATION</p>', unsafe_allow_html=True)
    st.title("Backtesting Lab")
    st.caption("RULE-BASED RESEARCH / LONG OR CASH / NO LIVE ORDERS")

    with st.container(border=True):
        controls = st.columns([1.2, 1, 1, 1, 1])
        ticker = controls[0].text_input("Ticker", "NVDA", key="backtest_ticker").strip().upper()
        period = controls[1].selectbox(
            "History", ["1y", "2y", "5y", "10y"], index=2, key="backtest_period"
        )
        fast = controls[2].number_input(
            "Fast average", min_value=2, max_value=200, value=20, key="backtest_fast"
        )
        slow = controls[3].number_input(
            "Slow average", min_value=3, max_value=500, value=50, key="backtest_slow"
        )
        capital = controls[4].number_input(
            "Starting capital ($)",
            min_value=100.0,
            value=10_000.0,
            step=1_000.0,
            key="backtest_capital"
        )
        strategy = st.selectbox(
            "Strategy",
            ["SMA crossover", "EMA crossover"],
            key="backtest_strategy",
        )
        compare_strategies = st.checkbox(
            "Compare SMA and EMA",
            value=True,
            key="backtest_compare_strategies",
        )
        default_end = datetime.now().date()
        default_start = (pd.Timestamp(default_end) - pd.DateOffset(years=5)).date()
        date_columns = st.columns(2)
        start_date = date_columns[0].date_input(
            "Start date",
            value=default_start,
            key="backtest_start_date",
        )
        end_date = date_columns[1].date_input(
            "End date",
            value=default_end,
            key="backtest_end_date",
        )
        commission_per_trade = st.number_input(
            "Commission per filled order ($)",
            min_value=0.0,
            max_value=1_000.0,
            value=1.0,
            step=0.25,
            key="backtest_commission",
        )
        slippage_bps = st.number_input(
            "Estimated slippage (basis points per side)",
            min_value=0.0,
            max_value=999.0,
            value=5.0,
            step=1.0,
            key="backtest_slippage_bps",
        )
        fractional_shares = st.checkbox(
            "Allow fractional shares",
            value=True,
            key="backtest_fractional_shares",
        )
        run_backtest = st.button(
            "RUN BACKTEST", type="primary", key="run_backtest"
        )

    if run_backtest:
        st.session_state.pop("backtest_result", None)
        if not ticker:
            st.error("Enter a ticker symbol to backtest.")
        elif fast >= slow:
            st.error("Fast average must be shorter than the slow average.")
        elif start_date >= end_date:
            st.error("Start date must be earlier than end date.")
        else:
            try:
                with st.spinner(f"LOADING {ticker} HISTORICAL DATA..."):
                    history = get_stock_data(ticker, period)
                if history.empty:
                    st.error(f"No adjusted OHLC history was returned for {ticker}.")
                else:
                    history = history.loc[history.index.date <= end_date]
                    engine = VeyroBacktester(
                        initial_capital=capital,
                        commission_per_trade=commission_per_trade,
                        slippage_bps=slippage_bps,
                        fractional_shares=fractional_shares,
                    )
                    primary_method = "EMA" if strategy.startswith("EMA") else "SMA"
                    results = engine.moving_average_strategy(
                        history,
                        fast=int(fast),
                        slow=int(slow),
                        method=primary_method,
                        start_date=start_date,
                        end_date=end_date,
                    )
                    metrics = engine.calculate_metrics(results)
                    comparison = {}
                    if compare_strategies:
                        for method in ("SMA", "EMA"):
                            comparison_results = engine.moving_average_strategy(
                                history,
                                fast=int(fast),
                                slow=int(slow),
                                method=method,
                                start_date=start_date,
                                end_date=end_date,
                            )
                            comparison[method] = {
                                "results": comparison_results,
                                "metrics": engine.calculate_metrics(comparison_results),
                            }
                    parameters = {
                        "period": period,
                        "start_date": start_date.isoformat(),
                        "end_date": end_date.isoformat(),
                        "fast": int(fast),
                        "slow": int(slow),
                        "method": primary_method,
                        "initial_capital": float(capital),
                        "commission_per_trade": float(commission_per_trade),
                        "slippage_bps": float(slippage_bps),
                        "fractional_shares": fractional_shares,
                        "price_adjustment": results.attrs["price_adjustment"],
                    }
                    try:
                        run_id = save_backtest_run(
                            ticker=ticker,
                            provider=str(
                                history.attrs.get("source", "Unknown provider")
                            ),
                            data_start=results.index[0].date().isoformat(),
                            data_end=results.index[-1].date().isoformat(),
                            parameters=parameters,
                            metrics=metrics,
                            engine_version=BACKTEST_ENGINE_VERSION,
                        )
                    except (OSError, sqlite3.Error, ValueError, TypeError) as error:
                        run_id = None
                        st.warning(
                            "Backtest finished, but its reproducibility record "
                            f"could not be saved: {error}"
                        )
                    st.session_state.backtest_result = {
                        "ticker": ticker,
                        "period": period,
                        "fast": int(fast),
                        "slow": int(slow),
                        "method": primary_method,
                        "results": results,
                        "metrics": metrics,
                        "comparison": comparison,
                        "provider": history.attrs.get("source", "Unknown provider"),
                        "data_as_of": history.attrs.get("data_as_of"),
                        "adjustment": results.attrs["price_adjustment"],
                        "quality_warnings": results.attrs["quality_warnings"],
                        "data_start": results.index[0].date(),
                        "data_end": results.index[-1].date(),
                        "run_id": run_id,
                        "parameters": parameters,
                    }
            except (
                MarketDataUnavailable,
                OSError,
                sqlite3.Error,
                TypeError,
                ValueError,
            ) as error:
                st.error(f"Backtest could not run: {error}")

    backtest_result = st.session_state.get("backtest_result")
    if backtest_result:
        metrics = backtest_result["metrics"]
        def format_metric(value, suffix=""):
            return "N/A" if value is None else f"{value:.2f}{suffix}"
        st.markdown(
            f'<div class="nova-hud-strip">RESULTS / {escape(backtest_result["ticker"])}'
            f' / {backtest_result["method"]} {backtest_result["fast"]}:{backtest_result["slow"]}'
            f' / {escape(backtest_result["period"])}</div>',
            unsafe_allow_html=True
        )
        metric_columns = st.columns(4)
        metric_columns[0].metric(
            "Strategy Return", format_metric(metrics["Total Return (%)"], "%")
        )
        metric_columns[1].metric(
            "Buy & Hold", format_metric(metrics["Benchmark Return (%)"], "%")
        )
        metric_columns[2].metric(
            "Max Drawdown",
            format_metric(metrics["Maximum Drawdown (%)"], "%"),
        )
        metric_columns[3].metric(
            "Ending Capital", f'${metrics["Ending Capital ($)"]:,.2f}'
        )
        more_metrics = st.columns(4)
        more_metrics[0].metric(
            "CAGR", format_metric(metrics["CAGR (%)"], "%")
        )
        more_metrics[1].metric(
            "Sharpe Ratio", format_metric(metrics["Sharpe Ratio"])
        )
        more_metrics[2].metric(
            "Annualized Volatility",
            format_metric(metrics["Annualized Volatility (%)"], "%"),
        )
        more_metrics[3].metric(
            "Sortino Ratio", format_metric(metrics["Sortino Ratio"])
        )
        risk_metrics = st.columns(4)
        risk_metrics[0].metric(
            "Max Drawdown Duration",
            f'{metrics["Maximum Drawdown Duration (sessions)"]} sessions',
        )
        risk_metrics[1].metric(
            "Win Rate", format_metric(metrics["Win Rate (%)"], "%")
        )
        risk_metrics[2].metric("Profit Factor", format_metric(metrics["Profit Factor"]))
        risk_metrics[3].metric("Exposure", format_metric(metrics["Exposure (%)"], "%"))
        trade_metrics = st.columns(4)
        trade_metrics[0].metric(
            "Closed Trades", metrics["Number of Trades"]
        )
        trade_metrics[1].metric(
            "Filled Orders", metrics["Position Changes"]
        )

        results = backtest_result["results"]
        st.caption(
            f'Provider: {escape(str(backtest_result["provider"]))} • HISTORICAL • '
            f'Data dates: {backtest_result["data_start"]} to '
            f'{backtest_result["data_end"]} • '
            f'Data as of: {backtest_result["data_as_of"] or "unavailable"} • '
            f'Run record: {backtest_result["run_id"] or "not saved"} • '
            f'Engine version: {BACKTEST_ENGINE_VERSION}.'
        )
        parameters = backtest_result["parameters"]
        st.caption(
            f'Adjustment: {escape(str(backtest_result["adjustment"]))} • '
            f'Starting capital: ${parameters["initial_capital"]:,.2f} • '
            f'Commission: ${parameters["commission_per_trade"]:,.2f} per filled order • '
            f'Slippage: {parameters["slippage_bps"]:,.2f} bps per side • '
            f'{"Fractional" if parameters["fractional_shares"] else "Whole"} shares • '
            f'Parameters: {parameters["method"]} {parameters["fast"]}:'
            f'{parameters["slow"]}.'
        )
        for warning in backtest_result["quality_warnings"]:
            st.warning(f"Data quality: {warning}")
        with st.expander("About these numbers"):
            st.markdown(
                "- **Total return:** `(ending equity / starting capital - 1) × 100`.\n"
                "- **CAGR:** `(ending equity / starting capital) ** "
                "(365.25 / calendar days) - 1`.\n"
                "- **Volatility:** sample standard deviation of daily returns "
                "`× sqrt(252)`.\n"
                "- **Sharpe:** mean daily return / sample standard deviation "
                "`× sqrt(252)`; risk-free rate is assumed to be zero.\n"
                "- **Sortino:** mean daily return / root-mean-square negative "
                "daily return `× sqrt(252)`.\n"
                "- **Maximum drawdown:** minimum of `(equity / running peak - 1)`, "
                "where the initial-capital value is the first peak; "
                "duration counts consecutive sessions below a prior peak.\n"
                "- **Win rate:** profitable closed round trips / closed round trips.\n"
                "- **Profit factor:** gross realized gains / absolute gross realized "
                "losses; unavailable when there are no losing closed trades.\n"
                "- **Exposure:** sessions holding shares / sessions in the test.\n"
                "- **Number of trades:** completed entry/exit round trips; filled "
                "orders are shown separately.\n"
                "- **Benchmark return:** `(ending benchmark equity / starting "
                "capital - 1) × 100`.\n"
                "- **Buy-and-hold:** benchmark shares are purchased at the first "
                "session open over the same adjusted-price period, with the same "
                "commission and slippage model.\n"
                "- In exported rows, `Signal = -1` means indicator warm-up "
                "is incomplete; `0` means cash and `1` means long."
            )
        equity_chart = go.Figure()
        equity_chart.add_trace(go.Scatter(
            x=results.index,
            y=results["Strategy_Equity"],
            name="Strategy",
            line=dict(color="#3D7BFF", width=2)
        ))
        equity_chart.add_trace(go.Scatter(
            x=results.index,
            y=results["Benchmark_Equity"],
            name="Buy & Hold",
            line=dict(color="#38BDF8", width=1.5)
        ))
        for method, result_set in backtest_result["comparison"].items():
            if method == backtest_result["method"]:
                continue
            equity_chart.add_trace(go.Scatter(
                x=result_set["results"].index,
                y=result_set["results"]["Strategy_Equity"],
                name=f"{method} crossover",
                line=dict(color="#8B5CF6", width=1.5),
            ))
        equity_chart.update_layout(
            title="SIMULATED EQUITY / STRATEGY VS BUY & HOLD",
            template="nova",
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="#0E1030",
            height=440,
            hovermode="x unified",
            margin=dict(l=55, r=25, t=65, b=45),
            font=dict(family="IBM Plex Mono, monospace", color="#E6E9FF", size=10),
            xaxis=dict(title="SESSION DATE", gridcolor="rgba(61,123,255,.09)"),
            yaxis=dict(title="ACCOUNT VALUE (USD)", tickprefix="$", gridcolor="rgba(61,123,255,.09)")
        )
        st.plotly_chart(equity_chart, use_container_width=True)
        drawdown = (
            results["Strategy_Equity"]
            / results["Strategy_Equity"].cummax().clip(lower=parameters["initial_capital"])
            - 1
        )
        drawdown_chart = go.Figure(go.Scatter(
            x=drawdown.index,
            y=drawdown * 100,
            name="Strategy drawdown",
            fill="tozeroy",
            line=dict(color="#F43F5E", width=1.5),
        ))
        drawdown_chart.update_layout(
            title="SIMULATED DRAWDOWN",
            template="nova",
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="#0E1030",
            height=280,
            yaxis=dict(title="DRAWDOWN (%)", ticksuffix="%", gridcolor="rgba(61,123,255,.09)"),
            xaxis=dict(title="SESSION DATE", gridcolor="rgba(61,123,255,.09)"),
        )
        st.plotly_chart(drawdown_chart, use_container_width=True)
        trade_log = results.loc[results["Turnover"] > 0].copy()
        st.subheader("Next-Open Order Log")
        st.dataframe(
            trade_log[
                [
                    "Target_Position",
                    "Order_Side",
                    "Shares_Traded",
                    "Open",
                    "Execution_Price",
                    "Commission",
                    "Slippage_Cost",
                    "Realized_PnL",
                    "Cash",
                    "Strategy_Equity",
                ]
            ],
            hide_index=False,
            use_container_width=True,
        )
        st.download_button(
            "DOWNLOAD BACKTEST CSV",
            data=results.to_csv(index_label="Date").encode("utf-8"),
            file_name=f'nova-backtest-{backtest_result["ticker"].lower()}.csv',
            mime="text/csv",
            key="download_backtest_csv",
        )
        if backtest_result["comparison"]:
            comparison_rows = [
                {"Strategy": method, **result_set["metrics"]}
                for method, result_set in backtest_result["comparison"].items()
            ]
            st.dataframe(pd.DataFrame(comparison_rows), hide_index=True, use_container_width=True)
        st.warning(
            "Free historical data can contain errors, delisted companies are "
            "usually missing (survivorship bias), and past results do not "
            "guarantee future performance. Commission and slippage are estimates; "
            "no orders are placed."
        )
        saved_runs = get_backtest_runs(limit=10)
        if saved_runs:
            st.subheader("Saved Run History")
            st.dataframe(
                pd.DataFrame([
                    {
                        "Run": run["id"],
                        "Saved": run["created_at"],
                        "Ticker": run["ticker"],
                        "Provider": run["provider"],
                        "Data range": f'{run["data_start"]} – {run["data_end"]}',
                        "Strategy": (
                            f'{run["parameters"]["method"]} '
                            f'{run["parameters"]["fast"]}:'
                            f'{run["parameters"]["slow"]}'
                        ),
                        "Return (%)": run["metrics"].get("Total Return (%)"),
                        "Engine": run["engine_version"],
                    }
                    for run in saved_runs
                ]),
                hide_index=True,
                use_container_width=True,
            )
    else:
        st.info("Set the test parameters, then run a backtest to compare the rule with buy-and-hold.")

# -----------------------------------------
# SYSTEM INFORMATION
# -----------------------------------------

elif page == "System Information":

    st.markdown('<p class="nova-eyebrow">NOVA // CONFIGURATION & HEALTH</p>', unsafe_allow_html=True)
    st.title("System Settings")
    st.metric(
        "App access password",
        "CONFIGURED" if access_password else "NOT CONFIGURED",
    )
    if not access_password:
        st.warning(
            "This deployment has no NOVA_ACCESS_PASSWORD gate. Restrict access "
            "at the hosting platform before storing private portfolio data."
        )

    st.subheader("Weather Location")
    weather_location_input = st.text_input(
        "City, region, or country",
        value=st.session_state.weather_location,
        key="settings_weather_location",
    )
    if st.button("SAVE WEATHER LOCATION", key="save_weather_location"):
        if not weather_location_input.strip():
            st.error("Enter a location.")
        else:
            set_app_setting("weather_location", weather_location_input.strip())
            st.session_state.weather_location = weather_location_input.strip()
            st.session_state.pop("weather_data", None)
            st.session_state.pop("weather_loaded_location", None)
            st.success("Weather location saved. Live conditions load on the command center.")

    st.subheader("Interface")
    reduce_motion_default = get_app_setting("reduce_motion", "0") == "1"
    reduce_motion = st.toggle(
        "Reduce nonessential animations",
        value=reduce_motion_default,
        key="settings_reduce_motion",
    )
    if st.button("SAVE INTERFACE PREFERENCES", key="save_interface_preferences"):
        set_app_setting("reduce_motion", "1" if reduce_motion else "0")
        st.success("Interface preference saved.")
        st.rerun()

    st.subheader("Provider & Storage Status")
    st.write(
        "- **Market data:** Yahoo Finance via yfinance; no API key configured; "
        "quotes may be delayed or unavailable.\n"
        "- **Weather:** Open-Meteo free API is for non-commercial use, subject "
        "to rate limits and CC BY 4.0 attribution.\n"
        "- **Voice:** browser speech recognition; requires supported browser and microphone permission.\n"
        f"- **Private local database:** `{escape(os.environ.get('NOVA_DATA_PATH', '~/.nova/nova.sqlite3'))}` "
        "(contains portfolio, watchlist, settings, and backtest history)."
    )
    st.markdown("[Open-Meteo current terms](https://open-meteo.com/en/terms)")
    st.caption(
        f"Persistent holdings: {len(load_persisted_holdings())} • "
        f"Radar assets: {len(get_radar_tickers())}"
    )
    if st.button("REFRESH MARKET / WEATHER CACHES", key="clear_provider_caches"):
        get_market_indices.clear()
        get_stock_data.clear()
        get_chart_data.clear()
        get_portfolio_data.clear()
        get_portfolio_intraday_data.clear()
        get_weather_for_location.clear()
        clear_news_cache()
        st.success("Cached provider responses cleared.")

