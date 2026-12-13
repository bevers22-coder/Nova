from modules.app_runtime import *

section_header("Galaxy Intelligence Radar", "NOVA // DISCOVERED ASSETS")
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
    try:
        radar_history = get_stock_data_batch(tuple(st.session_state.radar), "1y")
    except MarketDataUnavailable as error:
        radar_history = {}
        radar_errors.append(str(error))
    for ticker in st.session_state.radar:
        try:
            data = radar_history.get(ticker, pd.DataFrame())
            if data.empty:
                radar_errors.append(f"{ticker}: no current price history")
                radar_rows.append({
                    "Ticker": ticker,
                    "Latest Price": None,
                    "Day Change (%)": None,
                    "1Y Return (%)": None,
                    "Volatility (%)": None,
                    "Sharpe": None,
                    "Trend": [],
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
                "Trend": data["Close"].tail(30).dropna().tolist(),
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
                "Trend": [],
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
        width="stretch",
        hide_index=True,
        column_config={
            "Trend": st.column_config.LineChartColumn("Trend"),
        },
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
