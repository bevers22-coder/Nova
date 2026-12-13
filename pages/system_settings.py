from modules.app_runtime import *

section_header("System Settings", "NOVA // CONFIGURATION & HEALTH")
chip(
    "ACCESS CONTROL CONFIGURED" if access_password else "PUBLIC MODE",
    kind="live" if access_password else "delayed",
    pulse=not bool(access_password),
)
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
    f"- **Private local database:** `{escape(os.environ.get('NOVA_DATA_PATH', '~/.nova/nova.sqlite3'))}` "
    "(contains portfolio, watchlist, settings, and backtest history); "
    "`data/nova.db` contains radar, transactions, and dividends."
)
st.markdown("[Open-Meteo current terms](https://open-meteo.com/en/terms)")
st.caption(
    f"Persistent holdings: {len(load_persisted_holdings())} • "
    f"Radar assets: {len(get_radar_tickers())}"
)
st.subheader("Database Backup")
st.caption(
    "The backup includes both NOVA SQLite databases: portfolio/settings and "
    "watchlist/backtest history, plus transactions/dividends/radar."
)
st.download_button(
    "Download backup",
    data=create_database_backup(),
    file_name=f"nova-backup-{datetime.now().date().isoformat()}.zip",
    mime="application/zip",
    key="download_database_backup",
)
backup_upload = st.file_uploader(
    "Choose a NOVA backup ZIP to restore",
    type=["zip"],
    key="restore_database_backup_file",
)
confirm_restore = st.checkbox(
    "I understand this replaces the current NOVA database contents.",
    key="confirm_database_restore",
)
if st.button(
    "Restore backup",
    disabled=backup_upload is None or not confirm_restore,
    key="restore_database_backup",
):
    try:
        restore_database_backup(backup_upload.getvalue())
    except (OSError, sqlite3.Error, ValueError) as error:
        st.error(f"Could not restore the NOVA database backup: {error}")
    else:
        st.success("NOVA database backup restored.")
        st.rerun()

if st.button("REFRESH MARKET / WEATHER CACHES", key="clear_provider_caches"):
    get_market_indices.clear()
    get_stock_data_batch.clear()
    get_chart_data.clear()
    get_portfolio_data.clear()
    get_portfolio_intraday_data.clear()
    get_weather_for_location.clear()
    clear_news_cache()
    st.success("Cached provider responses cleared.")
