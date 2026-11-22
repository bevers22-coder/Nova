import math
import unittest

import numpy as np
import pandas as pd

from modules.backtesting import VeyroBacktester


def market_data(open_prices, close_prices, index=None):
    if index is None:
        index = pd.date_range("2025-01-06", periods=len(open_prices), freq="B")
    frame = pd.DataFrame(
        {"Open": open_prices, "Close": close_prices},
        index=index,
    )
    frame.attrs["price_adjustment"] = "test split/dividend adjusted OHLC"
    frame.attrs["data_as_of"] = index[-1].isoformat()
    return frame


class VeyroBacktesterTests(unittest.TestCase):
    def test_ten_session_orders_and_final_equity_match_hand_calculation(self):
        data = market_data(
            [10, 10, 11, 12, 10, 9, 10, 11, 12, 11],
            [10, 11, 12, 11, 9, 10, 11, 12, 11, 10],
        )
        signals = pd.Series(
            [1, 1, 0, 0, 1, 1, 0, 0, 0, 0],
            index=data.index,
            dtype="int8",
        )
        engine = VeyroBacktester(
            initial_capital=1_000,
            commission_per_trade=1,
            slippage_bps=0,
            fractional_shares=False,
        )

        results = engine.run_signals(data, signals)
        orders = results.loc[results["Turnover"] > 0]
        trade_log = results.attrs["trade_log"]

        self.assertEqual(
            list(orders["Order_Side"]),
            ["BUY", "SELL", "BUY", "SELL"],
        )
        self.assertEqual(
            [row["Date"] for row in trade_log],
            [
                data.index[1].isoformat(),
                data.index[3].isoformat(),
                data.index[5].isoformat(),
                data.index[7].isoformat(),
            ],
        )
        self.assertEqual(list(orders["Shares_Traded"]), [99, 99, 132, 132])
        self.assertAlmostEqual(results.loc[data.index[1], "Cash"], 9)
        self.assertAlmostEqual(results.loc[data.index[3], "Cash"], 1_196)
        self.assertAlmostEqual(results.loc[data.index[5], "Cash"], 7)
        self.assertAlmostEqual(results.loc[data.index[7], "Cash"], 1_458)
        self.assertAlmostEqual(trade_log[1]["Realized P/L"], 196)
        self.assertAlmostEqual(trade_log[3]["Realized P/L"], 262)
        self.assertAlmostEqual(results["Strategy_Equity"].iloc[-1], 1_458)

    def test_future_price_changes_cannot_change_earlier_signals_or_trades(self):
        closes = [10, 11, 12, 11, 9, 10, 11, 12, 11, 10, 9, 8, 11, 12]
        opens = [value * 0.99 for value in closes]
        original = market_data(opens, closes)
        changed = original.copy()
        changed.loc[changed.index[9]:, "Open"] *= 3
        changed.loc[changed.index[9]:, "Close"] *= 3
        cut = original.index[8]
        engine = VeyroBacktester(
            initial_capital=1_000,
            commission_per_trade=1,
            slippage_bps=5,
        )

        before = engine.moving_average_strategy(original, fast=2, slow=3)
        after = engine.moving_average_strategy(changed, fast=2, slow=3)

        pd.testing.assert_series_equal(
            before.loc[:cut, "Signal"],
            after.loc[:cut, "Signal"],
        )
        pd.testing.assert_series_equal(
            before.loc[:cut, "Order_Side"],
            after.loc[:cut, "Order_Side"],
        )
        pd.testing.assert_series_equal(
            before.loc[:cut, "Strategy_Equity"],
            after.loc[:cut, "Strategy_Equity"],
        )

    def test_commission_and_slippage_change_results_by_trade_costs(self):
        data = market_data([10, 10, 10, 12, 12], [10, 10, 10, 12, 12])
        signals = pd.Series([1, 1, 0, 0, 0], index=data.index, dtype="int8")
        free = VeyroBacktester(
            initial_capital=1_000,
            commission_per_trade=0,
            slippage_bps=0,
            fractional_shares=False,
        ).run_signals(data, signals)
        charged = VeyroBacktester(
            initial_capital=1_000,
            commission_per_trade=1,
            slippage_bps=100,
            fractional_shares=False,
        ).run_signals(data, signals)

        self.assertAlmostEqual(free["Strategy_Equity"].iloc[-1], 1_200)
        self.assertAlmostEqual(charged["Strategy_Equity"].iloc[-1], 1_172.44)
        self.assertAlmostEqual(
            free["Strategy_Equity"].iloc[-1]
            - charged["Strategy_Equity"].iloc[-1],
            27.56,
        )

    def test_vectorized_sma_trades_match_independent_slow_account_loop(self):
        closes = [10, 10, 10, 12, 14, 13, 11, 9, 10, 12, 14, 16, 15, 12]
        opens = [value + (0.5 if i % 2 else -0.25) for i, value in enumerate(closes)]
        data = market_data(opens, closes)
        fast, slow = 2, 3
        initial_capital = 1_000
        commission = 1
        engine = VeyroBacktester(
            initial_capital=initial_capital,
            commission_per_trade=commission,
            slippage_bps=0,
            fractional_shares=False,
        )

        actual = engine.moving_average_strategy(data, fast=fast, slow=slow)

        signals = []
        prior_signal = 0
        for end in range(len(data)):
            history = closes[: end + 1]
            if len(history) < slow:
                signals.append(None)
            else:
                fast_average = sum(history[-fast:]) / fast
                slow_average = sum(history[-slow:]) / slow
                prior_signal = int(fast_average > slow_average)
                signals.append(prior_signal)

        cash = initial_capital
        shares = 0
        expected_orders = []
        expected_equity = []
        held = 0
        for day in range(len(data)):
            target = 0 if day == 0 or signals[day - 1] is None else signals[day - 1]
            side = ""
            if target == 1 and held == 0:
                quantity = math.floor((cash - commission) / opens[day])
                cash -= quantity * opens[day] + commission
                shares = quantity
                held = 1
                side = "BUY"
            elif target == 0 and held:
                cash += shares * opens[day] - commission
                shares = 0
                held = 0
                side = "SELL"
            if side:
                expected_orders.append((data.index[day], side))
            expected_equity.append(cash + shares * closes[day])

        actual_orders = [
            (timestamp, row["Order_Side"])
            for timestamp, row in actual.iterrows()
            if row["Turnover"] > 0
        ]
        self.assertEqual(actual_orders, expected_orders)
        np.testing.assert_allclose(actual["Strategy_Equity"], expected_equity)

    def test_buy_and_hold_uses_same_adjusted_period_and_cost_model(self):
        data = market_data([10, 11, 12], [10, 11, 12])
        signals = pd.Series([0, 0, 0], index=data.index, dtype="int8")
        engine = VeyroBacktester(
            initial_capital=1_000,
            commission_per_trade=1,
            slippage_bps=100,
            fractional_shares=True,
        )

        results = engine.run_signals(data, signals)

        shares = (1_000 - 1) / (10 * 1.01)
        expected_ending = shares * 12
        self.assertAlmostEqual(results["Benchmark_Equity"].iloc[-1], expected_ending)
        self.assertAlmostEqual(
            engine.calculate_metrics(results)["Benchmark Return (%)"],
            (expected_ending / 1_000 - 1) * 100,
            places=5,
        )

    def test_cash_plus_market_value_reconciles_every_session(self):
        data = market_data(
            [10, 11, 12, 10, 9, 10, 11],
            [10, 12, 13, 9, 10, 11, 12],
        )
        signals = pd.Series(
            [1, 1, 1, 0, 1, 1, 0],
            index=data.index,
            dtype="int8",
        )
        results = VeyroBacktester(
            initial_capital=1_000,
            commission_per_trade=0.75,
            slippage_bps=12,
            fractional_shares=True,
        ).run_signals(data, signals)

        np.testing.assert_allclose(
            results["Cash"] + results["Market_Value"],
            results["Strategy_Equity"],
            rtol=0,
            atol=1e-10,
        )
        for column in (
            "Cash",
            "Shares",
            "Market_Value",
            "Strategy_Equity",
            "Strategy_Return",
            "Benchmark_Equity",
        ):
            self.assertTrue(np.isfinite(results[column]).all(), column)
        self.assertFalse(results.isna().any().any())
        metrics = VeyroBacktester(
            initial_capital=1_000,
            commission_per_trade=0.75,
            slippage_bps=12,
            fractional_shares=True,
        ).calculate_metrics(results)
        self.assertTrue(all(
            value is None or math.isfinite(float(value))
            for value in metrics.values()
        ))

    def test_drawdown_includes_loss_from_initial_capital_on_first_test_session(self):
        data = market_data([10, 10, 10], [10, 8, 8])
        signals = pd.Series([1, 1, 1], index=data.index, dtype="Int8")
        engine = VeyroBacktester(
            initial_capital=1_000,
            commission_per_trade=0,
            slippage_bps=0,
        )

        results = engine.run_signals(
            data,
            signals,
            start_date=data.index[1],
        )

        self.assertAlmostEqual(
            engine.calculate_metrics(results)["Maximum Drawdown (%)"],
            -20.0,
            places=5,
        )
        self.assertAlmostEqual(results["Strategy_Return"].iloc[0], -0.2)

    def test_quality_checks_warn_on_gaps_extreme_moves_and_stale_prices(self):
        index = pd.to_datetime(["2025-01-06", "2025-01-08", "2025-01-09"])
        data = market_data(
            [10, 12, 12],
            [10, 12, 12],
            index=index,
        )
        data.loc[index[1], "Close"] = 15
        data.attrs["data_as_of"] = "2025-01-09"
        results = VeyroBacktester().moving_average_strategy(
            data,
            fast=1,
            slow=2,
        )

        warnings = " ".join(results.attrs["quality_warnings"])
        self.assertIn("missing weekday sessions", warnings.lower())
        self.assertIn("Extreme adjusted-price moves", warnings)
        self.assertIn("stale", warnings.lower())

    def test_rejects_bad_prices_duplicate_dates_and_close_only_data(self):
        engine = VeyroBacktester()
        duplicate = market_data(
            [10, 11],
            [10, 11],
            index=pd.to_datetime(["2025-01-06", "2025-01-06"]),
        )
        with self.assertRaisesRegex(ValueError, "duplicate"):
            engine.moving_average_strategy(duplicate, fast=1, slow=2)
        with self.assertRaisesRegex(ValueError, "greater than zero"):
            engine.moving_average_strategy(
                market_data([10, 0], [10, 11]),
                fast=1,
                slow=2,
            )
        with self.assertRaisesRegex(ValueError, "present and finite"):
            engine.moving_average_strategy(
                market_data([10, None], [10, 11]),
                fast=1,
                slow=2,
            )
        with self.assertRaisesRegex(ValueError, "Open and Close"):
            engine.moving_average_strategy(
                pd.DataFrame(
                    {"Close": [10, 11]},
                    index=pd.date_range("2025-01-06", periods=2, freq="B"),
                ),
                fast=1,
                slow=2,
            )

    def test_warmup_has_no_signal_until_slow_average_exists(self):
        data = market_data(
            [10, 11, 12, 13, 14],
            [10, 11, 12, 13, 14],
        )
        results = VeyroBacktester().moving_average_strategy(
            data,
            fast=1,
            slow=3,
        )

        self.assertTrue((results["Signal"].iloc[:2] == -1).all())
        self.assertEqual(results["Target_Position"].iloc[1], 0)
        self.assertEqual(results["Position"].iloc[:3].tolist(), [0, 0, 0])


if __name__ == "__main__":
    unittest.main()
