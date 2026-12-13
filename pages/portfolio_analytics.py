from modules.app_runtime import *

with st.container(key="portfolio-dashboard"):
    section_header("Portfolio Intelligence", "NOVA // PORTFOLIO SYSTEM")
    st.caption("HOLDINGS / ALLOCATION / HISTORICAL RISK & PERFORMANCE")
    overview_tab, holdings_tab, performance_tab, dividends_tab, risk_tab = st.tabs(
        ["Overview", "Holdings", "Performance", "Dividends", "Risk"]
    )

    st.caption(
        "Enter the shares in your account below. Nova is not connected to a "
        "brokerage and does not import positions or transactions."
    )
    with holdings_tab:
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
        if save_col.button("SAVE HOLDING", type="primary", width="stretch"):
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
            width="stretch",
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
    download_tickers = tuple(dict.fromkeys([*portfolio_tickers, "SPY"]))
    for ticker in portfolio_tickers:
        data_errors[ticker] = "No closing-price history was returned."
    benchmark_error = None
    try:
        batch_history = get_portfolio_data(download_tickers)
    except MarketDataUnavailable:
        batch_history = {}
    for ticker in download_tickers:
        history = batch_history.get(ticker, pd.DataFrame())
        if history.empty:
            try:
                history = get_portfolio_data((ticker,)).get(
                    ticker, pd.DataFrame()
                )
            except MarketDataUnavailable as error:
                if ticker == "SPY":
                    benchmark_error = str(error)
                else:
                    data_errors[ticker] = str(error)
                continue
        if history.empty:
            if ticker == "SPY":
                benchmark_error = "SPY history was empty."
            else:
                data_errors[ticker] = "No closing-price history was returned."
            continue
        if ticker == "SPY":
            benchmark_error = None
        else:
            data_errors.pop(ticker, None)
        price_history[ticker] = history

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

    with holdings_tab:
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

    with dividends_tab:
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
            frame["Trend"] = frame["Ticker"].map(
                lambda symbol: (
                    price_history[symbol]["Close"].tail(30).dropna().tolist()
                    if symbol in price_history and "Close" in price_history[symbol]
                    else []
                )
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
                            "Trend": [],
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
            with overview_tab:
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
            with risk_tab:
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

            with holdings_tab:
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
                    width="stretch",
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
                        "Trend": st.column_config.LineChartColumn("Trend"),
                    }
                )
                if not transaction_rows.empty:
                    st.subheader("Transaction History")
                    st.dataframe(
                        transaction_rows,
                        width="stretch",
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
            with performance_tab:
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
            with dividends_tab:
                st.metric(
                    "Dividends received / recorded",
                    f"${calculate_dividend_income(portfolio_transactions, all_dividends, split_events):,.2f}",
                )
            with risk_tab:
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

            with overview_tab:
                fig = go.Figure(go.Treemap(
                    labels=included_frame["Ticker"],
                    parents=[""] * len(included_frame),
                    values=included_frame["Market Value"],
                    marker=dict(
                        colors=included_frame["Weight (%)"],
                        colorscale=[
                            [0, "#0E1030"],
                            [0.5, "#3D7BFF"],
                            [1, "#38BDF8"],
                        ],
                        line=dict(color="#060818", width=2),
                        colorbar=dict(title="Weight (%)"),
                    ),
                    texttemplate="%{label}<br>$%{value:,.0f}<br>%{percentRoot:.1%}",
                    hovertemplate="%{label}<br>$%{value:,.2f}<extra></extra>",
                ))
                fig.update_layout(
                    title="PORTFOLIO ALLOCATION TREEMAP",
                    template="nova",
                    paper_bgcolor="rgba(0,0,0,0)",
                    plot_bgcolor="rgba(0,0,0,0)",
                    font=dict(color="#E6E9FF", family="IBM Plex Mono, monospace"),
                    title_font=dict(color="#38BDF8"),
                    legend=dict(font=dict(color="#E6E9FF"))
                )
                st.plotly_chart(fig, width="stretch")

            with risk_tab:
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
                            width="stretch",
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

            with risk_tab:
                if len(frame) > 1:
                    section_header("Holdings Correlation")
                    correlation = analytics.correlation
                    correlation_chart = go.Figure(go.Heatmap(
                        z=correlation.to_numpy(),
                        x=correlation.columns,
                        y=correlation.index,
                        zmin=-1,
                        zmax=1,
                        colorscale=[
                            [0, "#8B5CF6"],
                            [0.5, "#0E1030"],
                            [1, "#38BDF8"],
                        ],
                        text=np.round(correlation.to_numpy(), 2),
                        texttemplate="%{text}",
                        hovertemplate="%{y} / %{x}: %{z:.2f}<extra></extra>",
                    ))
                    correlation_chart.update_layout(
                        title="CORRELATION OF AVAILABLE DAILY RETURNS",
                        template="nova",
                        paper_bgcolor="rgba(0,0,0,0)",
                        plot_bgcolor="#0E1030",
                    )
                    st.plotly_chart(
                        correlation_chart,
                        width="stretch",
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
