# NOVA architecture

## Current shape

- `app.py` is the Streamlit entry point and owns page routing, presentation,
  and cached fetch helpers. `ui/theme.py` defines the shared CSS and Plotly
  template; `ui/components.py` provides reusable button-tile selection.
- `modules/storage.py` owns private local SQLite persistence for legacy
  opening holdings, settings, and backtest runs. `db/storage.py` persists
  Galaxy Radar items, portfolio transactions, and dividends in `data/nova.db`.
- `modules/market_engine.py` is the shared boundary for market downloads,
  company fundamentals, and symbol search.
- `data/news.py` aggregates and caches RSS headlines configured in
  `config/news_sources.py`.
- `data/weather.py` geocodes the selected city and caches a three-day
  Open-Meteo forecast; `modules/live_tasks.py` keeps provider requests off the
  Streamlit render path.
- `modules/market_schedule.py` computes an explicitly approximate weekday
  US-equity schedule and countdown.
- Command Center live panels use Streamlit fragments and an in-process bounded
  worker pool; quote and weather provenance is labeled as delayed or
  historical rather than real-time.
- `modules/backtesting.py` validates adjusted OHLC input, reports data-quality
  warnings, shifts close-based signals to the next session's open, and models
  cash, shares, per-order commission, and basis-point slippage.
- `modules/storage.py` persists backtest parameters, metric summaries, provider,
  dates, and engine version alongside other local app data.
- Other `modules/` files contain portfolio analytics, screening, strategy
  research, and voice command parsing.
- `tests/` uses `unittest`; run it with `python -m unittest discover -v`.

## Market data boundary

`MarketDataEngine` routes downloads to providers and retries provider errors
with bounded exponential backoff. Yahoo Finance (`yfinance`) is the primary
source. Stooq is a free fallback only for one-symbol, unadjusted daily history;
it is deliberately excluded from adjusted-price, intraday, index-symbol, and
multi-symbol requests. The fallback's limits avoid treating raw close as
dividend-adjusted performance or pretending end-of-day data is real time.

Successful downloads carry `source`, `fetched_at`, `data_as_of`, and `timing`
in Pandas `DataFrame.attrs`. Existing Streamlit `st.cache_data` decorators are
the current in-process TTL cache. Durable market-history caching, common
provider-status presentation, and refresh/error status remain future work.

Provider errors are retried and then raised as `MarketDataUnavailable` if no
eligible provider succeeds. A successful fallback records primary-provider
errors in metadata and the application logger.

## Backtest mechanics and caveats

- The lab contains long/cash SMA and EMA crossovers, not a full strategy
  plug-in catalog or no-code builder. Strategy Lab also routes SMA and RSI
  signals through the same accounting engine.
- The app requests Yahoo Finance `auto_adjust=True` OHLC data. A signal formed
  at a close is executed at the next session's open; close-only input is
  rejected. Historical sessions with gaps, extreme moves, stale prices, or
  unspecified adjustment metadata are surfaced as warnings.
- The account ledger tracks cash, whole or fractional shares, fixed commission
  per order, and adverse slippage in basis points. Equity is cash plus the
  marked value of shares. The buy-and-hold benchmark uses the same dates,
  adjusted prices, and cost assumptions.
- Warm-up signals are exported as `-1` (unavailable), `0` (cash), or `1`
  (long); financial result columns remain finite and fully populated.
- Sharpe and Sortino assume a zero risk-free/minimum acceptable return. Win rate
  and profit factor use completed round trips; open positions are excluded from
  those trade statistics. Undefined metrics are shown as unavailable.
- The engine assumes fully invested long/cash exposure. Shorting, multi-asset
  rebalancing, stops, take-profit rules, and point-in-time fundamentals are not
  implemented.
- Run records capture data dates, provider, parameters, metrics, and engine
  version; they do not archive a copy of every provider's source data.

## Financial-data caveats

- Free market feeds may be delayed, incomplete, rate-limited, or unavailable.
- Stooq fallback data is end-of-day and not dividend-adjusted.
- Yahoo Finance access is unofficial and may change or fail.
- Transaction-based portfolio analytics rebuild positions from dated lots,
  use provider-reported split actions, start TWR with legacy opening shares
  at the first dated transaction, and withhold XIRR when those positions lack
  acquisition dates. Missing or
  stale quotes are excluded from current totals. Free data may be incomplete
  and does not represent brokerage records.
- Free historical backtests are not point-in-time research and remain subject
  to provider errors and survivorship bias.
- NOVA does not connect to a brokerage or place orders.
- Historical results do not guarantee future performance.

## Design and operational constraints

- Python and Streamlit remain the application stack.
- New functionality should use free/open-source providers and dependencies.
- No paid provider, AI model, or hosted service should be added without
  discussing its cost and a free alternative first.
- API keys and passwords belong in environment variables or Streamlit secrets,
  never in source control.
- Preserve explicit unavailability and data provenance; do not invent missing
  values or relabel historical data as live.
- Shared styling and chart colors are centralized in `ui/theme.py`; use
  `ui/components.py` for button-tile selection and keep motion accessible.
