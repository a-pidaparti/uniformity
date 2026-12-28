"""Location lookup and local-day forecasts from Open-Meteo."""

from datetime import datetime, timedelta, timezone
import json
from math import isfinite
from urllib.parse import urlencode
from urllib.request import urlopen


class WeatherError(Exception):
    pass


def fetch(url, **params):
    with urlopen(url + "?" + urlencode(params), timeout=4) as response:
        return json.load(response)


def forecast(location):
    city, _, region = location.partition(",")
    try:
        results = fetch("https://geocoding-api.open-meteo.com/v1/search",
                        name=city.strip(), count=10, language="en").get("results", [])
        if region.strip():
            qualifier = region.strip().casefold()
            qualifier = {"uk": "gb", "usa": "us"}.get(qualifier, qualifier)
            results = [place for place in results if qualifier in {
                place.get(key, "").casefold() for key in ("admin1", "country", "country_code")
            }]
        if not results:
            raise WeatherError("Location not found. Try a city and country or state.")
        place = results[0]
        data = fetch(
            "https://api.open-meteo.com/v1/forecast",
            latitude=place["latitude"], longitude=place["longitude"], timezone="auto",
            forecast_days=1, temperature_unit="celsius", wind_speed_unit="kmh",
            daily="temperature_2m_min,temperature_2m_max,precipitation_probability_max,wind_speed_10m_max",
        )
        local = timezone(timedelta(seconds=data["utc_offset_seconds"]))
        today = datetime.now(local).date().isoformat()
        daily = data["daily"]
        index = daily["time"].index(today)
        low, high, rain, wind = (daily[key][index] for key in (
            "temperature_2m_min", "temperature_2m_max", "precipitation_probability_max", "wind_speed_10m_max"
        ))
        if not all(isfinite(value) for value in (low, high, rain, wind)):
            raise ValueError("Missing conditions")
        label = ", ".join(place[key] for key in ("name", "admin1", "country") if place.get(key))
        conditions = f"{low:g}–{high:g} °C, {rain:g}% chance of precipitation, wind up to {wind:g} km/h"
        return {"location": label, "date": today, "conditions": conditions}
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError) as error:
        raise WeatherError("Forecast unavailable. Try again or turn off weather.") from error
