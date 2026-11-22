import unittest

import pandas as pd

from modules.strategy_lab import VeyroStrategyLab


class StrategyLabTests(unittest.TestCase):
    def test_sma_signals_execute_at_the_following_open(self):
        index = pd.date_range("2025-01-06", periods=60, freq="B")
        close = pd.Series(range(100, 160), index=index, dtype=float)
        prices = pd.DataFrame(
            {"Open": close - 0.5, "Close": close},
            index=index,
        )
        prices.attrs["price_adjustment"] = "adjusted test prices"
        lab = VeyroStrategyLab(
            commission_per_trade=0,
            slippage_bps=0,
        )

        results = lab.run_strategy(prices, "SMA 20/50")
        first_signal_date = results.index[results["Signal"] >= 0][0]

        self.assertEqual(first_signal_date, index[49])
        self.assertEqual(results.loc[index[49], "Position"], 0)
        self.assertEqual(results.loc[index[50], "Order_Side"], "BUY")
        self.assertEqual(
            lab.calculate_metrics(results)["Number of Trades"],
            0,
        )

    def test_close_only_series_is_rejected_for_open_execution(self):
        prices = pd.Series(
            [10, 11, 12],
            index=pd.date_range("2025-01-06", periods=3, freq="B"),
        )
        with self.assertRaisesRegex(ValueError, "adjusted Open and Close"):
            VeyroStrategyLab().run_strategy(prices, "SMA 20/50")


if __name__ == "__main__":
    unittest.main()
