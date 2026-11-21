import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from modules.market_schedule import get_us_market_schedule


NEW_YORK = ZoneInfo("America/New_York")


class MarketScheduleTests(unittest.TestCase):
    def test_open_market_counts_down_to_close(self):
        now = datetime(2026, 11, 17, 10, 0, tzinfo=NEW_YORK)
        schedule = get_us_market_schedule(now)

        self.assertEqual(schedule.status, "OPEN")
        self.assertEqual(schedule.event_label, "CLOSES IN")
        self.assertEqual(schedule.event_at.hour, 16)
        self.assertEqual(schedule.seconds_to_event, 6 * 60 * 60)

    def test_premarket_counts_down_to_open(self):
        now = datetime(2026, 11, 17, 8, 0, tzinfo=NEW_YORK)
        schedule = get_us_market_schedule(now)

        self.assertEqual(schedule.status, "PRE-MARKET")
        self.assertEqual(schedule.event_label, "OPENS IN")
        self.assertEqual(schedule.event_at.hour, 9)
        self.assertEqual(schedule.event_at.minute, 30)
        self.assertEqual(schedule.seconds_to_event, 90 * 60)

    def test_weekend_counts_down_to_next_weekday_open(self):
        now = datetime(2026, 11, 21, 12, 0, tzinfo=NEW_YORK)
        schedule = get_us_market_schedule(now)

        self.assertEqual(schedule.status, "CLOSED")
        self.assertEqual(schedule.event_at.weekday(), 0)
        self.assertEqual(schedule.seconds_to_event, 45 * 60 * 60 + 30 * 60)

    def test_naive_datetime_is_treated_as_new_york_local_time(self):
        schedule = get_us_market_schedule(datetime(2026, 11, 17, 10, 0))
        self.assertEqual(schedule.current.tzinfo, NEW_YORK)


if __name__ == "__main__":
    unittest.main()
