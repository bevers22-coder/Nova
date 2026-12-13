# Nova

Nova is a Streamlit market-research dashboard with an animated sci-fi HUD.

The command center includes Naperville, Illinois weather and categorized
Markets, Stocks, Economy, Crypto, Tech, and Sports headlines. Weather,
headlines, index snapshots, and watchlist quotes refresh in Streamlit fragments; external requests run in a
bounded background pool and retain source, timestamp, and timing labels. The
weather city can be changed in System Settings and is saved locally. Open-Meteo's
free API is limited to non-commercial use under its CC BY 4.0 terms; weather
values are delayed model data, not real-time observations. The market screener
combines price history and Yahoo Finance company-profile fundamentals (including
market cap, valuation, growth, dividends, margins, leverage, and returns on
equity/assets) with technical filters. Screening configurations persist in the
private local database. Provider fields may be missing or delayed; active filters
exclude rows whose required values are unavailable.

The backtesting lab simulates long/cash moving-average rules on split- and
dividend-adjusted OHLC history. Close-of-day signals execute at the next
session's open with configurable per-order commission, slippage, and share
precision. Cash and position value are accounted for separately; the page shows
the benchmark period, data-quality warnings, formulas, and research caveats.
It does not place trades.

Market downloads go through one shared provider engine: Yahoo Finance is the
primary provider, with Stooq as a limited free fallback for single-symbol,
unadjusted daily history. The fallback is intentionally not used for
dividend-adjusted returns, intraday quotes, index symbols, or multi-symbol
requests. Provider timing varies; prices and analysis are historical unless a
panel explicitly reports otherwise. Failed provider requests are retried and
shown as unavailable when no supported source can provide the requested data.

The portfolio starts empty. No personal holdings, purchase prices, or cost basis
are preloaded. To seed a new empty database, optionally set the `NOVA_SEED_HOLDINGS`
Streamlit secret to a JSON object mapping ticker symbols to share quantities.
Holdings, saved screener configurations, and settings
persist in the private local SQLite database. Portfolio BUY/SELL transactions and dividends
persist in `data/nova.db`; average-cost or FIFO lots, partial sells, and
provider-reported splits are reflected in the ledger. Legacy opening positions
without dates remain visible; TWR starts with them at the first dated
transaction, while XIRR is withheld rather than assigning invented purchase
dates. Missing or stale quotes are excluded from totals and shown as unavailable. Galaxy Radar items persist
separately in `data/nova.db` until explicitly removed. Without `NOVA_ACCESS_PASSWORD`,
the app runs in public mode and prominently warns that anyone who can reach it
may view this data. Configure a password to restrict access before deploying
privately. System Settings can download or restore a ZIP backup containing both
SQLite databases. Today's P&L uses the latest
available intraday quote when available and shows both dollar and percentage
changes; provider quotes may be delayed. Transaction-based historical
performance reconstructs dated positions and dividends. Free data may be
delayed or incomplete, and results are estimates rather than brokerage records.

Market and news data require an internet connection. The dashboard is for
research only and does not execute trades.

The navy, blue, violet, and cyan interface and chart template use local CSS.
Inter, IBM Plex Mono, and Rajdhani are bundled locally under their OFL licenses;
no Google Fonts request or external background image is required.

## Run locally

```bash
pip install -r requirements.txt
streamlit run app.py
```

Run the automated tests with:

```bash
python -m unittest discover -v
```

See [docs/STATUS.md](docs/STATUS.md) for verified project status,
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for provider and data limitations,
and [docs/ASSIGNMENTS.md](docs/ASSIGNMENTS.md) for implementation acceptance
criteria.

For a password-protected deployment, set `NOVA_ACCESS_PASSWORD` in the server
environment (or Streamlit secrets). Without it, Nova opens in public mode.

## Deploy with Streamlit Community Cloud

Connect this GitHub repository in Streamlit Community Cloud and set the
deployment entry point to `app.py`. Add `NOVA_ACCESS_PASSWORD` under **App
settings → Secrets** to require a password; otherwise, the app is publicly
accessible and displays a prominent data-visibility warning. Optionally add
`NOVA_SEED_HOLDINGS` as a JSON ticker-to-shares object to seed an empty
portfolio. Use **System Settings → Database Backup** to preserve the app's
local state across restarts. Streamlit installs the packages listed in
`requirements.txt` during deployment.