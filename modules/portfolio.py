from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
import math
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

from modules.market_engine import market_engine


@dataclass
class PortfolioAnalytics:
    holdings: pd.DataFrame
    total_value: float
    as_of: pd.Timestamp | None
    daily_change_amount: float | None
    daily_change_pct: float | None
    one_year_return_pct: float | None
    annualized_volatility_pct: float | None
    max_drawdown_pct: float | None
    correlation: pd.DataFrame
    excluded_tickers: list[str]
    source: str
    fetched_at: str | None
    timing: str


@dataclass
class PortfolioQuote:
    price: float
    previous_close: float | None
    as_of: pd.Timestamp
    source: str
    fetched_at: str | None
    timing: str


def reconcile_display_values(
    values: pd.Series,
    total: float,
) -> tuple[pd.Series, pd.Series]:
    displayed_total = round(float(total), 2)
    displayed_values = pd.to_numeric(values, errors="coerce").round(2)
    if not displayed_values.empty:
        cent_difference = round(
            (displayed_total - float(displayed_values.sum())) * 100
        )
        if cent_difference:
            largest = displayed_values.idxmax()
            displayed_values.loc[largest] += cent_difference / 100
    displayed_weights = pd.Series(np.nan, index=values.index, dtype=float)
    if displayed_total > 0 and not displayed_values.empty:
        displayed_weights = (
            displayed_values / displayed_total * 100
        ).round(2)
        weight_difference = round(100 - float(displayed_weights.sum()), 2)
        if weight_difference:
            largest = displayed_values.idxmax()
            displayed_weights.loc[largest] += weight_difference
    return displayed_values, displayed_weights


def _now_timestamp(value: datetime | pd.Timestamp | None) -> pd.Timestamp:
    if value is None:
        return pd.Timestamp.now(tz=timezone.utc)
    timestamp = pd.Timestamp(value)
    return (
        timestamp.tz_localize(timezone.utc)
        if timestamp.tzinfo is None else timestamp.tz_convert(timezone.utc)
    )


def _split_factor(
    history: pd.DataFrame,
    start: pd.Timestamp,
    end: pd.Timestamp,
) -> float:
    if "Stock Splits" not in history:
        return 1.0
    split_series = pd.to_numeric(history["Stock Splits"], errors="coerce")
    split_series = split_series.loc[
        (split_series.index.date > start.date())
        & (split_series.index.date <= end.date())
        & (split_series > 0)
        & (split_series != 1)
    ]
    return float(split_series.prod()) if not split_series.empty else 1.0


