import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

import requests

from config.news_sources import NEWS_SOURCES
from data.news import (
    _fetch_news_cached,
    fetch_news,
    last_news_error,
    last_successful_update,
    relative_time,
)


class NewsTests(unittest.TestCase):
    def setUp(self):
        _fetch_news_cached.clear()

    def tearDown(self):
        _fetch_news_cached.clear()

    def test_merges_deduplicates_and_sorts_headlines(self):
        first_url = NEWS_SOURCES["Markets"][0]["url"]
        second_url = NEWS_SOURCES["Markets"][1]["url"]
        feeds = {
            first_url: b"""<rss><channel><item>
              <title>Market update</title>
              <link>https://example.test/market</link>
              <pubDate>Mon, 16 Nov 2026 10:00:00 GMT</pubDate>
            </item><item>
              <title>Earlier update</title>
              <link>https://example.test/earlier</link>
              <pubDate>Sun, 15 Nov 2026 10:00:00 GMT</pubDate>
            </item></channel></rss>""",
            second_url: b"""<rss><channel><item>
              <title>Duplicate title</title>
              <link>https://example.test/market</link>
              <pubDate>Tue, 17 Nov 2026 10:00:00 GMT</pubDate>
            </item><item>
              <title>Newest update</title>
              <link>https://example.test/newest</link>
              <pubDate>Tue, 17 Nov 2026 12:00:00 GMT</pubDate>
            </item></channel></rss>""",
        }

        def response_for(url, **kwargs):
            self.assertEqual(kwargs["timeout"], 8)
            response = Mock()
            response.content = feeds[url]
            response.raise_for_status.return_value = None
            return response

        with patch("data.news.requests.get", side_effect=response_for) as request:
            stories = fetch_news("Markets")
            cached_stories = fetch_news("Markets")

        self.assertEqual(
            [story["title"] for story in stories],
            ["Newest update", "Market update", "Earlier update"],
        )
        self.assertEqual(stories, cached_stories)
        self.assertEqual(request.call_count, 2)
        self.assertEqual(
            set(stories[0]),
            {"title", "source", "published", "link", "category"},
        )
        self.assertEqual(stories[1]["category"], "Markets")
        self.assertIsNotNone(last_successful_update("Markets"))
        self.assertIsNone(last_news_error("Markets"))

    def test_empty_result_is_not_cached(self):
        with patch(
            "data.news.requests.get",
            side_effect=requests.Timeout("offline"),
        ) as request:
            self.assertEqual(fetch_news("Sports"), [])
            self.assertEqual(fetch_news("Sports"), [])

        self.assertEqual(request.call_count, 4)
        self.assertIn("Sports", last_news_error("Sports"))

    def test_rejects_unknown_category_and_nonpositive_limit(self):
        with self.assertRaises(ValueError):
            fetch_news("Weather")
        with self.assertRaises(ValueError):
            fetch_news("Sports", limit=0)

    def test_formats_published_time_as_relative_age(self):
        published = (datetime.now(timezone.utc) - timedelta(minutes=12)).isoformat()
        self.assertEqual(relative_time(published), "12 min ago")
        self.assertEqual(relative_time(""), "time unavailable")


if __name__ == "__main__":
    unittest.main()
