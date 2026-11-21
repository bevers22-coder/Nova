from io import BytesIO
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from data.weather import get_weather_for_location


class WeatherTests(unittest.TestCase):
    def setUp(self):
        get_weather_for_location.clear()

    def tearDown(self):
        get_weather_for_location.clear()

    def test_geocodes_city_and_returns_three_day_fahrenheit_forecast(self):
        geocoding = BytesIO(
            b'{"results":[{"name":"Chicago","admin1":"Illinois",'
            b'"country":"United States","latitude":41.88,"longitude":-87.63}]}'
        )
        forecast = BytesIO(
            b'{"current":{"time":"2026-11-17T10:00","temperature_2m":72,'
            b'"relative_humidity_2m":50,"apparent_temperature":70,'
            b'"precipitation":0.0,"weather_code":1,"wind_speed_10m":5},'
            b'"daily":{"time":["2026-11-17","2026-11-18","2026-11-19"],'
            b'"weather_code":[1,2,3],'
            b'"temperature_2m_min":[40,42,43],'
            b'"temperature_2m_max":[60,62,63]}}'
        )

        with patch(
            "data.weather.urlopen",
            side_effect=[geocoding, forecast],
        ) as request:
            result = get_weather_for_location("Chicago")
            cached_result = get_weather_for_location("Chicago")

        self.assertEqual(result, cached_result)
        self.assertEqual(request.call_count, 2)
        self.assertEqual(result["resolved_location"], "Chicago, Illinois, United States")
        self.assertEqual(len(result["daily"]["time"]), 3)
        self.assertIn("fetched_at", result)
        self.assertEqual(request.call_args_list[0].kwargs["timeout"], 8)
        self.assertEqual(request.call_args_list[1].kwargs["timeout"], 8)
        forecast_query = parse_qs(urlparse(request.call_args_list[1].args[0]).query)
        self.assertEqual(forecast_query["temperature_unit"], ["fahrenheit"])
        self.assertEqual(forecast_query["forecast_days"], ["3"])

    def test_unmatched_city_raises_and_is_not_cached(self):
        with patch(
            "data.weather.urlopen",
            side_effect=lambda *_args, **_kwargs: BytesIO(b'{"results":[]}'),
        ) as request:
            for _ in range(2):
                with self.assertRaisesRegex(ValueError, "No weather location matched"):
                    get_weather_for_location("Atlantis")

        self.assertEqual(request.call_count, 2)


if __name__ == "__main__":
    unittest.main()
