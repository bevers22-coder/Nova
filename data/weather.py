import json
import math
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlencode
from urllib.request import urlopen

import streamlit as st

from modules.refresh_intervals import WEATHER_REFRESH_INTERVAL_SECONDS


def _get_json(endpoint: str, params: dict[str, Any]) -> dict[str, Any]:
    with urlopen(
        f"{endpoint}?{urlencode(params)}",
        timeout=8,
    ) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Open-Meteo returned a non-object response.")
    return payload


@st.cache_data(ttl=WEATHER_REFRESH_INTERVAL_SECONDS, show_spinner=False)
def get_weather_for_location(location: str) -> dict[str, Any]:
    cleaned_location = location.strip()
    if not cleaned_location:
        raise ValueError("Enter a location before requesting weather.")

    geocoding = _get_json(
        "https://geocoding-api.open-meteo.com/v1/search",
        {
            "name": cleaned_location,
            "count": 1,
            "language": "en",
            "format": "json",
        },
    )
    places = geocoding.get("results") or []
    if not places:
        raise ValueError(f"No weather location matched “{cleaned_location}”.")

    place = places[0]
    weather = _get_json(
        "https://api.open-meteo.com/v1/forecast",
        {
            "latitude": place["latitude"],
            "longitude": place["longitude"],
            "current": (
                "temperature_2m,relative_humidity_2m,apparent_temperature,"
                "precipitation,weather_code,wind_speed_10m"
            ),
            "daily": "weather_code,temperature_2m_max,temperature_2m_min",
            "temperature_unit": "fahrenheit",
            "wind_speed_unit": "mph",
            "precipitation_unit": "inch",
            "timezone": "auto",
            "forecast_days": 3,
        },
    )
    if not isinstance(weather.get("current"), dict) or not isinstance(
        weather.get("daily"), dict
    ):
        raise ValueError("Open-Meteo returned an incomplete forecast.")
    current_fields = {
        "time",
        "temperature_2m",
        "relative_humidity_2m",
        "apparent_temperature",
        "precipitation",
        "weather_code",
        "wind_speed_10m",
    }
    if not current_fields.issubset(weather["current"]):
        raise ValueError("Open-Meteo current conditions are incomplete.")
    daily_fields = {
        "time",
        "weather_code",
        "temperature_2m_min",
        "temperature_2m_max",
    }
    if not daily_fields.issubset(weather["daily"]):
        raise ValueError("Open-Meteo daily forecast is incomplete.")
    if any(
        not isinstance(weather["daily"][field], list)
        or len(weather["daily"][field]) < 3
        for field in daily_fields
    ):
        raise ValueError("Open-Meteo returned fewer than three forecast days.")
    try:
        for day in weather["daily"]["time"][:3]:
            datetime.fromisoformat(day)
    except (TypeError, ValueError) as error:
        raise ValueError("Open-Meteo returned an invalid forecast date.") from error
    numeric_fields = (
        "temperature_2m",
        "relative_humidity_2m",
        "apparent_temperature",
        "precipitation",
        "weather_code",
        "wind_speed_10m",
    )
    if any(
        not isinstance(weather["current"][field], (int, float))
        or not math.isfinite(float(weather["current"][field]))
        for field in numeric_fields
    ):
        raise ValueError("Open-Meteo current conditions contain invalid values.")
    for field in (
        "weather_code",
        "temperature_2m_min",
        "temperature_2m_max",
    ):
        if any(
            not isinstance(value, (int, float))
            or not math.isfinite(float(value))
            for value in weather["daily"][field][:3]
        ):
            raise ValueError("Open-Meteo daily forecast contains invalid values.")

    weather["resolved_location"] = ", ".join(
        part
        for part in (
            place.get("name"),
            place.get("admin1"),
            place.get("country"),
        )
        if part
    )
    weather["fetched_at"] = datetime.now(timezone.utc).isoformat(
        timespec="seconds"
    )
    return weather
