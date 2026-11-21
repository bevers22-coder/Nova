import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Generator, Iterable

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
