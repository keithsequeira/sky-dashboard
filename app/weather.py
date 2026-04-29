"""Open-Meteo forecast and current conditions."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx

logger = logging.getLogger(__name__)

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"


@dataclass
class HourlyPoint:
    time: datetime
    temperature_f: float | None
    precipitation_probability: int | None
    cloud_cover: int | None
    wind_speed_mph: float | None
    weather_code: int | None
    visibility_m: float | None


@dataclass
class WeatherBundle:
    current_temperature_f: float | None
    current_condition_summary: str
    current_precipitation_probability: int | None
    current_cloud_cover: int | None
    current_wind_speed_mph: float | None
    current_visibility_m: float | None
    current_weather_code: int | None
    hourly: list[HourlyPoint]
    is_thunderstorm_now: bool
    fetched_at: datetime


def _wmo_code_summary(code: int | None) -> str:
    if code is None:
        return "Unknown"
    # WMO Weather interpretation codes (WW) — simplified labels
    table: dict[int, str] = {
        0: "Clear",
        1: "Mainly clear",
        2: "Partly cloudy",
        3: "Overcast",
        45: "Fog",
        48: "Depositing rime fog",
        51: "Light drizzle",
        53: "Drizzle",
        55: "Dense drizzle",
        56: "Freezing drizzle",
        57: "Freezing drizzle",
        61: "Slight rain",
        63: "Rain",
        65: "Heavy rain",
        66: "Freezing rain",
        67: "Freezing rain",
        71: "Slight snow",
        73: "Snow",
        75: "Heavy snow",
        77: "Snow grains",
        80: "Rain showers",
        81: "Rain showers",
        82: "Violent rain showers",
        85: "Snow showers",
        86: "Heavy snow showers",
        95: "Thunderstorm",
        96: "Thunderstorm with hail",
        99: "Thunderstorm with hail",
    }
    return table.get(code, f"Weather code {code}")


def is_thunderstorm_code(code: int | None) -> bool:
    if code is None:
        return False
    return code in (95, 96, 99)


def _parse_local_time(iso: str, tz: ZoneInfo) -> datetime:
    dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        return dt.replace(tzinfo=tz)
    return dt.astimezone(tz)


def fetch_weather(latitude: float, longitude: float, timezone: str) -> WeatherBundle:
    """Fetch current + 12h hourly from Open-Meteo. Raises on HTTP/parse errors."""
    forecast_hours = 168
    params: dict[str, Any] = {
        "latitude": latitude,
        "longitude": longitude,
        "timezone": timezone,
        "temperature_unit": "fahrenheit",
        "wind_speed_unit": "mph",
        "current": ",".join(
            [
                "temperature_2m",
                "relative_humidity_2m",
                "precipitation_probability",
                "cloud_cover",
                "wind_speed_10m",
                "weather_code",
                "visibility",
            ]
        ),
        "hourly": ",".join(
            [
                "temperature_2m",
                "precipitation_probability",
                "cloud_cover",
                "wind_speed_10m",
                "weather_code",
                "visibility",
            ]
        ),
        "forecast_hours": forecast_hours,
    }
    tz = ZoneInfo(timezone)
    logger.info("Requesting Open-Meteo forecast lat=%s lon=%s", latitude, longitude)
    with httpx.Client(timeout=20.0) as client:
        r = client.get(OPEN_METEO_URL, params=params)
        r.raise_for_status()
        data = r.json()

    current = data.get("current") or {}
    hourly = data.get("hourly") or {}
    times_raw: list[str] = hourly.get("time") or []

    temps = hourly.get("temperature_2m") or []
    pops = hourly.get("precipitation_probability") or []
    clouds = hourly.get("cloud_cover") or []
    winds = hourly.get("wind_speed_10m") or []
    codes = hourly.get("weather_code") or []
    vis = hourly.get("visibility") or []

    points: list[HourlyPoint] = []
    # Open-Meteo typically returns `forecast_hours + 1` hourly points (inclusive range).
    for i, t in enumerate(times_raw[: forecast_hours + 1]):
        points.append(
            HourlyPoint(
                time=_parse_local_time(t, tz),
                temperature_f=temps[i] if i < len(temps) else None,
                precipitation_probability=int(pops[i]) if i < len(pops) and pops[i] is not None else None,
                cloud_cover=int(clouds[i]) if i < len(clouds) and clouds[i] is not None else None,
                wind_speed_mph=float(winds[i]) if i < len(winds) and winds[i] is not None else None,
                weather_code=int(codes[i]) if i < len(codes) and codes[i] is not None else None,
                visibility_m=float(vis[i]) if i < len(vis) and vis[i] is not None else None,
            )
        )

    hourly_display = points

    wc = current.get("weather_code")
    wc_int = int(wc) if wc is not None else None
    now = datetime.now(tz)

    return WeatherBundle(
        current_temperature_f=float(current["temperature_2m"])
        if current.get("temperature_2m") is not None
        else None,
        current_condition_summary=_wmo_code_summary(wc_int),
        current_precipitation_probability=int(current["precipitation_probability"])
        if current.get("precipitation_probability") is not None
        else None,
        current_cloud_cover=int(current["cloud_cover"])
        if current.get("cloud_cover") is not None
        else None,
        current_wind_speed_mph=float(current["wind_speed_10m"])
        if current.get("wind_speed_10m") is not None
        else None,
        current_visibility_m=float(current["visibility"])
        if current.get("visibility") is not None
        else None,
        current_weather_code=wc_int,
        hourly=hourly_display,  # full forecast slice; UI uses first 12 rows
        is_thunderstorm_now=is_thunderstorm_code(wc_int),
        fetched_at=now,
    )


def fetch_weather_safe(latitude: float, longitude: float, timezone: str) -> tuple[WeatherBundle | None, str | None]:
    """Returns (bundle, error_message)."""
    try:
        return fetch_weather(latitude, longitude, timezone), None
    except httpx.HTTPStatusError as e:
        msg = f"Weather service returned an error ({e.response.status_code}). Try again later."
        logger.warning("Open-Meteo HTTP error: %s", e)
        return None, msg
    except httpx.RequestError as e:
        msg = "Could not reach the weather service. Check your network connection."
        logger.warning("Open-Meteo request error: %s", e)
        return None, msg
    except (KeyError, ValueError, TypeError) as e:
        msg = "Weather data could not be parsed. The service may have changed its format."
        logger.exception("Open-Meteo parse error: %s", e)
        return None, msg
