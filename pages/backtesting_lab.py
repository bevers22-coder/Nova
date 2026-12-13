from modules.app_runtime import *

section_header("Backtesting Lab", "NOVA // HISTORICAL SIMULATION")
st.caption("RULE-BASED RESEARCH / LONG OR CASH / NO LIVE ORDERS")

setup_tab, results_tab, trades_tab = st.tabs(["Setup", "Results", "Trades"])

with setup_tab:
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

with results_tab:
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
        equity_peak = results["Strategy_Equity"].cummax().clip(
            lower=parameters["initial_capital"]
        )
        equity_chart.add_trace(go.Scatter(
            x=results.index,
            y=equity_peak,
            name="Strategy peak",
            line=dict(color="rgba(244,63,94,0)", width=0),
            showlegend=False,
            hoverinfo="skip",
        ))
        equity_chart.add_trace(go.Scatter(
            x=results.index,
            y=results["Strategy_Equity"],
            name="Strategy",
            line=dict(color="#38BDF8", width=2),
            fill="tonexty",
            fillcolor="rgba(244,63,94,.12)",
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
        st.plotly_chart(equity_chart, width="stretch")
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
        st.plotly_chart(drawdown_chart, width="stretch")
        if backtest_result["comparison"]:
            comparison_rows = [
                {"Strategy": method, **result_set["metrics"]}
                for method, result_set in backtest_result["comparison"].items()
            ]
            st.dataframe(pd.DataFrame(comparison_rows), hide_index=True, width="stretch")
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
                width="stretch",
            )
    else:
        st.info("Set the test parameters, then run a backtest to compare the rule with buy-and-hold.")

with trades_tab:
    if backtest_result:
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
            width="stretch",
        )
        st.download_button(
            "DOWNLOAD BACKTEST CSV",
            data=results.to_csv(index_label="Date").encode("utf-8"),
            file_name=f'nova-backtest-{backtest_result["ticker"].lower()}.csv',
            mime="text/csv",
            key="download_backtest_csv",
        )
