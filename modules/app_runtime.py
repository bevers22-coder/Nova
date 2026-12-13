
import json
import hmac
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from html import escape
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st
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
from modules.database_backup import (
    create_database_backup,
    restore_database_backup,
)
from modules.backtesting import BACKTEST_ENGINE_VERSION, VeyroBacktester
from modules.live_tasks import submit_live_task
from modules.market_engine import (
    MarketDataUnavailable,
    market_engine,
    split_multi_symbol_data,
)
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
from modules.refresh_intervals import (
    QUOTE_REFRESH_INTERVAL_SECONDS,
)
from ui.components import (
    card,
    chip,
    count_up_metric,
    render_topbar,
    section_header,
    tile_selector,
)
from ui.theme import apply_theme

access_password = ""
reduce_motion_enabled = False
persisted_holdings = {}
persisted_transactions = []
transaction_share_totals = {}


def initialize_runtime() -> None:
    global access_password, reduce_motion_enabled
    global persisted_holdings, persisted_transactions, transaction_share_totals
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

    seed_holdings_value = os.environ.get("NOVA_SEED_HOLDINGS")
    if not seed_holdings_value:
        try:
            seed_holdings_value = st.secrets.get("NOVA_SEED_HOLDINGS")
        except (FileNotFoundError, AttributeError):
            seed_holdings_value = None

    seed_holdings = None
    if seed_holdings_value:
        try:
            seed_holdings = (
                json.loads(seed_holdings_value)
                if isinstance(seed_holdings_value, str)
                else dict(seed_holdings_value)
            )
            if not isinstance(seed_holdings, dict):
                raise ValueError("NOVA_SEED_HOLDINGS must be a JSON ticker-to-shares object.")
        except (TypeError, ValueError, json.JSONDecodeError) as error:
            st.error(f"Invalid NOVA_SEED_HOLDINGS secret: {error}")
            st.stop()

    try:
        initialize_storage(seed_holdings)
        initialize_radar_storage(get_watchlist())
    except (OSError, sqlite3.Error, ValueError) as error:
        st.error(f"Nova's private local storage could not be opened: {error}")
        st.stop()

    if not access_password:
        st.error(
            "PUBLIC MODE — NO PASSWORD PROTECTION. Anyone who can access this app "
            "may view portfolio positions and saved research data. Set "
            "NOVA_ACCESS_PASSWORD and restrict hosting access before using private data."
        )

    reduce_motion_enabled = get_app_setting("reduce_motion", "0") == "1"
    apply_theme(reduce_motion=reduce_motion_enabled)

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

# -----------------------------------------
# DATA FUNCTIONS
# -----------------------------------------

def _prepare_stock_data(data):
    data = data.copy()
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


@st.cache_data(ttl=300)
def get_stock_data_batch(tickers, period="5y"):
    symbols = tuple(dict.fromkeys(tickers))
    if not symbols:
        return {}

    def download_batch(batch):
        data = market_engine.download(
            batch[0] if len(batch) == 1 else list(batch),
            period=period,
            auto_adjust=True,
            progress=False,
            group_by="column",
        )
        return split_multi_symbol_data(data, batch)

    batch_error = None
    try:
        histories = download_batch(symbols)
    except MarketDataUnavailable as error:
        if len(symbols) == 1:
            raise
        batch_error = error
        histories = {symbol: pd.DataFrame() for symbol in symbols}

    missing = tuple(
        symbol for symbol, history in histories.items()
        if history.empty
    )
    if missing and len(symbols) > 1:
        failures = []
        for symbol in missing:
            try:
                histories[symbol] = download_batch((symbol,))[symbol]
            except MarketDataUnavailable as error:
                failures.append(f"{symbol}: {error}")
        if batch_error and not any(not history.empty for history in histories.values()):
            raise MarketDataUnavailable(
                f"Batch history failed ({batch_error}); single-symbol retries "
                f"also failed: {'; '.join(failures)}"
            ) from batch_error

    return {
        symbol: _prepare_stock_data(history)
        for symbol, history in histories.items()
    }


