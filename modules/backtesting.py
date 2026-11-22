from __future__ import annotations

from datetime import date, datetime, timezone
import math
from typing import Any

import numpy as np
import pandas as pd


BACKTEST_ENGINE_VERSION = "3"


class VeyroBacktester:
    def __init__(
        self,
        initial_capital: float = 10_000.0,
        commission_per_trade: float = 1.0,
        slippage_bps: float = 5.0,
        fractional_shares: bool = True,
        stale_after_days: int = 7,
    ) -> None:
        values = (initial_capital, commission_per_trade, slippage_bps)
        if not all(math.isfinite(value) for value in values):
            raise ValueError("Backtest capital and costs must be finite.")
        if initial_capital <= 0:
            raise ValueError("Initial capital must be greater than zero.")
        if commission_per_trade < 0:
            raise ValueError("Commission per trade cannot be negative.")
        if not 0 <= slippage_bps < 10_000:
            raise ValueError("Slippage must be between 0 and 10,000 basis points.")
        if stale_after_days < 0:
            raise ValueError("The stale-data threshold cannot be negative.")
        self.initial_capital = float(initial_capital)
        self.commission_per_trade = float(commission_per_trade)
        self.slippage_bps = float(slippage_bps)
        self.fractional_shares = bool(fractional_shares)
        self.stale_after_days = stale_after_days

    def _validate_data(self, data: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
        if not isinstance(data, pd.DataFrame) or data.empty:
            raise ValueError("Historical OHLC data is empty.")
        if not isinstance(data.index, pd.DatetimeIndex):
            raise ValueError("Historical data must use a DatetimeIndex.")
        if data.index.has_duplicates:
            raise ValueError("Historical data contains duplicate session dates.")
        if not data.index.is_monotonic_increasing:
            raise ValueError("Historical data must be ordered by session date.")
        if not {"Open", "Close"}.issubset(data.columns):
            raise ValueError(
                "Historical data must include Open and Close prices; "
                "close-only data cannot model next-session-open execution."
            )

        frame = data.copy()
        for field in ("Open", "Close"):
            frame[field] = pd.to_numeric(frame[field], errors="coerce")
            values = frame[field].to_numpy(dtype=float)
            if not np.isfinite(values).all():
                raise ValueError(f"{field} prices must be present and finite.")
            if (values <= 0).any():
                raise ValueError(
                    f"{field} prices must be greater than zero."
                )

        warnings: list[str] = []
        if "price_adjustment" not in data.attrs:
            warnings.append(
                "Price adjustment is unspecified; verify that input OHLC prices "
                "are split- and dividend-adjusted."
            )

        missing_sessions: list[str] = []
        dates = frame.index.normalize()
        observed = set(dates)
        for previous, current in zip(dates[:-1], dates[1:]):
            expected = pd.bdate_range(
                previous + pd.Timedelta(days=1),
                current - pd.Timedelta(days=1),
            )
            missing_sessions.extend(
                session.strftime("%Y-%m-%d")
                for session in expected
                if session not in observed
            )
        if missing_sessions:
            examples = ", ".join(missing_sessions[:3])
            warnings.append(
                f"Potential missing weekday sessions: {examples}. "
                "Exchange holidays may account for some gaps."
            )

        close_returns = frame["Close"].pct_change().dropna()
        extreme = close_returns[close_returns.abs() >= 0.20]
        if not extreme.empty:
            examples = ", ".join(
                f"{pd.Timestamp(index).date()} ({value:+.1%})"
                for index, value in extreme.iloc[:3].items()
            )
            warnings.append(
                f"Extreme adjusted-price moves need review: {examples}."
            )

        as_of_value = data.attrs.get("data_as_of") or frame.index[-1]
        try:
            as_of = pd.Timestamp(as_of_value)
            if as_of.tzinfo is not None:
                as_of = as_of.tz_convert(timezone.utc).tz_localize(None)
            now_utc = pd.Timestamp.now(tz=timezone.utc).tz_localize(None)
            age_days = (now_utc.normalize() - as_of.normalize()).days
        except (TypeError, ValueError):
            age_days = self.stale_after_days + 1
        if age_days > self.stale_after_days:
            warnings.append(
                f"Latest price data is stale by {age_days} calendar days."
            )
        return frame, warnings

    @staticmethod
    def _select_period(
        frame: pd.DataFrame,
        start_date: date | datetime | str | None,
        end_date: date | datetime | str | None,
    ) -> pd.DataFrame:
        selected = frame
        if start_date is not None:
            start = pd.Timestamp(start_date)
            selected = selected.loc[selected.index.date >= start.date()]
        if end_date is not None:
            end = pd.Timestamp(end_date)
            selected = selected.loc[selected.index.date <= end.date()]
        if selected.empty:
            raise ValueError("No price data falls within the selected test period.")
        return selected

    def moving_average_strategy(
        self,
        data: pd.DataFrame,
        fast: int = 20,
        slow: int = 50,
        method: str = "SMA",
        start_date: date | datetime | str | None = None,
        end_date: date | datetime | str | None = None,
    ) -> pd.DataFrame:
        if fast < 1 or slow <= fast:
            raise ValueError(
                "Moving-average windows must satisfy 1 <= fast < slow."
            )
        method = method.upper()
        if method not in {"SMA", "EMA"}:
            raise ValueError("Moving-average method must be SMA or EMA.")

        frame, warnings = self._validate_data(data)
        if method == "EMA":
            frame["Fast_MA"] = frame["Close"].ewm(
                span=fast, adjust=False, min_periods=fast
            ).mean()
            frame["Slow_MA"] = frame["Close"].ewm(
                span=slow, adjust=False, min_periods=slow
            ).mean()
        else:
            frame["Fast_MA"] = frame["Close"].rolling(
                fast, min_periods=fast
            ).mean()
            frame["Slow_MA"] = frame["Close"].rolling(
                slow, min_periods=slow
            ).mean()

        valid = frame["Fast_MA"].notna() & frame["Slow_MA"].notna()
        signals = pd.Series(-1, index=frame.index, dtype="int8")
        signals.loc[valid] = (
            frame.loc[valid, "Fast_MA"] > frame.loc[valid, "Slow_MA"]
        ).astype("int8")
        return self.run_signals(
            frame,
            signals,
            start_date=start_date,
            end_date=end_date,
            quality_warnings=warnings,
        )

    def run_signals(
        self,
        data: pd.DataFrame,
        signals: pd.Series,
        *,
        start_date: date | datetime | str | None = None,
        end_date: date | datetime | str | None = None,
        quality_warnings: list[str] | None = None,
    ) -> pd.DataFrame:
        frame, warnings = self._validate_data(data)
        if not signals.index.equals(frame.index):
            signals = signals.reindex(frame.index)
        numeric_signals = pd.to_numeric(signals, errors="coerce")
        invalid = numeric_signals.dropna().isin([-1, 0, 1]).all()
        if not invalid:
            raise ValueError("Strategy signals must be -1, 0, 1, or unavailable.")
        numeric_signals = numeric_signals.fillna(-1).astype("int8")
        frame["Signal"] = numeric_signals
        target = (
            numeric_signals.shift(1)
            .fillna(-1)
            .replace(-1, 0)
            .astype("int8")
        )
        frame["Target_Position"] = target
        selected = self._select_period(frame, start_date, end_date).copy()
        selected_target = target.reindex(selected.index)
        selected = selected.loc[:, ["Open", "Close"]].copy()

        cash = self.initial_capital
        shares = 0.0
        active_trade: dict[str, Any] | None = None
        trade_log: list[dict[str, Any]] = []
        cash_values: list[float] = []
        shares_values: list[float] = []
        equity_values: list[float] = []
        position_values: list[int] = []
        turnover_values: list[int] = []
        shares_traded_values: list[float] = []
        side_values: list[str] = []
        execution_values: list[float | str] = []
        commission_values: list[float] = []
        slippage_values: list[float] = []
        realized_values: list[float] = []
        closed_values: list[bool] = []
        slippage_rate = self.slippage_bps / 10_000

        for timestamp, row in selected.iterrows():
            target_position = int(selected_target.loc[timestamp])
            open_price = float(row["Open"])
            close_price = float(row["Close"])
            turnover = 0
            shares_traded = 0.0
            side = ""
            execution_price: float | None = None
            commission = 0.0
            slippage_cost = 0.0
            realized_pnl = 0.0
            trade_closed = False

            if target_position and shares == 0:
                execution_price = open_price * (1 + slippage_rate)
                available_cash = cash - self.commission_per_trade
                quantity = (
                    max(0.0, available_cash / execution_price)
                    if self.fractional_shares
                    else max(0.0, math.floor(available_cash / execution_price))
                )
                if quantity > 0:
                    side = "BUY"
                    turnover = 1
                    shares_traded = quantity
                    commission = self.commission_per_trade
                    slippage_cost = quantity * (execution_price - open_price)
                    cash -= quantity * execution_price + commission
                    shares += quantity
                    active_trade = {
                        "entry_date": timestamp,
                        "shares": quantity,
                        "entry_price": execution_price,
                        "entry_open": open_price,
                        "entry_commission": commission,
                    }
                    trade_log.append({
                        "Date": timestamp.isoformat(),
                        "Side": side,
                        "Shares": quantity,
                        "Open": open_price,
                        "Execution Price": execution_price,
                        "Commission": commission,
                        "Slippage Cost": slippage_cost,
                        "Realized P/L": 0.0,
                    })
            elif not target_position and shares > 0:
                execution_price = open_price * (1 - slippage_rate)
                quantity = shares
                side = "SELL"
                turnover = 1
                shares_traded = quantity
                commission = self.commission_per_trade
                slippage_cost = quantity * (open_price - execution_price)
                cash += quantity * execution_price - commission
                shares = 0.0
                if active_trade is None:
                    raise RuntimeError("Open position has no matching entry trade.")
                realized_pnl = (
                    quantity * (execution_price - active_trade["entry_price"])
                    - active_trade["entry_commission"]
                    - commission
                )
                trade_closed = True
                trade_log.append({
                    "Date": timestamp.isoformat(),
                    "Side": side,
                    "Shares": quantity,
                    "Open": open_price,
                    "Execution Price": execution_price,
                    "Commission": commission,
                    "Slippage Cost": slippage_cost,
                    "Realized P/L": realized_pnl,
                })
                active_trade = None

            market_value = shares * close_price
            equity = cash + market_value
            if not math.isfinite(equity) or equity < 0:
                raise ValueError("Backtest produced invalid account equity.")
            cash_values.append(cash)
            shares_values.append(shares)
            equity_values.append(equity)
            position_values.append(int(shares > 0))
            turnover_values.append(turnover)
            shares_traded_values.append(shares_traded)
            side_values.append(side)
            execution_values.append(
                execution_price if execution_price is not None else ""
            )
            commission_values.append(commission)
            slippage_values.append(slippage_cost)
            realized_values.append(realized_pnl)
            closed_values.append(trade_closed)

        selected["Signal"] = numeric_signals.reindex(selected.index)
        selected["Target_Position"] = selected_target.astype("int8")
        selected["Cash"] = cash_values
        selected["Shares"] = shares_values
        selected["Market_Value"] = (
            selected["Shares"] * selected["Close"]
        )
        selected["Strategy_Equity"] = equity_values
        selected["Position"] = position_values
        selected["Turnover"] = turnover_values
        selected["Shares_Traded"] = shares_traded_values
        selected["Order_Side"] = side_values
        selected["Execution_Price"] = execution_values
        selected["Commission"] = commission_values
        selected["Slippage_Cost"] = slippage_values
        selected["Realized_PnL"] = realized_values
        selected["Trade_Closed"] = closed_values
        selected["Strategy_Return"] = (
            selected["Strategy_Equity"].pct_change().fillna(0.0)
        )
        selected.iloc[
            0, selected.columns.get_loc("Strategy_Return")
        ] = selected["Strategy_Equity"].iloc[0] / self.initial_capital - 1
        selected["Benchmark_Equity"] = self._buy_and_hold_equity(selected)
        selected["Market_Return"] = (
            selected["Benchmark_Equity"].pct_change().fillna(0.0)
        )
        selected.iloc[
            0, selected.columns.get_loc("Market_Return")
        ] = selected["Benchmark_Equity"].iloc[0] / self.initial_capital - 1

        if quality_warnings is not None:
            warnings = list(dict.fromkeys([*quality_warnings, *warnings]))
        selected.attrs.update(data.attrs)
        selected.attrs["quality_warnings"] = warnings
        selected.attrs["price_adjustment"] = data.attrs.get(
            "price_adjustment", "Unspecified input adjustment"
        )
        selected.attrs["trade_log"] = trade_log
        selected.attrs["test_period"] = (
            selected.index[0].date().isoformat(),
            selected.index[-1].date().isoformat(),
        )
        selected.attrs["commission_per_trade"] = self.commission_per_trade
        selected.attrs["slippage_bps"] = self.slippage_bps
        selected.attrs["fractional_shares"] = self.fractional_shares
        return selected

    def _buy_and_hold_equity(self, frame: pd.DataFrame) -> pd.Series:
        cash = self.initial_capital
        shares = 0.0
        entry_open = float(frame["Open"].iloc[0])
        execution_price = entry_open * (
            1 + self.slippage_bps / 10_000
        )
        available_cash = cash - self.commission_per_trade
        quantity = (
            max(0.0, available_cash / execution_price)
            if self.fractional_shares
            else max(0.0, math.floor(available_cash / execution_price))
        )
        if quantity > 0:
            shares = quantity
            cash -= quantity * execution_price + self.commission_per_trade
        return pd.Series(
            cash + shares * frame["Close"].to_numpy(dtype=float),
            index=frame.index,
            dtype=float,
        )

    def calculate_metrics(self, results: pd.DataFrame) -> dict[str, Any]:
        required = {
            "Strategy_Return",
            "Strategy_Equity",
            "Benchmark_Equity",
            "Position",
            "Turnover",
            "Trade_Closed",
            "Realized_PnL",
        }
        if results.empty or not required.issubset(results.columns):
            raise ValueError("Backtest results are empty or incomplete.")

        equity = results["Strategy_Equity"].astype(float)
        benchmark_equity = results["Benchmark_Equity"].astype(float)
        returns = results["Strategy_Return"].astype(float)
        if (
            not np.isfinite(equity.to_numpy()).all()
            or not np.isfinite(benchmark_equity.to_numpy()).all()
            or not np.isfinite(returns.to_numpy()).all()
        ):
            raise ValueError("Backtest returns and equity must be finite.")

        ending_equity = float(equity.iloc[-1])
        total_return = (ending_equity / self.initial_capital - 1) * 100
        if len(results) > 1:
            elapsed_days = (
                results.index[-1] - results.index[0]
            ).total_seconds() / 86_400
            years = max(elapsed_days / 365.25, 1 / 252)
        else:
            years = 0.0
        cagr = (
            ((ending_equity / self.initial_capital) ** (1 / years) - 1) * 100
            if years > 0 and ending_equity > 0 else None
        )

        sample_std = float(returns.std(ddof=1)) if len(returns) > 1 else 0.0
        volatility = sample_std * math.sqrt(252) * 100
        sharpe = (
            float(returns.mean()) / sample_std * math.sqrt(252)
            if sample_std > 0 else None
        )
        downside = np.minimum(returns.to_numpy(dtype=float), 0.0)
        downside_deviation = float(np.sqrt(np.mean(np.square(downside))))
        sortino = (
            float(returns.mean()) / downside_deviation * math.sqrt(252)
            if downside_deviation > 0 else None
        )
        drawdown = (
            equity / equity.cummax().clip(lower=self.initial_capital) - 1
        )
        max_drawdown = float(drawdown.min()) * 100
        duration = 0
        longest_duration = 0
        for below_peak in drawdown < 0:
            duration = duration + 1 if below_peak else 0
            longest_duration = max(longest_duration, duration)

        closed = results.loc[results["Trade_Closed"], "Realized_PnL"]
        trade_count = int(len(closed))
        win_rate = (
            float((closed > 0).sum() / trade_count * 100)
            if trade_count else None
        )
        gross_wins = float(closed[closed > 0].sum())
        gross_losses = float(-closed[closed < 0].sum())
        profit_factor = (
            gross_wins / gross_losses if gross_losses > 0 else None
        )
        benchmark_return = (
            float(benchmark_equity.iloc[-1]) / self.initial_capital - 1
        ) * 100
        benchmark_returns = results["Market_Return"].astype(float)
        variance = float(benchmark_returns.var(ddof=1)) if len(results) > 1 else 0.0
        beta = (
            float(returns.cov(benchmark_returns) / variance)
            if variance > 0 else None
        )
        alpha = (
            float((returns.mean() - beta * benchmark_returns.mean()) * 252 * 100)
            if beta is not None else None
        )
        calmar = (
            cagr / abs(max_drawdown)
            if cagr is not None and max_drawdown < 0 else None
        )
        metrics: dict[str, Any] = {
            "Total Return (%)": total_return,
            "CAGR (%)": cagr,
            "Annualized Return (%)": cagr,
            "Benchmark Return (%)": benchmark_return,
            "Sharpe Ratio": sharpe,
            "Sortino Ratio": sortino,
            "Calmar Ratio": calmar,
            "Annualized Volatility (%)": volatility,
            "Maximum Drawdown (%)": max_drawdown,
            "Maximum Drawdown Duration (sessions)": longest_duration,
            "Win Rate (%)": win_rate,
            "Profit Factor": profit_factor,
            "Exposure (%)": float(results["Position"].mean() * 100),
            "Number of Trades": trade_count,
            "Position Changes": int(results["Turnover"].sum()),
            "Alpha (%)": alpha,
            "Beta": beta,
            "Ending Capital ($)": ending_equity,
        }
        for key, value in metrics.items():
            if value is not None and not math.isfinite(float(value)):
                raise ValueError(f"Backtest metric {key} is not finite.")
        return metrics


backtester = VeyroBacktester()
