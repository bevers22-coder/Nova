from typing import Any

import numpy as np
import pandas as pd

from modules.backtesting import VeyroBacktester


class VeyroStrategyLab:
    def __init__(
        self,
        initial_capital: float = 10_000.0,
        commission_per_trade: float = 1.0,
        slippage_bps: float = 5.0,
        fractional_shares: bool = True,
    ) -> None:
        self.backtester = VeyroBacktester(
            initial_capital=initial_capital,
            commission_per_trade=commission_per_trade,
            slippage_bps=slippage_bps,
            fractional_shares=fractional_shares,
        )
        self.results: dict[str, pd.DataFrame] = {}

    @staticmethod
    def calculate_rsi(prices: pd.Series, period: int = 14) -> pd.Series:
        if period < 1:
            raise ValueError("RSI period must be greater than zero.")
        delta = prices.diff()
        gains = delta.clip(lower=0)
        losses = -delta.clip(upper=0)
        average_gain = gains.ewm(
            alpha=1 / period,
            min_periods=period,
            adjust=False,
        ).mean()
        average_loss = losses.ewm(
            alpha=1 / period,
            min_periods=period,
            adjust=False,
        ).mean()
        relative_strength = average_gain / average_loss.replace(0, np.nan)
        rsi = 100 - 100 / (1 + relative_strength)
        rsi = rsi.mask((average_loss == 0) & (average_gain > 0), 100)
        return rsi.mask((average_loss == 0) & (average_gain == 0), 50)

    def run_strategy(
        self,
        prices: pd.DataFrame,
        strategy: str,
    ) -> pd.DataFrame:
        if not isinstance(prices, pd.DataFrame):
            raise ValueError(
                "Strategy Lab requires adjusted Open and Close prices for "
                "next-session-open execution."
            )
        if not {"Open", "Close"}.issubset(prices.columns):
            raise ValueError(
                "Strategy Lab requires adjusted Open and Close prices for "
                "next-session-open execution."
            )
        close = pd.to_numeric(prices["Close"], errors="coerce")
        signals = pd.Series(-1, index=prices.index, dtype="int8")

        if strategy in {"SMA 20/50", "SMA 50/200"}:
            fast, slow = (
                (20, 50) if strategy == "SMA 20/50" else (50, 200)
            )
            fast_average = close.rolling(fast, min_periods=fast).mean()
            slow_average = close.rolling(slow, min_periods=slow).mean()
            valid = fast_average.notna() & slow_average.notna()
            signals.loc[valid] = (
                fast_average.loc[valid] > slow_average.loc[valid]
            ).astype("int8")
        elif strategy == "RSI 14":
            rsi = self.calculate_rsi(close, 14)
            position = 0
            for timestamp, value in rsi.items():
                if pd.isna(value):
                    continue
                if value < 30:
                    position = 1
                elif value > 70:
                    position = 0
                signals.loc[timestamp] = position
        else:
            raise ValueError("Unknown strategy")

        result = self.backtester.run_signals(prices, signals)
        self.results[strategy] = result
        return result

    def calculate_metrics(self, df: pd.DataFrame) -> dict[str, Any]:
        return self.backtester.calculate_metrics(df)

    def research_stock(
        self,
        ticker: str,
        prices: pd.DataFrame,
    ) -> list[dict[str, Any]]:
        strategies = ["SMA 20/50", "SMA 50/200", "RSI 14"]
        rows = []
        for strategy in strategies:
            result = self.run_strategy(prices, strategy)
            rows.append({
                "Ticker": ticker,
                "Strategy": strategy,
                **self.calculate_metrics(result),
            })

        baseline = self.run_strategy(prices, "SMA 20/50")
        benchmark = baseline["Benchmark_Equity"]
        benchmark_returns = benchmark.pct_change().fillna(0.0)
        years = (
            (prices.index[-1] - prices.index[0]).total_seconds()
            / (365.25 * 86_400)
            if len(prices) > 1 else 0
        )
        ending_value = float(benchmark.iloc[-1])
        total_return = (
            ending_value / self.backtester.initial_capital - 1
        ) * 100
        cagr = (
            ((ending_value / self.backtester.initial_capital) ** (1 / years) - 1)
            * 100
            if years > 0 else None
        )
        volatility = (
            float(benchmark_returns.std(ddof=1) * np.sqrt(252) * 100)
            if len(benchmark_returns) > 1 else 0.0
        )
        drawdown = (
            benchmark
            / benchmark.cummax().clip(lower=self.backtester.initial_capital)
            - 1
        )
        rows.append({
            "Ticker": ticker,
            "Strategy": "Buy & Hold",
            "Total Return (%)": total_return,
            "CAGR (%)": cagr,
            "Annualized Return (%)": cagr,
            "Benchmark Return (%)": total_return,
            "Sharpe Ratio": None,
            "Sortino Ratio": None,
            "Calmar Ratio": None,
            "Annualized Volatility (%)": volatility,
            "Maximum Drawdown (%)": float(drawdown.min() * 100),
            "Maximum Drawdown Duration (sessions)": None,
            "Win Rate (%)": None,
            "Profit Factor": None,
            "Exposure (%)": 100.0,
            "Number of Trades": 0,
            "Position Changes": 1,
            "Alpha (%)": None,
            "Beta": None,
            "Ending Capital ($)": ending_value,
        })
        return rows


strategy_lab = VeyroStrategyLab()
