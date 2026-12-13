import os
import stat
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from db.storage import (
    add_dividend,
    add_radar_item,
    add_transaction,
    get_dividends,
    get_radar_tickers,
    get_transactions,
    initialize_radar_storage,
)
from modules.database_backup import (
    create_database_backup,
    restore_database_backup,
)
from modules.storage import (
    add_to_watchlist,
    get_holdings,
    get_backtest_runs,
    get_watchlist,
    initialize_storage,
    remove_from_watchlist,
    remove_holding,
    save_backtest_run,
    save_holding,
)


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.path = Path(self.temp_dir.name) / "nova.sqlite3"
        self.environment = patch.dict(os.environ, {"NOVA_DATA_PATH": str(self.path)})
        self.environment.start()
        self.radar_database = Path(self.temp_dir.name) / "radar.sqlite3"
        self.radar_environment = patch(
            "db.storage._database_path",
            return_value=self.radar_database,
        )
        self.radar_environment.start()
        initialize_storage()
        initialize_radar_storage()

    def tearDown(self):
        self.environment.stop()
        self.radar_environment.stop()
        self.temp_dir.cleanup()

    def test_new_storage_starts_with_an_empty_portfolio(self):
        holdings = get_holdings()
        self.assertEqual(holdings, {})
        initialize_storage()
        self.assertEqual(get_holdings(), holdings)

    def test_optional_seed_only_populates_an_empty_database_once(self):
        initialize_storage({"AAPL": 2})
        self.assertEqual(get_holdings(), {"AAPL": {"shares": 2.0, "cost_basis": None}})

        save_holding("AAPL", 3)
        initialize_storage({"AAPL": 2, "MSFT": 1})
        self.assertEqual(get_holdings(), {"AAPL": {"shares": 3.0, "cost_basis": None}})

    def test_holdings_can_be_added_updated_and_removed(self):
        save_holding("aapl", 2, 175.5)
        self.assertEqual(get_holdings()["AAPL"], {"shares": 2.0, "cost_basis": 175.5})
        save_holding("AAPL", 3)
        self.assertEqual(get_holdings()["AAPL"], {"shares": 3.0, "cost_basis": None})
        remove_holding("AAPL")
        self.assertNotIn("AAPL", get_holdings())
        with self.assertRaises(ValueError):
            save_holding("AAPL", 0)

    def test_watchlist_survives_storage_reopen(self):
        add_to_watchlist("msft")
        add_to_watchlist("MSFT")
        remove_from_watchlist("MSFT")
        add_to_watchlist("NVDA")
        self.assertEqual(get_watchlist(), ["NVDA"])

    def test_transactions_and_dividends_persist(self):
        transaction_id = add_transaction(
            "msft", "buy", 2, 300, 1, "2025-01-02"
        )
        dividend_id = add_dividend("MSFT", 0.75, "2025-03-15")

        self.assertGreater(transaction_id, 0)
        self.assertGreater(dividend_id, 0)
        self.assertEqual(
            get_transactions()[0],
            {
                "id": transaction_id,
                "ticker": "MSFT",
                "type": "BUY",
                "shares": 2.0,
                "price": 300.0,
                "fees": 1.0,
                "date": "2025-01-02",
            },
        )
        self.assertEqual(get_dividends()[0]["amount_per_share"], 0.75)
        initialize_radar_storage()
        self.assertEqual(len(get_transactions()), 1)
        self.assertEqual(len(get_dividends()), 1)

    def test_datetime_transaction_input_is_normalized_to_a_date(self):
        transaction_id = add_transaction(
            "MSFT",
            "BUY",
            1,
            300,
            0,
            datetime(2025, 1, 2, 15, 30, tzinfo=timezone.utc),
        )

        self.assertGreater(transaction_id, 0)
        self.assertEqual(get_transactions()[0]["date"], "2025-01-02")

    def test_transaction_input_rejects_bad_values_and_future_dates(self):
        for values in (
            ("MSFT", "HOLD", 1, 10, 0, "2025-01-02"),
            ("MSFT", "BUY", 0, 10, 0, "2025-01-02"),
            ("MSFT", "BUY", 1, 0, 0, "2025-01-02"),
            ("MSFT", "BUY", 1, 10, -1, "2025-01-02"),
            ("MSFT", "BUY", 1, 10, 0, "2999-01-01"),
        ):
            with self.subTest(values=values), self.assertRaises(ValueError):
                add_transaction(*values)

    def test_existing_parent_permissions_are_not_changed(self):
        shared_directory = Path(self.temp_dir.name) / "shared"
        shared_directory.mkdir()
        shared_directory.chmod(0o755)
        configured_path = shared_directory / "nova.sqlite3"
        with patch.dict(os.environ, {"NOVA_DATA_PATH": str(configured_path)}):
            initialize_storage()
        self.assertEqual(
            stat.S_IMODE(shared_directory.stat().st_mode),
            0o755,
        )
        self.assertEqual(stat.S_IMODE(configured_path.stat().st_mode), 0o600)

    def test_backtest_runs_persist_source_parameters_and_metrics(self):
        run_id = save_backtest_run(
            "aapl",
            "Yahoo Finance",
            "2025-01-01",
            "2025-12-31",
            {"strategy": "SMA", "commission_bps": 5},
            {"return_pct": 12.5, "profit_factor": float("nan")},
            "2",
        )

        saved = get_backtest_runs(limit=1)[0]

        self.assertEqual(saved["id"], run_id)
        self.assertEqual(saved["ticker"], "AAPL")
        self.assertEqual(saved["provider"], "Yahoo Finance")
        self.assertEqual(saved["parameters"]["strategy"], "SMA")
        self.assertEqual(saved["metrics"]["return_pct"], 12.5)
        self.assertIsNone(saved["metrics"]["profit_factor"])
        self.assertEqual(saved["engine_version"], "2")
        with self.assertRaises(ValueError):
            get_backtest_runs(limit=0)

    def test_database_backup_restores_both_database_files(self):
        add_to_watchlist("MSFT")
        add_radar_item("AAPL")
        add_transaction("MSFT", "BUY", 2, 300, 1, "2025-01-02")
        backup = create_database_backup({
            "nova.sqlite3": self.path,
            "nova.db": self.radar_database,
        })

        remove_from_watchlist("MSFT")
        save_holding("AAPL", 4)
        add_radar_item("NVDA")
        add_transaction("NVDA", "BUY", 1, 100, 0, "2025-02-02")
        restore_database_backup(
            backup,
            {"nova.sqlite3": self.path, "nova.db": self.radar_database},
        )

        self.assertEqual(get_watchlist(), ["MSFT"])
        self.assertEqual(get_holdings(), {})
        self.assertEqual(get_radar_tickers(), ["AAPL"])
        self.assertEqual([row["ticker"] for row in get_transactions()], ["MSFT"])

    def test_invalid_database_backup_does_not_change_storage(self):
        save_holding("AAPL", 2)

        with self.assertRaises(ValueError):
            restore_database_backup(
                b"not a zip",
                {"nova.sqlite3": self.path, "nova.db": self.radar_database},
            )

        self.assertEqual(get_holdings()["AAPL"]["shares"], 2)


if __name__ == "__main__":
    unittest.main()
