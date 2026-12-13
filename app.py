import streamlit as st

st.set_page_config(
    page_title="Nova | Market Intelligence",
    page_icon="✦",
    layout="wide",
    initial_sidebar_state="collapsed",
)

from modules.app_runtime import initialize_runtime, render_topbar

initialize_runtime()
render_topbar()

navigation = st.navigation(
    [
        st.Page("pages/command_center.py", title="Command Center", icon="🏠", default=True),
        st.Page("pages/stock_intelligence.py", title="Stock Intelligence", icon="📈"),
        st.Page("pages/market_screener.py", title="Market Screener", icon="🔎"),
        st.Page("pages/backtesting_lab.py", title="Backtesting Lab", icon="🧪"),
        st.Page("pages/galaxy_radar.py", title="Galaxy Radar", icon="🌌"),
        st.Page("pages/portfolio_analytics.py", title="Portfolio Analytics", icon="💼"),
        st.Page("pages/system_settings.py", title="System Settings", icon="⚙️"),
    ],
    position="top",
)
navigation.run()