def get_stock_data(ticker, period="5y"):
    return get_stock_data_batch((ticker,), period).get(ticker, pd.DataFrame())


@st.cache_data(ttl=QUOTE_REFRESH_INTERVAL_SECONDS, show_spinner=False)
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
def get_portfolio_data(tickers, period="10y"):
    symbols = tuple(dict.fromkeys(tickers))
    if not symbols:
        return {}
    data = market_engine.download(
        symbols[0] if len(symbols) == 1 else list(symbols),
        period=period,
        auto_adjust=False,
        actions=True,
        progress=False,
        group_by="column",
    )
    histories = split_multi_symbol_data(data, symbols)
    results = {}
    for symbol, history in histories.items():
        if history.empty or "Close" not in history.columns:
            results[symbol] = pd.DataFrame()
            continue
        columns = ["Close"]
        for action_or_price in ("Adj Close", "Stock Splits", "Dividends"):
            if action_or_price in history.columns:
                columns.append(action_or_price)
        result = history[columns].dropna(subset=["Close"])
        result.attrs.update(history.attrs)
        if "Adj Close" in result:
            result.attrs["price_adjustment"] = (
                "Raw close for valuation; adjusted close for total-return analysis"
            )
        else:
            result.attrs["price_adjustment_warning"] = (
                "Split/dividend adjustment unavailable from this provider"
            )
        results[symbol] = result
    return results


@st.cache_data(ttl=QUOTE_REFRESH_INTERVAL_SECONDS)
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


