from modules.app_runtime import *

section_header("NOVA / Command Center", "NOVA // MARKET INTELLIGENCE SYSTEM")
st.caption("Research only, no trade execution.")
with card("Market research console"):
    st.write("Discover an asset, inspect its signals, or scan a custom universe.")

render_naperville_context()

st.subheader("Market Pulse / Major Indices")
render_market_pulse()
render_market_schedule()
st.subheader("Watchlist / Portfolio Quote Tape")
render_watchlist_ticker()

st.markdown("### SYSTEM STATUS")

col1, col2, col3 = st.columns(3)

col1.metric("Research Modules", 7)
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

st.subheader("Asset Discovery")
st.caption(
    "Enter a company name or ticker to locate its market symbol."
)
command = st.text_input(
    "Enter a company name or ticker",
    placeholder="Example: NVIDIA, AAPL, Microsoft...",
    key="asset_command"
)

if st.button("RESOLVE ASSET", width="stretch"):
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

watchlist_symbols = tuple(dict.fromkeys(
    [*st.session_state.portfolio, *st.session_state.radar]
))
try:
    watchlist_history = get_stock_data_batch(watchlist_symbols, "1mo")
except MarketDataUnavailable as error:
    watchlist_history = {}
    st.warning(f"Watchlist sparklines are unavailable: {error}")
portfolio_table = pd.DataFrame([
    {
        "Ticker": ticker,
        "Shares": shares,
        "Trend": (
            watchlist_history[ticker]["Close"].tail(30).dropna().tolist()
            if ticker in watchlist_history else []
        ),
    }
    for ticker, shares in st.session_state.portfolio.items()
])

st.dataframe(
    portfolio_table,
    width="stretch",
    hide_index=True,
    column_config={
        "Trend": st.column_config.LineChartColumn("Trend"),
    },
)
if st.button("LOAD HOLDINGS / RADAR MOVERS", key="load_watchlist_movers"):
    mover_rows = []
    symbols = tuple(dict.fromkeys(
        [*st.session_state.portfolio, *st.session_state.radar]
    ))
    try:
        mover_history = get_stock_data_batch(symbols, "5d")
    except MarketDataUnavailable as error:
        st.warning(f"Watchlist history is unavailable: {error}")
        mover_history = {}
    for symbol, history in mover_history.items():
        if len(history) > 1:
            prior = float(history["Close"].iloc[-2])
            latest = float(history["Close"].iloc[-1])
            mover_rows.append({
                "Ticker": symbol,
                "Latest Price": latest,
                "Change (%)": (latest / prior - 1) * 100 if prior else np.nan,
                "Last Updated": str(history.index[-1]),
            })
    st.session_state.command_movers = mover_rows
movers = st.session_state.get("command_movers", [])
if movers:
    st.dataframe(
        pd.DataFrame(movers).sort_values("Change (%)", ascending=False),
        hide_index=True,
        width="stretch",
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
