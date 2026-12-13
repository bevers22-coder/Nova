from modules.app_runtime import *

section_header("Market Screener", "NOVA // MARKET SCAN")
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

if st.button("RUN MARKET SCAN", width="stretch"):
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
                width="stretch",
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
