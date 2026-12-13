import calendar
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import feedparser
import requests
import streamlit as st

from config.news_sources import NEWS_SOURCES
from modules.refresh_intervals import NEWS_REFRESH_INTERVAL_SECONDS


_LOGGER = logging.getLogger(__name__)
_LAST_SUCCESSFUL_UPDATE: dict[str, datetime] = {}
_LAST_ERRORS: dict[str, str] = {}


class _NoNewsAvailable(RuntimeError):
    pass


def _entry_datetime(entry: Any) -> datetime | None:
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if parsed:
        return datetime.fromtimestamp(
            calendar.timegm(parsed),
            tz=timezone.utc,
        )

    value = entry.get("published") or entry.get("updated")
    if not value:
        return None
    try:
        parsed_date = parsedate_to_datetime(value)
    except (TypeError, ValueError, OverflowError):
        try:
            parsed_date = datetime.fromisoformat(
                str(value).replace("Z", "+00:00")
            )
        except ValueError:
            return None
    if parsed_date.tzinfo is None:
        return parsed_date.replace(tzinfo=timezone.utc)
    return parsed_date.astimezone(timezone.utc)


def _fetch_feed(
    source: dict[str, str],
    category: str,
) -> list[tuple[datetime | None, dict[str, str]]]:
    try:
        response = requests.get(
            source["url"],
            headers={"User-Agent": "NovaMarketIntelligence/1.0"},
            timeout=8,
        )
        response.raise_for_status()
        parsed = feedparser.parse(response.content)
        stories = []
        for entry in parsed.entries:
            title = " ".join(str(entry.get("title", "")).split())
            link = str(entry.get("link", "")).strip()
            if not title or not link.startswith(("https://", "http://")):
                continue

            published_at = _entry_datetime(entry)
            entry_source = entry.get("source") or {}
            publisher = (
                entry_source.get("title")
                if hasattr(entry_source, "get") else None
            )
            stories.append((
                published_at,
                {
                    "title": title,
                    "source": str(publisher or source["source"]).strip(),
                    "published": (
                        published_at.isoformat(timespec="seconds")
                        if published_at else ""
                    ),
                    "link": link,
                    "category": category,
                },
            ))
        if not stories:
            _LOGGER.info("RSS feed returned no usable headlines: %s", source["url"])
        return stories
    except Exception as error:
        _LOGGER.warning("News feed %s failed: %s", source["url"], error)
        return []


@st.cache_data(ttl=NEWS_REFRESH_INTERVAL_SECONDS, show_spinner=False)
def _fetch_news_cached(
    category: str,
    limit: int,
) -> tuple[list[dict[str, str]], datetime]:
    sources = NEWS_SOURCES[category]
    with ThreadPoolExecutor(max_workers=min(3, len(sources))) as executor:
        feeds = list(executor.map(
            lambda source: _fetch_feed(source, category),
            sources,
        ))

    unique_stories = {}
    for feed in feeds:
        for published_at, story in feed:
            unique_stories.setdefault(story["link"], (published_at, story))

    if not unique_stories:
        raise _NoNewsAvailable(
            f"No usable headlines were returned by the {category} feeds."
        )

    ordered = sorted(
        unique_stories.values(),
        key=lambda item: (
            item[0] or datetime.min.replace(tzinfo=timezone.utc)
        ),
        reverse=True,
    )
    return [story for _, story in ordered[:limit]], datetime.now(timezone.utc)


def fetch_news(category: str, limit: int = 15) -> list[dict[str, str]]:
    if category not in NEWS_SOURCES:
        raise ValueError(f"Unknown news category: {category}")
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError("News limit must be a positive integer.")

    try:
        stories, updated_at = _fetch_news_cached(category, limit)
    except _NoNewsAvailable as error:
        _LAST_ERRORS[category] = str(error)
        return []

    _LAST_SUCCESSFUL_UPDATE[category] = updated_at
    _LAST_ERRORS.pop(category, None)
    return stories


def clear_news_cache() -> None:
    _fetch_news_cached.clear()


def last_successful_update(category: str) -> datetime | None:
    return _LAST_SUCCESSFUL_UPDATE.get(category)


def last_news_error(category: str) -> str | None:
    return _LAST_ERRORS.get(category)


def relative_time(published: str) -> str:
    if not published:
        return "time unavailable"
    try:
        timestamp = datetime.fromisoformat(published.replace("Z", "+00:00"))
    except ValueError:
        return "time unavailable"
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    seconds = (datetime.now(timezone.utc) - timestamp.astimezone(timezone.utc)).total_seconds()
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        return f"{int(seconds // 60)} min ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)} hr ago"
    return f"{int(seconds // 86400)} days ago"
