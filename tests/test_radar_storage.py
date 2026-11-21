import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from db.storage import (
    add_radar_item,
    clear_radar_items,
    get_radar_items,
    get_radar_tickers,
    initialize_radar_storage,
    remove_radar_item,
)


class RadarStorageTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temporary_directory.name) / "nova.db"
        self.path_patcher = patch(
            "db.storage._database_path",
            return_value=self.database_path,
        )
        self.path_patcher.start()
        initialize_radar_storage()

    def tearDown(self):
        self.path_patcher.stop()
        self.temporary_directory.cleanup()

    def test_items_persist_and_remove_by_ticker_identity(self):
        add_radar_item("aapl")
        add_radar_item("MSFT")
        add_radar_item("NVDA")

        self.assertEqual(get_radar_tickers(), ["AAPL", "MSFT", "NVDA"])
        remove_radar_item("msft")

        self.assertEqual(get_radar_tickers(), ["AAPL", "NVDA"])
        self.assertEqual(
            [item["ticker"] for item in get_radar_items()],
            ["AAPL", "NVDA"],
        )

    def test_duplicate_add_preserves_existing_notes(self):
        add_radar_item("NVDA", "earnings watch")
        add_radar_item("nvda", "replacement")

        self.assertEqual(get_radar_items()[0]["notes"], "earnings watch")

    def test_legacy_watchlist_migrates_once_without_resurrecting_removals(self):
        self.database_path.unlink()
        initialize_radar_storage(["NVDA", "MSFT"])
        self.assertEqual(get_radar_tickers(), ["MSFT", "NVDA"])

        remove_radar_item("NVDA")
        initialize_radar_storage(["NVDA", "MSFT"])

        self.assertEqual(get_radar_tickers(), ["MSFT"])

    def test_clear_all_removes_only_radar_items(self):
        add_radar_item("NVDA")
        add_radar_item("MSFT")
        clear_radar_items()

        self.assertEqual(get_radar_items(), [])

    def test_invalid_ticker_is_rejected(self):
        with self.assertRaises(ValueError):
            add_radar_item("not a ticker")


if __name__ == "__main__":
    unittest.main()
