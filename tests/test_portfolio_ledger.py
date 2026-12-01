import unittest

import pandas as pd

from modules.portfolio import (
    build_portfolio_performance,
    calculate_dividend_income,
    calculate_portfolio_analytics,
    calculate_transaction_ledger,
    calculate_xirr,
    reconcile_display_values,
)


def transaction(row_id, ticker, kind, shares, price, fees, day):
    return {
        "id": row_id,
        "ticker": ticker,
        "type": kind,
        "shares": shares,
        "price": price,
        "fees": fees,
        "date": day,
    }


class PortfolioLedgerTests(unittest.TestCase):
    def test_average_cost_and_fifo_multiple_lots_partial_sell(self):
        transactions = [
            transaction(1, "AAA", "BUY", 10, 10, 1, "2025-01-02"),
            transaction(2, "AAA", "BUY", 10, 20, 1, "2025-01-03"),
            transaction(3, "AAA", "SELL", 5, 30, 2, "2025-01-06"),
        ]

        average, average_rows = calculate_transaction_ledger(
            transactions, "Average cost"
        )
        fifo, fifo_rows = calculate_transaction_ledger(transactions, "FIFO")

        self.assertAlmostEqual(average.iloc[0]["Shares"], 15)
        self.assertAlmostEqual(average.iloc[0]["Cost Basis"], 226.5)
        self.assertAlmostEqual(
            average_rows.iloc[-1]["Realized P/L"], 72.5
        )
        self.assertAlmostEqual(fifo.iloc[0]["Cost Basis"], 251.5)
        self.assertAlmostEqual(fifo_rows.iloc[-1]["Realized P/L"], 97.5)

    def test_split_adjusts_open_shares_and_per_share_basis(self):
        transactions = [
            transaction(1, "AAA", "BUY", 10, 100, 0, "2025-01-02"),
            transaction(2, "AAA", "SELL", 10, 60, 0, "2025-01-20"),
        ]
        split_events = {
            "AAA": [{"date": "2025-01-10", "ratio": 2}],
        }

        holdings, rows = calculate_transaction_ledger(
            transactions,
            "FIFO",
            split_events=split_events,
        )

        self.assertAlmostEqual(holdings.iloc[0]["Shares"], 10)
        self.assertAlmostEqual(holdings.iloc[0]["Cost Basis"], 500)
        self.assertAlmostEqual(holdings.iloc[0]["Average Cost / Share"], 50)
        self.assertAlmostEqual(rows.iloc[-1]["Realized P/L"], 100)

    def test_missing_and_stale_price_is_excluded_not_zeroed(self):
        histories = {
            "AAA": pd.DataFrame(
                {"Close": [10]},
                index=pd.to_datetime(["2025-01-01"]),
            ),
            "BBB": pd.DataFrame(
                {"Close": [20]},
                index=pd.to_datetime(["2026-03-20"]),
            ),
        }

        analytics = calculate_portfolio_analytics(
            {"AAA": 2, "BBB": 3},
            histories,
            now=pd.Timestamp("2026-03-23", tz="UTC"),
        )
        rows = analytics.holdings.set_index("Ticker")

        self.assertEqual(analytics.total_value, 60)
        self.assertIn("AAA", analytics.excluded_tickers)
        self.assertTrue(pd.isna(rows.loc["AAA", "Market Value"]))
        self.assertEqual(rows.loc["BBB", "Market Value"], 60)
        self.assertEqual(rows.loc["BBB", "Weight (%)"], 100)

    def test_unknown_price_row_is_excluded_and_listed(self):
        analytics = calculate_portfolio_analytics(
            {"AAA": 2},
            {},
            now=pd.Timestamp("2026-03-23", tz="UTC"),
        )

        self.assertEqual(analytics.total_value, 0)
        self.assertEqual(analytics.excluded_tickers, ["AAA"])
        self.assertTrue(pd.isna(analytics.holdings.iloc[0]["Latest Price"]))

    def test_dividend_income_uses_shares_after_splits(self):
        transactions = [
            transaction(1, "AAA", "BUY", 10, 100, 0, "2025-01-02"),
            transaction(2, "AAA", "BUY", 5, 50, 0, "2025-01-15"),
        ]
        dividends = [
            {"ticker": "AAA", "amount_per_share": 1, "date": "2025-01-20"},
            {"ticker": "AAA", "amount_per_share": 1, "date": "2025-01-05"},
        ]
        income = calculate_dividend_income(
            transactions,
            dividends,
            {"AAA": [{"date": "2025-01-10", "ratio": 2}]},
        )

        self.assertEqual(income, 35)

    def test_xirr_matches_one_year_ten_percent_example(self):
        result = calculate_xirr([
            ("2024-01-01", -1_000),
            ("2024-12-31", 1_100),
        ])

        self.assertAlmostEqual(result, 0.1, places=5)

    def test_day_change_uses_quote_and_prior_close(self):
        history = pd.DataFrame(
            {"Close": [100, 105], "Adj Close": [100, 105]},
            index=pd.to_datetime(["2026-03-20", "2026-03-23"]),
        )
        analytics = calculate_portfolio_analytics(
            {"AAA": 3},
            {"AAA": history},
            now=pd.Timestamp("2026-03-23 20:00", tz="UTC"),
        )

        self.assertEqual(analytics.holdings.iloc[0]["Day Change ($)"], 15)

    def test_hand_calculated_three_holding_totals_and_weights(self):
        transactions = [
            transaction(1, "AAA", "BUY", 2, 10, 1, "2026-03-20"),
            transaction(2, "BBB", "BUY", 3, 4, 0, "2026-03-20"),
            transaction(3, "CCC", "BUY", 1, 18, 1, "2026-03-20"),
        ]
        ledger, _ = calculate_transaction_ledger(transactions)
        history = {}
        for ticker, previous, latest in (
            ("AAA", 11, 12),
            ("BBB", 4, 5),
            ("CCC", 18, 20),
        ):
            history[ticker] = pd.DataFrame(
                {"Close": [previous, latest], "Adj Close": [previous, latest]},
                index=pd.to_datetime(["2026-03-20", "2026-03-23"]),
            )
        positions = dict(zip(ledger["Ticker"], ledger["Shares"]))
        analytics = calculate_portfolio_analytics(
            positions,
            history,
            now=pd.Timestamp("2026-03-23 20:00", tz="UTC"),
        )

        self.assertEqual(analytics.total_value, 59)
        self.assertEqual(analytics.daily_change_amount, 7)
        ledger_rows = ledger.set_index("Ticker")
        self.assertEqual(ledger_rows.loc["AAA", "Cost Basis"], 21)
        self.assertEqual(ledger_rows.loc["BBB", "Cost Basis"], 12)
        self.assertEqual(ledger_rows.loc["CCC", "Cost Basis"], 19)
        self.assertAlmostEqual(
            analytics.holdings["Weight (%)"].sum(),
            100,
        )

    def test_display_totals_and_weights_reconcile_after_rounding(self):
        values = pd.Series(
            {"AAA": 100.005, "BBB": 100.005, "CCC": 100.005}
        )
        displayed_values, displayed_weights = reconcile_display_values(
            values,
            float(values.sum()),
        )

        self.assertEqual(round(float(displayed_values.sum()), 2), round(float(values.sum()), 2))
        self.assertEqual(float(displayed_weights.sum()), 100.0)

    def test_slow_loop_matches_portfolio_rows_and_day_change(self):
        histories = {
            "AAA": pd.DataFrame(
                {"Close": [10, 12], "Adj Close": [10, 12]},
                index=pd.to_datetime(["2026-03-20", "2026-03-23"]),
            ),
            "BBB": pd.DataFrame(
                {"Close": [20, 19], "Adj Close": [20, 19]},
                index=pd.to_datetime(["2026-03-20", "2026-03-23"]),
            ),
        }
        positions = {"AAA": 3.0, "BBB": 2.0}
        expected_value = 0.0
        expected_change = 0.0
        for ticker, shares in positions.items():
            quotes = histories[ticker]["Close"].tolist()
            expected_value += shares * quotes[-1]
            expected_change += shares * (quotes[-1] - quotes[-2])

        analytics = calculate_portfolio_analytics(
            positions,
            histories,
            now=pd.Timestamp("2026-03-23 20:00", tz="UTC"),
        )

        self.assertEqual(analytics.total_value, expected_value)
        self.assertEqual(analytics.daily_change_amount, expected_change)
        self.assertAlmostEqual(
            float(analytics.holdings["Market Value"].sum()),
            expected_value,
        )

    def test_performance_rebuilds_share_changes_and_dividends(self):
        transactions = [
            transaction(1, "AAA", "BUY", 10, 10, 0, "2025-01-06"),
            transaction(2, "AAA", "BUY", 5, 12, 0, "2025-01-08"),
        ]
        index = pd.to_datetime(["2025-01-06", "2025-01-07", "2025-01-08"])
        history = pd.DataFrame(
            {"Close": [10, 11, 12], "Adj Close": [10, 11, 12]},
            index=index,
        )
        performance = build_portfolio_performance(
            transactions,
            {"AAA": history},
            {"AAA": 15},
            [{"ticker": "AAA", "amount_per_share": 1, "date": "2025-01-08"}],
            as_of="2025-01-08",
        )

        self.assertEqual(performance["history"].iloc[-1]["Market Value"], 180)
        self.assertEqual(performance["dividend_income"], 10)
        self.assertAlmostEqual(performance["history"].iloc[-1]["Portfolio Value"], 180)
        expected_xirr = calculate_xirr([
            ("2025-01-06", -100),
            ("2025-01-08", -50),
            ("2025-01-08", 180),
        ])
        self.assertAlmostEqual(
            performance["money_weighted_return_pct"],
            expected_xirr,
        )

    def test_performance_keeps_sale_proceeds_and_dividends_as_cash(self):
        transactions = [
            transaction(1, "AAA", "BUY", 10, 10, 0, "2025-01-06"),
            transaction(2, "AAA", "SELL", 5, 12, 0, "2025-01-08"),
        ]
        history = pd.DataFrame(
            {"Close": [10, 11, 12], "Adj Close": [10, 11, 12]},
            index=pd.to_datetime(["2025-01-06", "2025-01-07", "2025-01-08"]),
        )
        performance = build_portfolio_performance(
            transactions,
            {"AAA": history},
            {"AAA": 5},
            [{"ticker": "AAA", "amount_per_share": 1, "date": "2025-01-08"}],
            as_of="2025-01-08",
        )

        self.assertEqual(performance["history"].iloc[-1]["Market Value"], 60)
        self.assertEqual(performance["ending_cash"], 70)
        self.assertEqual(performance["history"].iloc[-1]["Portfolio Value"], 130)
        self.assertEqual(performance["dividend_income"], 10)
        expected_xirr = calculate_xirr([
            ("2025-01-06", -100),
            ("2025-01-08", 130),
        ])
        self.assertAlmostEqual(
            performance["money_weighted_return_pct"],
            expected_xirr,
        )

    def test_undated_opening_positions_start_twr_at_first_transaction(self):
        transactions = [
            transaction(1, "AAA", "SELL", 5, 12, 0, "2025-01-08"),
        ]
        history = pd.DataFrame(
            {"Close": [10, 11, 12], "Adj Close": [10, 11, 12]},
            index=pd.to_datetime(["2025-01-06", "2025-01-07", "2025-01-08"]),
        )
        opening = {"AAA": {"shares": 10, "cost_basis": None}}
        holdings, _ = calculate_transaction_ledger(
            transactions,
            "FIFO",
            opening_positions=opening,
        )
        performance = build_portfolio_performance(
            transactions,
            {"AAA": history},
            dict(zip(holdings["Ticker"], holdings["Shares"])),
            opening_positions=opening,
            as_of="2025-01-08",
        )

        self.assertEqual(performance["history"].iloc[-1]["Portfolio Value"], 120)
        self.assertIsNone(performance["money_weighted_return_pct"])
        self.assertTrue(any("Legacy opening positions" in warning for warning in performance["warnings"]))

    def test_benchmark_alignment_uses_dates_and_excludes_benchmark_from_portfolio(self):
        index = pd.bdate_range("2025-01-06", periods=30)
        stock_close = pd.Series(range(100, 130), index=index, dtype=float)
        benchmark_close = pd.Series(range(200, 230), index=index, dtype=float)
        stock = pd.DataFrame(
            {"Close": stock_close, "Adj Close": stock_close},
            index=index,
        )
        benchmark = pd.DataFrame(
            {"Close": benchmark_close, "Adj Close": benchmark_close},
            index=index,
        )
        benchmark = pd.concat([
            benchmark,
            pd.DataFrame(
                {"Close": [999], "Adj Close": [999]},
                index=pd.to_datetime(["2025-03-01"]),
            ),
        ])
        transactions = [
            transaction(1, "AAA", "BUY", 1, 100, 0, index[0].date().isoformat()),
        ]
        performance = build_portfolio_performance(
            transactions,
            {"AAA": stock, "SPY": benchmark},
            {"AAA": 1},
            as_of="2025-03-03",
        )

        self.assertEqual(len(performance["history"]), len(index))
        self.assertGreater(performance["benchmark_correlation"], 0.99)


if __name__ == "__main__":
    unittest.main()