def calculate_portfolio_analytics(
    holdings: Mapping[str, float],
    price_history: Mapping[str, pd.DataFrame],
    intraday_history: Mapping[str, pd.DataFrame] | None = None,
    *,
    now: datetime | pd.Timestamp | None = None,
    stale_after_days: int = 7,
    intraday_max_age_minutes: int = 30,
) -> PortfolioAnalytics:
    current_time = _now_timestamp(now)
    valid_quotes: dict[str, PortfolioQuote] = {}
    rows: list[dict[str, Any]] = []
    excluded: list[str] = []
    usable_history: dict[str, pd.Series] = {}
    one_year_returns: dict[str, float] = {}
    one_year_start_values: dict[str, float] = {}
    one_year_end_values: dict[str, float] = {}
    sources: set[str] = set()
    fetched_at: list[str] = []
    timings: set[str] = set()

    for ticker, shares_value in holdings.items():
        shares = float(shares_value)
        history = price_history.get(ticker)
        reason = ""
        if history is None or "Close" not in history or history.empty:
            reason = "price unavailable"
        else:
            raw_daily = pd.to_numeric(history["Close"], errors="coerce")
            latest_raw = raw_daily.iloc[-1] if not raw_daily.empty else np.nan
            if (
                not np.isfinite(float(latest_raw))
                or float(latest_raw) <= 0
            ):
                reason = "latest daily price unavailable"
                daily = pd.Series(dtype=float)
            else:
                daily = raw_daily.dropna()
            daily = daily.loc[np.isfinite(daily) & (daily > 0)]
            if daily.empty:
                reason = "valid price unavailable"
            else:
                daily_timestamp = pd.Timestamp(daily.index[-1])
                daily_date = daily_timestamp.date()
                daily_age = (current_time.date() - daily_date).days
                intraday = (
                    intraday_history.get(ticker)
                    if intraday_history is not None else None
                )
                intraday_close = (
                    pd.to_numeric(intraday["Close"], errors="coerce").dropna()
                    if intraday is not None and "Close" in intraday else pd.Series(dtype=float)
                )
                intraday_close = intraday_close.loc[
                    np.isfinite(intraday_close) & (intraday_close > 0)
                ]
                quote: PortfolioQuote | None = None
                if not intraday_close.empty:
                    intraday_timestamp = pd.Timestamp(intraday_close.index[-1])
                    intraday_utc = _now_timestamp(intraday_timestamp)
                    intraday_age = (
                        current_time - intraday_utc
                    ).total_seconds() / 60
                    if (
                        intraday_timestamp.date() >= daily_date
                        and 0 <= intraday_age <= intraday_max_age_minutes
                    ):
                        earlier = daily.loc[
                            [pd.Timestamp(item).date() < intraday_timestamp.date()
                             for item in daily.index]
                        ]
                        if not earlier.empty:
                            previous_close = float(earlier.iloc[-1])
                            previous_date = pd.Timestamp(earlier.index[-1])
                            split_factor = _split_factor(
                                history, previous_date, intraday_timestamp
                            )
                            previous_close /= split_factor
                        else:
                            previous_close = None
                        quote = PortfolioQuote(
                            price=float(intraday_close.iloc[-1]),
                            previous_close=previous_close,
                            as_of=intraday_timestamp,
                            source=str(
                                intraday.attrs.get(
                                    "source",
                                    history.attrs.get("source", "Unknown provider"),
                                )
                            ),
                            fetched_at=intraday.attrs.get(
                                "fetched_at", history.attrs.get("fetched_at")
                            ),
                            timing=str(intraday.attrs.get("timing", "DELAYED")),
                        )
                if quote is None:
                    if daily_age < 0:
                        reason = "price date is in the future"
                    elif daily_age > stale_after_days:
                        reason = f"stale price ({daily_age} days old)"
                    else:
                        previous_close = (
                            float(daily.iloc[-2]) if len(daily) > 1 else None
                        )
                        if previous_close is not None:
                            split_factor = _split_factor(
                                history,
                                pd.Timestamp(daily.index[-2]),
                                daily_timestamp,
                            )
                            previous_close /= split_factor
                        quote = PortfolioQuote(
                            price=float(daily.iloc[-1]),
                            previous_close=previous_close,
                            as_of=daily_timestamp,
                            source=str(history.attrs.get("source", "Unknown provider")),
                            fetched_at=history.attrs.get("fetched_at"),
                            timing=str(history.attrs.get("timing", "HISTORICAL")),
                        )
                if quote is not None:
                    valid_quotes[ticker] = quote
                    sources.add(quote.source)
                    timings.add(quote.timing.upper())
                    if quote.fetched_at:
                        fetched_at.append(str(quote.fetched_at))
                    if "Adj Close" in history:
                        adjusted = pd.to_numeric(
                            history["Adj Close"], errors="coerce"
                        ).dropna()
                    elif history.attrs.get("price_adjustment"):
                        adjusted = daily
                    else:
                        adjusted = pd.Series(dtype=float)
                    if not adjusted.empty:
                        usable_history[ticker] = adjusted
                        history_end = pd.Timestamp(adjusted.index[-1])
                        cutoff = history_end - pd.DateOffset(years=1)
                        baseline = adjusted.loc[adjusted.index <= cutoff]
                        if (
                            not baseline.empty
                            and (cutoff - pd.Timestamp(baseline.index[-1])).days <= 7
                        ):
                            end_value = float(adjusted.iloc[-1])
                            one_year_returns[ticker] = (
                                end_value / float(baseline.iloc[-1]) - 1
                            )
                            one_year_start_values[ticker] = float(baseline.iloc[-1])
                            one_year_end_values[ticker] = end_value
                else:
                    reason = reason or "price unavailable"

        if reason:
            excluded.append(ticker)
            rows.append({
                "Ticker": ticker,
                "Shares": shares,
                "Quote Date": None,
                "Latest Price": None,
                "Day Change ($)": None,
                "Day Change (%)": None,
                "1Y Total Return (%)": None,
                "Market Value": None,
                "Weight (%)": None,
                "Source": None,
                "Fetched At": None,
                "Timing": None,
                "Status": f"unavailable: {reason}",
            })

    values = {
        ticker: holdings[ticker] * quote.price
        for ticker, quote in valid_quotes.items()
    }
    total_value = float(sum(values.values()))
    for ticker, quote in valid_quotes.items():
        shares = float(holdings[ticker])
        day_amount = (
            (quote.price - quote.previous_close) * shares
            if quote.previous_close is not None else None
        )
        day_pct = (
            (quote.price / quote.previous_close - 1) * 100
            if quote.previous_close is not None and quote.previous_close > 0
            else None
        )
        rows.append({
            "Ticker": ticker,
            "Shares": shares,
            "Quote Date": quote.as_of.strftime("%Y-%m-%d %H:%M %Z")
            if quote.as_of.tzinfo else quote.as_of.strftime("%Y-%m-%d"),
            "Latest Price": quote.price,
            "Day Change ($)": day_amount,
            "Day Change (%)": day_pct,
            "1Y Total Return (%)": (
                one_year_returns[ticker] * 100
                if ticker in one_year_returns else None
            ),
            "Market Value": values[ticker],
            "Weight (%)": values[ticker] / total_value * 100
            if total_value > 0 else None,
            "Source": quote.source,
            "Fetched At": quote.fetched_at,
            "Timing": quote.timing,
            "Status": "Available",
        })

    daily_amount: float | None = None
    daily_pct: float | None = None
    quote_dates = {quote.as_of.date() for quote in valid_quotes.values()}
    if valid_quotes and len(quote_dates) == 1 and all(
        quote.previous_close is not None for quote in valid_quotes.values()
    ):
        previous_value = sum(
            float(holdings[ticker]) * float(quote.previous_close)
            for ticker, quote in valid_quotes.items()
        )
        if previous_value > 0:
            daily_amount = sum(
                float(holdings[ticker])
                * (quote.price - float(quote.previous_close))
                for ticker, quote in valid_quotes.items()
            )
            daily_pct = daily_amount / previous_value * 100

    one_year_return = None
    annualized_volatility = None
    max_drawdown = None
    if one_year_returns and len(one_year_returns) == len(valid_quotes):
        one_year_value = sum(
            one_year_start_values[ticker] * float(holdings[ticker])
            for ticker in one_year_returns
        )
        latest_value = sum(
            one_year_end_values[ticker] * float(holdings[ticker])
            for ticker in one_year_returns
        )
        if one_year_value > 0:
            one_year_return = (latest_value / one_year_value - 1) * 100

    aligned_returns: pd.DataFrame | None = None
    if len(usable_history) > 1:
        adjusted_prices = pd.concat(usable_history, axis=1).sort_index()
        adjusted_prices = adjusted_prices.dropna(how="any")
        if len(adjusted_prices) > 1:
            aligned_returns = adjusted_prices.pct_change(fill_method=None).dropna()
            if len(aligned_returns) >= 20:
                returns = aligned_returns.mean(axis=1)
                annualized_volatility = float(
                    returns.std(ddof=1) * np.sqrt(252) * 100
                )
                equity = (1 + returns).cumprod()
                max_drawdown = float(
                    (equity / equity.cummax().clip(lower=1) - 1).min() * 100
                )
    correlation = (
        aligned_returns.corr().round(2)
        if aligned_returns is not None and len(aligned_returns) >= 20
        else pd.DataFrame()
    )
    return PortfolioAnalytics(
        holdings=pd.DataFrame(
            rows,
            columns=[
                "Ticker",
                "Shares",
                "Quote Date",
                "Latest Price",
                "Day Change ($)",
                "Day Change (%)",
                "1Y Total Return (%)",
                "Market Value",
                "Weight (%)",
                "Source",
                "Fetched At",
                "Timing",
                "Status",
            ],
        ),
        total_value=total_value,
        as_of=max(
            (quote.as_of for quote in valid_quotes.values()),
            default=None,
        ),
        daily_change_amount=daily_amount,
        daily_change_pct=daily_pct,
        one_year_return_pct=one_year_return,
        annualized_volatility_pct=annualized_volatility,
        max_drawdown_pct=max_drawdown,
        correlation=correlation,
        excluded_tickers=excluded,
        source=", ".join(sorted(sources)) or "Unknown provider",
        fetched_at=max(fetched_at) if fetched_at else None,
        timing=(
            "REAL-TIME" if timings == {"REAL-TIME"}
            else "HISTORICAL" if timings == {"HISTORICAL"}
            else "DELAYED"
        ),
    )


