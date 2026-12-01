import sqlite3
from contextlib import contextmanager
from datetime import date, datetime
import math
from pathlib import Path
from typing import Any, Generator, Iterable

from modules.storage import normalize_ticker


def _database_path() -> Path:
    return Path(__file__).resolve().parents[1] / "data" / "nova.db"


@contextmanager
def _database() -> Generator[sqlite3.Connection, None, None]:
    path = _database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialize_radar_storage(legacy_tickers: Iterable[str] = ()) -> None:
    with _database() as connection:
        connection.execute(
            """CREATE TABLE IF NOT EXISTS radar_items (
                ticker TEXT PRIMARY KEY,
                added_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                notes TEXT NOT NULL DEFAULT ''
            )"""
        )
        connection.execute(
            """CREATE TABLE IF NOT EXISTS radar_migrations (
                migration TEXT PRIMARY KEY
            )"""
        )
        connection.execute(
            """CREATE TABLE IF NOT EXISTS transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ticker TEXT NOT NULL,
                type TEXT NOT NULL CHECK (type IN ('BUY', 'SELL')),
                shares REAL NOT NULL CHECK (shares > 0),
                price REAL NOT NULL CHECK (price > 0),
                fees REAL NOT NULL DEFAULT 0 CHECK (fees >= 0),
                date TEXT NOT NULL
            )"""
        )
        connection.execute(
            """CREATE TABLE IF NOT EXISTS dividends (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ticker TEXT NOT NULL,
                amount_per_share REAL NOT NULL CHECK (amount_per_share > 0),
                date TEXT NOT NULL
            )"""
        )
        migrated = connection.execute(
            "SELECT 1 FROM radar_migrations WHERE migration = ?",
            ("legacy_watchlist_v1",),
        ).fetchone()
        if migrated is None:
            connection.executemany(
                "INSERT OR IGNORE INTO radar_items (ticker) VALUES (?)",
                ((normalize_ticker(ticker),) for ticker in legacy_tickers),
            )
            connection.execute(
                "INSERT INTO radar_migrations (migration) VALUES (?)",
                ("legacy_watchlist_v1",),
            )


def get_radar_items() -> list[dict[str, str]]:
    with _database() as connection:
        rows = connection.execute(
            "SELECT ticker, added_at, notes FROM radar_items "
            "ORDER BY added_at, ticker"
        ).fetchall()
    return [
        {
            "ticker": row["ticker"],
            "added_at": row["added_at"],
            "notes": row["notes"],
        }
        for row in rows
    ]


def get_radar_tickers() -> list[str]:
    return [item["ticker"] for item in get_radar_items()]


def add_radar_item(ticker: str, notes: str = "") -> None:
    symbol = normalize_ticker(ticker)
    with _database() as connection:
        connection.execute(
            "INSERT OR IGNORE INTO radar_items (ticker, notes) VALUES (?, ?)",
            (symbol, str(notes)),
        )


def remove_radar_item(ticker: str) -> None:
    with _database() as connection:
        connection.execute(
            "DELETE FROM radar_items WHERE ticker = ?",
            (normalize_ticker(ticker),),
        )


def clear_radar_items() -> None:
    with _database() as connection:
        connection.execute("DELETE FROM radar_items")


def _validate_transaction(
    ticker: str,
    transaction_type: str,
    shares: float,
    price: float,
    fees: float,
    transaction_date: date | str,
) -> tuple[str, str, float, float, float, str]:
    symbol = normalize_ticker(ticker)
    kind = str(transaction_type).strip().upper()
    if kind not in {"BUY", "SELL"}:
        raise ValueError("Transaction type must be BUY or SELL.")
    quantity = float(shares)
    unit_price = float(price)
    transaction_fees = float(fees)
    if not all(
        math.isfinite(value)
        for value in (quantity, unit_price, transaction_fees)
    ):
        raise ValueError("Shares, price, and fees must be finite numbers.")
    if quantity <= 0:
        raise ValueError("Shares must be greater than zero.")
    if unit_price <= 0:
        raise ValueError("Price must be greater than zero.")
    if transaction_fees < 0:
        raise ValueError("Fees cannot be negative.")
    try:
        parsed_date = (
            transaction_date.date()
            if isinstance(transaction_date, datetime)
            else transaction_date
            if isinstance(transaction_date, date)
            else date.fromisoformat(str(transaction_date))
        )
    except ValueError as error:
        raise ValueError("Enter a valid transaction date.") from error
    if parsed_date > datetime.now().date():
        raise ValueError("Transaction date cannot be in the future.")
    return (
        symbol,
        kind,
        quantity,
        unit_price,
        transaction_fees,
        parsed_date.isoformat(),
    )


def add_transaction(
    ticker: str,
    transaction_type: str,
    shares: float,
    price: float,
    fees: float,
    transaction_date: date | str,
) -> int:
    transaction = _validate_transaction(
        ticker,
        transaction_type,
        shares,
        price,
        fees,
        transaction_date,
    )
    symbol, kind, quantity, unit_price, transaction_fees, date_text = transaction
    with _database() as connection:
        cursor = connection.execute(
            """INSERT INTO transactions (ticker, type, shares, price, fees, date)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (symbol, kind, quantity, unit_price, transaction_fees, date_text),
        )
        return int(cursor.lastrowid)


def get_transactions() -> list[dict[str, Any]]:
    with _database() as connection:
        rows = connection.execute(
            """SELECT id, ticker, type, shares, price, fees, date
               FROM transactions ORDER BY date, id"""
        ).fetchall()
    return [
        {
            "id": int(row["id"]),
            "ticker": str(row["ticker"]),
            "type": str(row["type"]),
            "shares": float(row["shares"]),
            "price": float(row["price"]),
            "fees": float(row["fees"]),
            "date": str(row["date"]),
        }
        for row in rows
    ]


def add_dividend(
    ticker: str,
    amount_per_share: float,
    payment_date: date | str,
) -> int:
    symbol = normalize_ticker(ticker)
    amount = float(amount_per_share)
    if not math.isfinite(amount) or amount <= 0:
        raise ValueError("Dividend per share must be finite and greater than zero.")
    try:
        parsed_date = (
            payment_date.date()
            if isinstance(payment_date, datetime)
            else payment_date
            if isinstance(payment_date, date)
            else date.fromisoformat(str(payment_date))
        )
    except ValueError as error:
        raise ValueError("Enter a valid dividend date.") from error
    if parsed_date > datetime.now().date():
        raise ValueError("Dividend date cannot be in the future.")
    with _database() as connection:
        cursor = connection.execute(
            """INSERT INTO dividends (ticker, amount_per_share, date)
               VALUES (?, ?, ?)""",
            (symbol, amount, parsed_date.isoformat()),
        )
        return int(cursor.lastrowid)


def get_dividends() -> list[dict[str, Any]]:
    with _database() as connection:
        rows = connection.execute(
            """SELECT id, ticker, amount_per_share, date
               FROM dividends ORDER BY date, id"""
        ).fetchall()
    return [
        {
            "id": int(row["id"]),
            "ticker": str(row["ticker"]),
            "amount_per_share": float(row["amount_per_share"]),
            "date": str(row["date"]),
        }
        for row in rows
    ]
