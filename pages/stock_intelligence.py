from modules.app_runtime import *

section_header("Stock Intelligence", "NOVA // ASSET ANALYSIS")
st.caption("PRICE ACTION / TREND / MOMENTUM / RISK")

if "stock_search_query" not in st.session_state:
    st.session_state.stock_search_query = st.session_state.get(
        "selected_ticker", "NVDA"
    )
query = st.text_input("Company name or ticker", key="stock_search_query")
period = st.pills(
    "Chart range",
    ["1d", "1w", "1mo", "3mo", "6mo", "1y", "5y"],
    default="1y",
    key="stock_chart_period",
)

if st.button("ANALYZE ASSET", width="stretch"):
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
            chart_options = st.multiselect(
                "Chart indicators",
                ["SMA", "EMA", "Bollinger", "RSI", "MACD"],
                default=["SMA", "EMA", "Bollinger", "RSI", "MACD"],
                key="stock_chart_indicators",
            )
            visible_range = st.slider(
                "Visible chart range",
                min_value=0,
                max_value=100,
                value=(0, 100),
                step=5,
                format="%d%%",
                key="stock_chart_visible_range",
            )
            start_index = int(len(chart_data) * visible_range[0] / 100)
            end_index = max(
                start_index + 1,
                int(len(chart_data) * visible_range[1] / 100),
            )
            visible_data = chart_data.iloc[start_index:end_index]
            st.plotly_chart(
                price_chart(
                    visible_data,
                    ticker,
                    [item for item in chart_options if item in {"SMA", "EMA", "Bollinger"}],
                ),
                width="stretch",
            )
            momentum_options = [
                item for item in ("RSI", "MACD") if item in chart_options
            ]
            if momentum_options:
                st.plotly_chart(
                    momentum_chart(visible_data, ticker, momentum_options),
                    width="stretch",
                )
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
                    st.dataframe(pd.DataFrame(fundamental_rows), hide_index=True, width="stretch")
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