def price_chart(data, ticker, indicators=()):
    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.04,
        row_heights=[0.78, 0.22],
        specs=[[{"secondary_y": False}], [{"secondary_y": False}]],
    )
    if {"Open", "High", "Low", "Close"}.issubset(data.columns):
        fig.add_trace(
            go.Candlestick(
                x=data.index,
                open=data["Open"],
                high=data["High"],
                low=data["Low"],
                close=data["Close"],
                name="OHLC",
                increasing_line_color="#34D399",
                decreasing_line_color="#F43F5E",
            ),
            row=1,
            col=1,
        )
    else:
        fig.add_trace(
            go.Scatter(
                x=data.index,
                y=data["Close"],
                name="Close",
                line=dict(color="#38BDF8", width=2),
            ),
            row=1,
            col=1,
        )

    overlay_columns = {
        "SMA": (("SMA20", "#38BDF8"), ("SMA50", "#3D7BFF"), ("SMA200", "#8B5CF6")),
        "EMA": (("EMA20", "#67E8F9"),),
        "Bollinger": (("BB_Upper", "#8B5CF6"), ("BB_Lower", "#8B5CF6")),
    }
    for indicator in indicators:
        for column, color in overlay_columns.get(indicator, ()):
            if column not in data:
                continue
            fig.add_trace(
                go.Scatter(
                    x=data.index,
                    y=data[column],
                    name=column,
                    line=dict(color=color, width=1.2, dash="dot" if "BB_" in column else "solid"),
                ),
                row=1,
                col=1,
            )
    if "Volume" in data:
        fig.add_trace(
            go.Bar(
                x=data.index,
                y=data["Volume"],
                name="Volume",
                marker_color="rgba(56,189,248,.42)",
            ),
            row=2,
            col=1,
        )
        if "AverageVolume20" in data:
            fig.add_trace(
                go.Scatter(
                    x=data.index,
                    y=data["AverageVolume20"],
                    name="20D average volume",
                    line=dict(color="#8B5CF6", width=1.2),
                ),
                row=2,
                col=1,
            )

    fig.update_layout(
        title=f"{ticker} // PRICE ACTION & VOLUME",
        template="nova",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="#0E1030",
        height=560,
        hovermode="x unified",
        margin=dict(l=55, r=25, t=70, b=45),
        legend=dict(orientation="h", y=1.12, font=dict(size=10)),
        font=dict(family="IBM Plex Mono, monospace", color="#E6E9FF", size=10),
        xaxis_rangeslider_visible=False,
        xaxis=dict(title="SESSION DATE", showgrid=True, gridcolor="rgba(61,123,255,.09)", tickformat="%b %y"),
        yaxis=dict(title="PRICE (USD)", showgrid=True, gridcolor="rgba(61,123,255,.09)", tickprefix="$", tickformat=",.2f", separatethousands=True),
        yaxis2=dict(title="VOLUME", showgrid=False, tickformat=",.3s"),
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


def momentum_chart(data, ticker, indicators=("RSI", "MACD")):
    fig = go.Figure()
    if "RSI" in indicators:
        fig.add_trace(go.Scatter(
            x=data.index, y=data["RSI14"], name="RSI (14)",
            line=dict(color="#38BDF8", width=1.7),
            hovertemplate="%{x|%b %d, %Y}<br>RSI: %{y:.2f}<extra></extra>"
        ))
        fig.add_hline(y=70, line_dash="dot", line_color="#8B5CF6", annotation_text="70")
        fig.add_hline(y=30, line_dash="dot", line_color="#38BDF8", annotation_text="30")
    if "MACD" in indicators:
        fig.add_trace(go.Scatter(
            x=data.index, y=data["MACD"], name="MACD",
            line=dict(color="#3D7BFF", width=1.4),
            hovertemplate="%{x|%b %d, %Y}<br>MACD: %{y:.4f}<extra></extra>"
        ))
        fig.add_trace(go.Scatter(
            x=data.index, y=data["MACD_Signal"], name="Signal",
            line=dict(color="#8B5CF6", width=1.2, dash="dash"),
            hovertemplate="%{x|%b %d, %Y}<br>Signal: %{y:.4f}<extra></extra>"
        ))
        fig.add_trace(go.Bar(
            x=data.index, y=data["MACD_Histogram"], name="MACD histogram",
            marker_color="#38BDF8", opacity=.55,
            hovertemplate="%{x|%b %d, %Y}<br>Histogram: %{y:.4f}<extra></extra>"
        ))
    fig.update_layout(
        title=f"{ticker} // MOMENTUM: {' & '.join(indicators)}",
        template="nova",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="#0E1030",
        height=370,
        margin=dict(l=60, r=60, t=65, b=45),
        hovermode="x unified",
        font=dict(family="IBM Plex Mono, monospace", color="#E6E9FF", size=10),
        legend=dict(orientation="h", y=1.12, font=dict(size=10)),
        xaxis=dict(title="SESSION DATE", showgrid=True, gridcolor="rgba(61,123,255,.09)", tickformat="%b %y"),
        yaxis=dict(title="INDICATOR VALUE", showgrid=True, gridcolor="rgba(61,123,255,.09)"),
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
            quotes.append({
                "ticker": symbol,
                "price": None,
                "change_pct": None,
                "as_of": None,
            })
            continue
        series = prices[symbol].dropna()
        latest = float(series.iloc[-1]) if not series.empty else None
        previous = float(series.iloc[-2]) if len(series) > 1 else None
        quotes.append({
            "ticker": symbol,
            "price": latest,
            "change_pct": (
                (latest / previous - 1) * 100
                if latest is not None and previous else None
            ),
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
            direction = (
                "up" if quote["change_pct"] is not None and quote["change_pct"] > 0
                else "down" if quote["change_pct"] is not None and quote["change_pct"] < 0
                else "flat"
            )
            ticker_parts.append(
                f'<span class="nova-ticker-item" data-direction="{direction}">'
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
        st.markdown(
            '<div class="nova-skeleton"></div>'
            '<div class="nova-skeleton" style="width:82%"></div>'
            '<div class="nova-skeleton" style="width:64%"></div>',
            unsafe_allow_html=True,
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

__all__ = [name for name in globals() if not name.startswith("__")]
