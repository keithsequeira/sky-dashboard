"""FastAPI entrypoint for the Sky Dashboard."""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .astronomy import AstronomyBundle, build_astronomy_bundle
from .config import get_settings
from .scoring import (
    best_soccer_window,
    best_stargazing_window,
    build_stargazing_hourly_rows,
    build_scores,
    score_next_two_scheduled_soccer,
)
from .weather import fetch_weather_safe

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

app = FastAPI(title="Sky Dashboard", version="1.0.0")
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")


def _soccer_css(verdict: str | None) -> str:
    if verdict == "GO":
        return "status-go"
    if verdict == "MAYBE":
        return "status-maybe"
    if verdict == "NO":
        return "status-no"
    if verdict == "UNAVAILABLE":
        return "status-unknown"
    return "status-unknown"


def _star_css(verdict: str | None) -> str:
    if verdict == "EXCELLENT":
        return "status-excellent"
    if verdict == "FAIR":
        return "status-fair"
    if verdict == "POOR":
        return "status-poor"
    return "status-unknown"


def _visibility_mi(visibility_m: float | None) -> str | None:
    if visibility_m is None:
        return None
    return f"{visibility_m / 1609.34:.1f} mi"


@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request) -> HTMLResponse:
    settings = get_settings()
    lat, lon = settings.latitude, settings.longitude
    tz_name = settings.timezone
    place = settings.location_name

    weather, weather_error = fetch_weather_safe(lat, lon, tz_name)
    astro: AstronomyBundle = build_astronomy_bundle(lat, lon, tz_name)
    soccer, stargaze = build_scores(
        weather,
        astro.sun,
        astro.moon.illumination_percent,
        lat,
        lon,
        tz_name,
    )

    tz = ZoneInfo(tz_name)
    now_local = datetime.now(tz)
    current_date_label = f"{now_local:%a}, {now_local:%b} {now_local.day}, {now_local:%Y}"

    soccer_window = (
        best_soccer_window(weather.hourly[:12], tz) if weather else "Weather unavailable."
    )
    soccer_schedules = score_next_two_scheduled_soccer(weather, tz_name)
    star_window = (
        best_stargazing_window(weather.hourly, astro.sun, tz) if weather else "Weather unavailable."
    )
    stargaze_hourly_rows = (
        build_stargazing_hourly_rows(
            weather.hourly,
            astro.sun.sunset,
            tz,
            astro.moon.illumination_percent,
        )
        if weather
        else []
    )
    soccer_primary_verdict = (
        soccer_schedules[0].verdict if soccer_schedules else (soccer.verdict if soccer else None)
    )
    soccer_primary_class = _soccer_css(soccer_primary_verdict)

    stargaze_primary_verdict = (
        stargaze.forecast_verdict if stargaze else None
    )
    stargaze_class = _star_css(stargaze_primary_verdict)

    ctx = {
        "location_name": place,
        "latitude": lat,
        "longitude": lon,
        "timezone": tz_name,
        "current_date_label": current_date_label,
        "weather": weather,
        "weather_error": weather_error,
        "astro": astro,
        "soccer": soccer,
        "soccer_schedules": soccer_schedules,
        "stargaze": stargaze,
        "soccer_class": soccer_primary_class,
        "soccer_daily_class": _soccer_css(soccer.verdict if soccer else None),
        "stargaze_class": stargaze_class,
        "soccer_window": soccer_window,
        "stargazing_window": star_window,
        "stargaze_hourly_rows": stargaze_hourly_rows,
        "visibility_mi": _visibility_mi(weather.current_visibility_m) if weather else None,
    }
    logger.info("Rendered dashboard for %s", place)
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context=ctx,
    )