def calculate_transaction_ledger(
    transactions: Sequence[Mapping[str, Any]],
    cost_basis_method: str = "Average cost",
    *,
    split_events: Mapping[str, Sequence[Mapping[str, Any]]] | None = None,
    opening_positions: Mapping[str, Mapping[str, float | None]] | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    method = cost_basis_method.strip().lower()
    if method not in {"average cost", "fifo"}:
        raise ValueError("Cost basis method must be Average cost or FIFO.")
    split_events = split_events or {}
    opening_positions = opening_positions or {}
    by_ticker: dict[str, list[dict[str, Any]]] = {}
    transaction_rows = sorted(
        (dict(transaction) for transaction in transactions),
        key=lambda item: (str(item["date"]), int(item.get("id", 0))),
    )
    for ticker, opening in opening_positions.items():
        shares = float(opening["shares"])
        if shares <= 0:
            continue
        cost_per_share = opening.get("cost_basis")
        by_ticker.setdefault(ticker, []).append({
            "shares": shares,
            "basis": (
                shares * float(cost_per_share)
                if cost_per_share is not None else None
            ),
            "date": "0001-01-01",
            "legacy": True,
        })

    realized_rows: list[dict[str, Any]] = []
    split_maps = {
        ticker: sorted(
            (
                {
                    "date": str(event["date"]),
                    "ratio": float(event["ratio"]),
                }
                for event in events
                if math.isfinite(float(event["ratio"]))
                and float(event["ratio"]) > 0
                and float(event["ratio"]) != 1
            ),
            key=lambda event: event["date"],
        )
        for ticker, events in split_events.items()
    }
    processed_splits: dict[str, set[str]] = {}
    for transaction in transaction_rows:
        ticker = str(transaction["ticker"]).strip().upper()
        kind = str(transaction["type"]).upper()
        shares = float(transaction["shares"])
        price = float(transaction["price"])
        fees = float(transaction["fees"])
        event_date = str(transaction["date"])
        if kind not in {"BUY", "SELL"}:
            raise ValueError("Transaction type must be BUY or SELL.")
        if not all(math.isfinite(value) for value in (shares, price, fees)):
            raise ValueError("Transaction values must be finite.")
        if shares <= 0 or price <= 0 or fees < 0:
            raise ValueError("Shares and price must be positive; fees cannot be negative.")
        lots = by_ticker.setdefault(ticker, [])
        processed = processed_splits.setdefault(ticker, set())
        for split in split_maps.get(ticker, []):
            if split["date"] <= event_date and split["date"] not in processed:
                for lot in lots:
                    if not lot.get("legacy"):
                        lot["shares"] *= split["ratio"]
                processed.add(split["date"])

        current_shares = sum(lot["shares"] for lot in lots)
        if kind == "BUY":
            lots.append({
                "shares": shares,
                "basis": shares * price + fees,
                "date": event_date,
                "legacy": False,
            })
            realized_rows.append({
                **transaction,
                "Realized P/L": None,
                "Cost Basis Removed": 0.0,
            })
            continue

        tolerance = max(1e-8, current_shares * 1e-10)
        if shares - current_shares > tolerance:
            raise ValueError(
                f"Cannot sell {shares:g} {ticker} shares on {event_date}; "
                f"only {current_shares:g} are held."
            )
        remaining_to_sell = min(shares, current_shares)
        basis_removed: float | None = 0.0
        if method == "average cost":
            known_basis = all(lot["basis"] is not None for lot in lots)
            total_basis = sum(
                float(lot["basis"]) for lot in lots if lot["basis"] is not None
            )
            average = total_basis / current_shares if current_shares else 0.0
            basis_removed = average * remaining_to_sell if known_basis else None
            for lot in lots:
                reduction = remaining_to_sell * lot["shares"] / current_shares
                if lot["basis"] is not None:
                    lot["basis"] -= float(lot["basis"]) * reduction / lot["shares"]
                lot["shares"] -= reduction
        else:
            for lot in lots:
                if remaining_to_sell <= tolerance:
                    break
                consumed = min(lot["shares"], remaining_to_sell)
                if lot["basis"] is None:
                    basis_removed = None
                elif basis_removed is not None:
                    basis_removed += float(lot["basis"]) * consumed / lot["shares"]
                if lot["basis"] is not None:
                    lot["basis"] -= float(lot["basis"]) * consumed / lot["shares"]
                lot["shares"] -= consumed
                remaining_to_sell -= consumed
            if remaining_to_sell > tolerance:
                raise RuntimeError("FIFO lot accounting did not reconcile.")
        lots[:] = [lot for lot in lots if lot["shares"] > tolerance]
        proceeds = shares * price - fees
        realized = (
            proceeds - float(basis_removed)
            if basis_removed is not None else None
        )
        realized_rows.append({
            **transaction,
            "Realized P/L": realized,
            "Cost Basis Removed": basis_removed,
        })

    today = date.today().isoformat()
    for ticker, lots in by_ticker.items():
        processed = processed_splits.setdefault(ticker, set())
        for split in split_maps.get(ticker, []):
            if split["date"] <= today and split["date"] not in processed:
                for lot in lots:
                    if not lot.get("legacy"):
                        lot["shares"] *= split["ratio"]
                processed.add(split["date"])

    holdings_rows = []
    for ticker, lots in sorted(by_ticker.items()):
        shares = sum(lot["shares"] for lot in lots)
        basis_known = all(lot["basis"] is not None for lot in lots)
        basis = (
            sum(float(lot["basis"]) for lot in lots if lot["basis"] is not None)
            if basis_known else None
        )
        holdings_rows.append({
            "Ticker": ticker,
            "Shares": shares,
            "Cost Basis": basis,
            "Average Cost / Share": basis / shares
            if basis is not None and shares > 0 else None,
            "Realized P/L": sum(
                row["Realized P/L"] or 0
                for row in realized_rows
                if row["ticker"] == ticker
                and row["Realized P/L"] is not None
            ),
        })
    return pd.DataFrame(holdings_rows), pd.DataFrame(realized_rows)


def calculate_dividend_income(
    transactions: Sequence[Mapping[str, Any]],
    dividends: Sequence[Mapping[str, Any]],
    split_events: Mapping[str, Sequence[Mapping[str, Any]]] | None = None,
) -> float:
    split_events = split_events or {}
    events: list[tuple[str, int, str, Mapping[str, Any]]] = []
    for transaction in transactions:
        events.append((
            str(transaction["date"]),
            2,
            str(transaction["ticker"]).upper(),
            transaction,
        ))
    for dividend in dividends:
        events.append((
            str(dividend["date"]),
            1,
            str(dividend["ticker"]).upper(),
            dividend,
        ))
    for ticker, splits in split_events.items():
        for split in splits:
            events.append((
                str(split["date"]),
                0,
                ticker.upper(),
                split,
            ))
    shares_by_ticker: dict[str, float] = {}
    total = 0.0
    for event in sorted(events, key=lambda item: item[:3]):
        _, event_type, ticker, payload = event
        if event_type == 0:
            shares_by_ticker[ticker] = (
                shares_by_ticker.get(ticker, 0.0) * float(payload["ratio"])
            )
        elif event_type == 1:
            total += max(0.0, shares_by_ticker.get(ticker, 0.0)) * float(
                payload["amount_per_share"]
            )
        else:
            quantity = float(payload["shares"])
            shares_by_ticker[ticker] = shares_by_ticker.get(ticker, 0.0) + (
                quantity if str(payload["type"]).upper() == "BUY" else -quantity
            )
    return total


def calculate_xirr(cash_flows: Sequence[tuple[date | str, float]]) -> float | None:
    normalized = [
        (pd.Timestamp(day).date(), float(amount))
        for day, amount in cash_flows
    ]
    normalized = [(day, amount) for day, amount in normalized if amount != 0]
    if not normalized or not any(amount < 0 for _, amount in normalized) or not any(
        amount > 0 for _, amount in normalized
    ):
        return None
    origin = min(day for day, _ in normalized)
    years = [
        ((day - origin).days / 365.0, amount)
        for day, amount in normalized
    ]

    def npv(rate: float) -> float:
        return sum(amount / (1 + rate) ** elapsed for elapsed, amount in years)

    low, high = -0.9999, 10.0
    low_value, high_value = npv(low), npv(high)
    while low_value * high_value > 0 and high < 1_000_000:
        high *= 2
        high_value = npv(high)
    if low_value * high_value > 0:
        return None
    for _ in range(200):
        middle = (low + high) / 2
        middle_value = npv(middle)
        if abs(middle_value) < 1e-9:
            return middle
        if low_value * middle_value <= 0:
            high, high_value = middle, middle_value
        else:
            low, low_value = middle, middle_value
    return (low + high) / 2


def build_portfolio_performance(
    transactions: Sequence[Mapping[str, Any]],
    price_history: Mapping[str, pd.DataFrame],
    current_positions: Mapping[str, float],
    dividends: Sequence[Mapping[str, Any]] = (),
    split_events: Mapping[str, Sequence[Mapping[str, Any]]] | None = None,
    *,
    as_of: date | str | None = None,
    opening_positions: Mapping[str, Mapping[str, float | None]] | None = None,
) -> dict[str, Any]:
    split_events = split_events or {}
    opening_positions = opening_positions or {}
    end_date = pd.Timestamp(as_of or date.today()).date()
    relevant = sorted(
        (
            transaction for transaction in transactions
            if pd.Timestamp(transaction["date"]).date() <= end_date
        ),
        key=lambda transaction: (str(transaction["date"]), int(transaction["id"])),
    )
    if not relevant:
        return {
            "history": pd.DataFrame(),
            "daily_returns": pd.Series(dtype=float),
            "time_weighted_return_pct": None,
            "time_weighted_return_without_dividends_pct": None,
            "money_weighted_return_pct": None,
            "benchmark_return_pct": None,
            "benchmark_correlation": None,
            "volatility_pct": None,
            "max_drawdown_pct": None,
            "dividend_income": 0.0,
            "ending_cash": 0.0,
            "warnings": [
                "No transaction history is available for performance.",
                *(
                    ["Legacy opening positions have no transaction dates and are not included in transaction-based performance."]
                    if any(float(opening.get("shares", 0)) > 0 for opening in opening_positions.values())
                    else []
                ),
            ],
        }

    split_map = {
        ticker: sorted(events, key=lambda event: str(event["date"]))
        for ticker, events in split_events.items()
    }
    ledger: dict[str, list[dict[str, float]]] = {
        str(ticker).upper(): [
            {"shares": float(opening["shares"]), "legacy": True}
        ]
        for ticker, opening in opening_positions.items()
        if float(opening.get("shares", 0)) > 0
    }
    events_by_date: dict[str, list[Mapping[str, Any]]] = {}
    for transaction in relevant:
        events_by_date.setdefault(str(transaction["date"]), []).append(transaction)
    start = pd.Timestamp(relevant[0]["date"])
    all_dates = set()
    relevant_tickers = {
        str(transaction["ticker"]).upper() for transaction in relevant
    }
    for ticker in relevant_tickers:
        history = price_history.get(ticker)
        if history is None:
            continue
        if "Close" not in history:
            continue
        all_dates.update(
            timestamp.date()
            for timestamp in history.index
            if start.date() <= timestamp.date() <= end_date
        )
    timeline = sorted(all_dates)
    timeline = sorted(set(timeline) | {
        pd.Timestamp(transaction["date"]).date() for transaction in relevant
    } | {
        pd.Timestamp(dividend["date"]).date()
        for dividend in dividends
        if str(dividend["date"]) <= end_date.isoformat()
    })
    rows = []
    previous_value: float | None = None
    previous_market_value: float | None = None
    cash_balance = 0.0
    cash_balance_without_dividends = 0.0
    accumulated_dividends = 0.0
    xirr_flows: list[tuple[date, float]] = []

    dividends_by_date: dict[str, list[Mapping[str, Any]]] = {}
    for dividend in dividends:
        if str(dividend["date"]) <= end_date.isoformat():
            dividends_by_date.setdefault(str(dividend["date"]), []).append(dividend)
    seen_splits: dict[str, set[str]] = {}
    for session in timeline:
        session_text = session.isoformat()
        session_transactions = events_by_date.get(session_text, [])
        external_flow = 0.0
        external_flow_without_dividends = 0.0
        for ticker, events in split_map.items():
            seen = seen_splits.setdefault(ticker, set())
            for split in events:
                split_date = str(split["date"])
                if split_date <= session_text and split_date not in seen:
                    for lot in ledger.get(ticker, []):
                        if not lot.get("legacy"):
                            lot["shares"] *= float(split["ratio"])
                    seen.add(split_date)
        held_before_transactions = {
            ticker: sum(lot["shares"] for lot in lots)
            for ticker, lots in ledger.items()
        }
        for dividend in dividends_by_date.get(session_text, []):
            ticker = str(dividend["ticker"]).upper()
            amount = held_before_transactions.get(ticker, 0.0) * float(
                dividend["amount_per_share"]
            )
            accumulated_dividends += amount
            cash_balance += amount
        for transaction in session_transactions:
            ticker = str(transaction["ticker"]).upper()
            lots = ledger.setdefault(ticker, [])
            shares = float(transaction["shares"])
            if transaction["type"].upper() == "BUY":
                purchase_cost = (
                    shares * float(transaction["price"])
                    + float(transaction["fees"])
                )
                contribution = max(0.0, purchase_cost - cash_balance)
                contribution_without_dividends = max(
                    0.0,
                    purchase_cost - cash_balance_without_dividends,
                )
                if contribution:
                    external_flow += contribution
                    xirr_flows.append((
                        session,
                        -contribution,
                    ))
                external_flow_without_dividends += (
                    contribution_without_dividends
                )
                cash_balance = max(0.0, cash_balance - purchase_cost)
                cash_balance_without_dividends = max(
                    0.0,
                    cash_balance_without_dividends - purchase_cost,
                )
                lots.append({"shares": shares})
            else:
                remaining = shares
                for lot in lots:
                    taken = min(lot["shares"], remaining)
                    lot["shares"] -= taken
                    remaining -= taken
                    if remaining <= 1e-9:
                        break
                sale_proceeds = (
                    shares * float(transaction["price"])
                    - float(transaction["fees"])
                )
                cash_balance += sale_proceeds
                cash_balance_without_dividends += sale_proceeds
        held_by_ticker = {
            ticker: sum(lot["shares"] for lot in lots)
            for ticker, lots in ledger.items()
        }
        market_value = 0.0
        for ticker, shares in held_by_ticker.items():
            history = price_history.get(ticker)
            if history is None or "Close" not in history:
                continue
            closes = pd.to_numeric(history["Close"], errors="coerce").dropna()
            dates = [timestamp.date() for timestamp in closes.index]
            eligible = closes.loc[[value <= session for value in dates]]
            if not eligible.empty:
                market_value += shares * float(eligible.iloc[-1])
        total_value = market_value + cash_balance
        total_value_without_dividends = (
            market_value + cash_balance_without_dividends
        )
        daily_return = None
        if previous_value is not None and previous_value > 0:
            daily_return = (total_value - external_flow) / previous_value - 1
        daily_return_without_dividends = None
        if previous_market_value is not None and previous_market_value > 0:
            daily_return_without_dividends = (
                (
                    total_value_without_dividends
                    - external_flow_without_dividends
                )
                / previous_market_value
                - 1
            )
        rows.append({
            "Date": session,
            "Market Value": market_value,
            "Dividends": accumulated_dividends,
            "Portfolio Value": total_value,
            "Portfolio Value Without Dividends": total_value_without_dividends,
            "External Flow": external_flow,
            "Daily Return": daily_return,
            "Daily Return Without Dividends": daily_return_without_dividends,
        })
        if total_value > 0:
            previous_value = total_value
        if total_value_without_dividends > 0:
            previous_market_value = total_value_without_dividends

    history_frame = pd.DataFrame(rows).set_index("Date") if rows else pd.DataFrame()
    daily_returns = (
        history_frame["Daily Return"].dropna()
        if not history_frame.empty else pd.Series(dtype=float)
    )
    daily_returns_without_dividends = (
        history_frame["Daily Return Without Dividends"].dropna()
        if not history_frame.empty else pd.Series(dtype=float)
    )
    twr = (
        float(((1 + daily_returns).prod() - 1) * 100)
        if not daily_returns.empty else None
    )
    twr_without_dividends = (
        float(((1 + daily_returns_without_dividends).prod() - 1) * 100)
        if not daily_returns_without_dividends.empty else None
    )
    ending_value = 0.0
    for ticker, shares in current_positions.items():
        history = price_history.get(ticker)
        if history is None or "Close" not in history:
            continue
        close = pd.to_numeric(history["Close"], errors="coerce").dropna()
        close = close.loc[[timestamp.date() <= end_date for timestamp in close.index]]
        if not close.empty:
            ending_value += float(shares) * float(close.iloc[-1])
    ending_value += cash_balance
    if current_positions or cash_balance > 0:
        xirr_flows.append((end_date, ending_value))
    has_undated_opening_positions = any(
        float(opening.get("shares", 0)) > 0
        for opening in opening_positions.values()
    )
    money_weighted = (
        None
        if has_undated_opening_positions
        else calculate_xirr(xirr_flows)
    )
    volatility = (
        float(daily_returns.std(ddof=1) * np.sqrt(252) * 100)
        if len(daily_returns) >= 20 else None
    )
    if history_frame.empty:
        drawdown = None
    else:
        equity = history_frame["Portfolio Value"]
        drawdown = float(
            (equity / equity.cummax().clip(lower=equity.iloc[0]) - 1).min() * 100
        )

    benchmark_return = None
    benchmark_correlation = None
    benchmark = price_history.get("SPY")
    if benchmark is not None and "Adj Close" in benchmark and not benchmark.empty:
        adjusted = pd.to_numeric(benchmark["Adj Close"], errors="coerce").dropna()
        adjusted = adjusted.loc[
            [timestamp.date() >= start.date() and timestamp.date() <= end_date
             for timestamp in adjusted.index]
        ]
        if len(adjusted) >= 2:
            benchmark_return = float((adjusted.iloc[-1] / adjusted.iloc[0] - 1) * 100)
            benchmark_returns = adjusted.pct_change(fill_method=None).dropna()
            benchmark_returns.index = pd.Index(
                [pd.Timestamp(timestamp).date() for timestamp in benchmark_returns.index]
            )
            aligned = pd.concat(
                [daily_returns.rename("Portfolio"), benchmark_returns.rename("SPY")],
                axis=1,
                join="inner",
            ).dropna()
            if len(aligned) >= 20:
                benchmark_correlation = float(
                    aligned["Portfolio"].corr(aligned["SPY"])
                )

    warnings = []
    if any(float(opening.get("shares", 0)) > 0 for opening in opening_positions.values()):
        warnings.append(
            "Legacy opening positions have no transaction dates and are not "
            "included in XIRR. TWR begins at the first dated transaction, with "
            "opening shares treated as present at that period's start."
        )
    if any(
        "Adj Close" not in history
        and not history.attrs.get("price_adjustment")
        for ticker, history in price_history.items()
        if ticker != "SPY" and any(
            str(transaction["ticker"]).upper() == ticker for transaction in relevant
        )
    ):
        warnings.append(
            "Adjusted history is unavailable for one or more transaction assets."
        )
    if len(daily_returns) < 20:
        warnings.append(
            "Fewer than 20 aligned daily returns; volatility is unavailable."
        )
    return {
        "history": history_frame,
        "daily_returns": daily_returns,
        "time_weighted_return_pct": twr,
        "time_weighted_return_without_dividends_pct": twr_without_dividends,
        "money_weighted_return_pct": money_weighted,
        "benchmark_return_pct": benchmark_return,
        "benchmark_correlation": benchmark_correlation,
        "volatility_pct": volatility,
        "max_drawdown_pct": drawdown,
        "dividend_income": accumulated_dividends,
        "ending_cash": cash_balance,
        "warnings": warnings,
    }


class VeyroPortfolio:
    def __init__(self, holdings):
        self.holdings = holdings
        self.prices = {}

    def retrieve_prices(self):
        for ticker in self.holdings:
            try:
                history = market_engine.download(
                    ticker,
                    period="5d",
                    interval="1d",
                    auto_adjust=True,
                    progress=False,
                )
                if history.empty or "Close" not in history:
                    continue
                self.prices[ticker] = float(
                    history["Close"].dropna().iloc[-1]
                )
            except Exception:
                continue
        return self.prices

    def portfolio_report(self):
        rows = []
        for ticker, holding in self.holdings.items():
            if ticker not in self.prices:
                continue
            shares = holding["shares"]
            price = self.prices[ticker]
            rows.append({
                "Ticker": ticker,
                "Shares": shares,
                "Market Price": round(price, 2),
                "Market Value": round(shares * price, 2),
            })
        report = pd.DataFrame(rows)
        if report.empty:
            return None
        total_value = report["Market Value"].sum()
        report["Portfolio Weight (%)"] = (
            report["Market Value"] / total_value * 100
        ).round(2)
        return report
