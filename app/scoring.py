"""Soccer and stargazing heuristics and best-time windows."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from .astronomy import SunTwilightInfo, is_astronomical_night_now
from .weather import HourlyPoint, WeatherBundle, is_thunderstorm_code

logger = logging.getLogger(__name__)

SoccerVerdict = Literal["GO", "MAYBE", "NO"]
StargazeVerdict = Literal["EXCELLENT", "FAIR", "POOR"]
ScheduledSoccerVerdict = Literal["GO", "MAYBE", "NO", "UNAVAILABLE"]


@dataclass
class SoccerScore:
    verdict: SoccerVerdict
    reason: str


@dataclass
class ScheduledSoccerScore:
    verdict: ScheduledSoccerVerdict
    reason: str
    session_label: str


@dataclass
class StargazeScore:
    verdict: StargazeVerdict
    reason: str
    forecast_verdict: StargazeVerdict
    forecast_reason: str


@dataclass
class HourlyStargazeRow:
    time: datetime
    cloud_cover: int
    rain_probability: int
    verdict: StargazeVerdict


def _hourly_in_night(
    hourly: list[HourlyPoint],
    night_start: datetime,
    night_end: datetime,
    tz: ZoneInfo,
) -> list[HourlyPoint]:
    ns = night_start.astimezone(tz)
    ne = night_end.astimezone(tz)
    out: list[HourlyPoint] = []
    for h in hourly:
        ht = h.time if h.time.tzinfo else h.time.replace(tzinfo=tz)
        ht = ht.astimezone(tz)
        if ns <= ht < ne:
            out.append(h)
    return out


def _soccer_single_hour(
    temp_f: float | None,
    rain_pct: int | None,
    wind_mph: float | None,
    code: int | None,
) -> SoccerVerdict:
    """Classify one hour in isolation (for best-window search)."""
    rain = rain_pct if rain_pct is not None else 0
    wind = wind_mph if wind_mph is not None else 0.0
    temp = temp_f if temp_f is not None else 70.0
    storm = is_thunderstorm_code(code)

    if rain > 50 or storm or wind > 22 or temp < 45 or temp > 95:
        return "NO"
    if rain < 30 and wind < 15 and 55 <= temp <= 88 and not storm:
        return "GO"
    return "MAYBE"


def score_soccer(
    temp_f: float | None,
    rain_pct: int | None,
    wind_mph: float | None,
    thunderstorm_anywhere: bool,
) -> SoccerScore:
    rain = rain_pct if rain_pct is not None else 0
    wind = wind_mph if wind_mph is not None else 0.0
    temp = temp_f if temp_f is not None else 70.0
    storm = thunderstorm_anywhere

    if rain > 50 or storm or wind > 22 or temp < 45 or temp > 95:
        parts: list[str] = []
        if storm:
            parts.append("thunderstorm in current conditions or forecast")
        if rain > 50:
            parts.append(f"rain chance {rain}%")
        if wind > 22:
            parts.append(f"wind {wind:.0f} mph")
        if temp < 45 or temp > 95:
            parts.append(f"temp {temp:.0f} °F")
        return SoccerScore("NO", "; ".join(parts) or "harsh conditions")

    go_rain = rain < 30
    go_wind = wind < 15
    go_temp = 55 <= temp <= 88

    if go_rain and go_wind and go_temp and not storm:
        return SoccerScore("GO", "Comfortable temperature, light wind, low rain chance.")

    hints: list[str] = []
    if not go_rain:
        hints.append(f"rain chance {rain}%")
    if not go_wind:
        hints.append(f"wind {wind:.0f} mph")
    if not go_temp:
        hints.append(f"temp {temp:.0f} °F")
    return SoccerScore("MAYBE", "Borderline: " + ", ".join(hints))


def _next_soccer_session_windows(
    now: datetime,
    tz: ZoneInfo,
    *,
    count: int = 2,
) -> list[tuple[datetime, datetime]]:
    """Next Tue/Fri 08:00-10:00 local session windows starting from `now`."""
    target_weekdays = (1, 4)  # Tue, Fri where Monday=0
    local_now = now.astimezone(tz)

    windows: list[tuple[datetime, datetime]] = []
    # Search forward; at most we need a couple of weeks to find 2 sessions.
    for day_offset in range(0, 21):
        day = local_now.date() + timedelta(days=day_offset)
        if day.weekday() not in target_weekdays:
            continue

        start = datetime.combine(day, datetime.min.time()).replace(
            hour=8, minute=0, second=0, microsecond=0, tzinfo=tz
        )
        end = start + timedelta(hours=2)

        # Skip windows that already ended.
        if end <= local_now:
            continue

        windows.append((start, end))
        if len(windows) >= count:
            break

    return windows


def score_soccer_session_window(
    weather: WeatherBundle,
    tz_name: str,
    start: datetime,
    end: datetime,
) -> ScheduledSoccerScore:
    tz = ZoneInfo(tz_name)
    start_local = start.astimezone(tz)
    end_local = end.astimezone(tz)
    session_label = f"{start_local.strftime('%a %H:%M')} - {end_local.strftime('%H:%M')}"

    points = [h for h in weather.hourly if start_local <= h.time.astimezone(tz) < end_local]
    if not points:
        return ScheduledSoccerScore(
            verdict="UNAVAILABLE",
            reason="Forecast does not reach this session yet. Check closer to game time.",
            session_label=session_label,
        )

    rain_values = [p.precipitation_probability or 0 for p in points]
    wind_values = [p.wind_speed_mph or 0.0 for p in points]
    temp_values = [p.temperature_f or 70.0 for p in points]
    storm_any = any(is_thunderstorm_code(p.weather_code) for p in points)

    rain_peak = max(rain_values)
    wind_peak = max(wind_values)
    temp_min = min(temp_values)
    temp_max = max(temp_values)

    if rain_peak > 50 or storm_any or wind_peak > 22 or temp_min < 45 or temp_max > 95:
        reasons: list[str] = []
        if storm_any:
            reasons.append("thunderstorm risk")
        if rain_peak > 50:
            reasons.append(f"rain up to {rain_peak}%")
        if wind_peak > 22:
            reasons.append(f"wind up to {wind_peak:.0f} mph")
        if temp_min < 45 or temp_max > 95:
            reasons.append(f"temps {temp_min:.0f}-{temp_max:.0f} F")
        return ScheduledSoccerScore("NO", ", ".join(reasons), session_label)

    all_ideal = (
        rain_peak < 30
        and wind_peak < 15
        and temp_min >= 55
        and temp_max <= 88
        and not storm_any
    )
    if all_ideal:
        return ScheduledSoccerScore(
            "GO",
            f"Looks good: rain <= {rain_peak}%, wind <= {wind_peak:.0f} mph, temps {temp_min:.0f}-{temp_max:.0f} F.",
            session_label,
        )

    return ScheduledSoccerScore(
        "MAYBE",
        f"Borderline session: rain <= {rain_peak}%, wind <= {wind_peak:.0f} mph, temps {temp_min:.0f}-{temp_max:.0f} F.",
        session_label,
    )


def score_next_two_scheduled_soccer(
    weather: WeatherBundle | None,
    tz_name: str,
    *,
    count: int = 2,
) -> list[ScheduledSoccerScore] | None:
    """Score the next `count` Tue/Fri 08:00-10:00 sessions."""
    if weather is None:
        return None

    tz = ZoneInfo(tz_name)
    now = datetime.now(tz)
    windows = _next_soccer_session_windows(now, tz, count=count)
    scores: list[ScheduledSoccerScore] = []
    for start, end in windows:
        scores.append(score_soccer_session_window(weather, tz_name, start, end))

    # Defensive: if we couldn't find enough windows (unlikely), pad with UNAVAILABLE.
    while len(scores) < count:
        scores.append(
            ScheduledSoccerScore(
                verdict="UNAVAILABLE",
                reason="Could not determine upcoming soccer session time.",
                session_label="Tue/Fri 08:00 - 10:00",
            )
        )
    return scores[:count]


def score_stargazing_current(
    is_dark: bool,
    cloud_pct: int | None,
    rain_pct: int | None,
    moon_illumination_pct: float,
) -> tuple[StargazeVerdict, str]:
    cloud = cloud_pct if cloud_pct is not None else 50
    rain = rain_pct if rain_pct is not None else 0

    if not is_dark:
        return "POOR", "Still daytime or bright twilight — sky not dark yet."

    if cloud > 50 or rain > 40:
        return "POOR", f"Heavy clouds or wet conditions (cloud ~{cloud}%, rain chance ~{rain}%)."

    excellent = cloud < 25 and rain < 20 and moon_illumination_pct <= 40
    if excellent:
        return (
            "EXCELLENT",
            f"Dark sky, clouds ~{cloud}%, rain ~{rain}%, moon ~{moon_illumination_pct:.0f}% lit.",
        )

    if cloud <= 50 and rain <= 40:
        return (
            "FAIR",
            f"Usable night: clouds ~{cloud}%, rain ~{rain}%, moon ~{moon_illumination_pct:.0f}% lit.",
        )

    return "POOR", "Conditions are difficult for observing."


def score_stargazing_forecast_night(
    night_hours: list[HourlyPoint],
    moon_illumination_pct: float,
) -> tuple[StargazeVerdict, str]:
    """Assume astronomical darkness; use worst cloud/rain in the night window."""
    if not night_hours:
        return "FAIR", "No hourly data for tonight — forecast unclear."

    clouds = [h.cloud_cover for h in night_hours if h.cloud_cover is not None]
    rains = [h.precipitation_probability for h in night_hours if h.precipitation_probability is not None]
    storm_any = any(is_thunderstorm_code(h.weather_code) for h in night_hours)

    cloud = max(clouds) if clouds else 50
    rain = max(rains) if rains else 0

    if storm_any or cloud > 50 or rain > 40:
        return "POOR", f"Tonight's outlook: peaks near {cloud}% cloud, {rain}% rain chance."

    if cloud < 25 and rain < 20 and moon_illumination_pct <= 40:
        return (
            "EXCELLENT",
            f"Tonight looks clear (clouds ≤{cloud}%, rain ≤{rain}%), moon ~{moon_illumination_pct:.0f}% lit.",
        )

    return (
        "FAIR",
        f"Tonight mixed but workable (clouds ≤{cloud}%, rain ≤{rain}%), moon ~{moon_illumination_pct:.0f}% lit.",
    )


def score_stargazing_hour(
    cloud_pct: int | None,
    rain_pct: int | None,
    weather_code: int | None,
    moon_illumination_pct: float,
) -> StargazeVerdict:
    cloud = cloud_pct if cloud_pct is not None else 50
    rain = rain_pct if rain_pct is not None else 0

    if is_thunderstorm_code(weather_code) or cloud > 50 or rain > 40:
        return "POOR"
    if cloud < 25 and rain < 20 and moon_illumination_pct <= 40:
        return "EXCELLENT"
    return "FAIR"


def build_stargazing_hourly_rows(
    hourly: list[HourlyPoint],
    sunset: datetime,
    tz: ZoneInfo,
    moon_illumination_pct: float,
) -> list[HourlyStargazeRow]:
    """Build sunset->midnight local mini table rows for stargazing."""
    if not hourly:
        return []

    sunset_local = sunset.astimezone(tz)
    cutoff = (sunset_local + timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    if cutoff <= sunset_local:
        return []

    rows: list[HourlyStargazeRow] = []
    for h in hourly:
        t = h.time if h.time.tzinfo else h.time.replace(tzinfo=tz)
        tl = t.astimezone(tz)
        if sunset_local <= tl <= cutoff:
            cloud = h.cloud_cover if h.cloud_cover is not None else 50
            rain = (
                h.precipitation_probability
                if h.precipitation_probability is not None
                else 0
            )
            verdict = score_stargazing_hour(
                h.cloud_cover,
                h.precipitation_probability,
                h.weather_code,
                moon_illumination_pct,
            )
            rows.append(
                HourlyStargazeRow(
                    time=tl,
                    cloud_cover=cloud,
                    rain_probability=rain,
                    verdict=verdict,
                )
            )
    return rows


def best_soccer_window(hourly: list[HourlyPoint], tz: ZoneInfo) -> str:
    if not hourly:
        return "No hourly data — cannot estimate a soccer window."

    tagged: list[tuple[datetime, SoccerVerdict]] = []
    for h in hourly:
        t = h.time.astimezone(tz)
        v = _soccer_single_hour(h.temperature_f, h.precipitation_probability, h.wind_speed_mph, h.weather_code)
        tagged.append((t, v))

    best_start: datetime | None = None
    best_end: datetime | None = None
    best_len = 0
    run_start: datetime | None = None
    run_end: datetime | None = None
    for t, v in tagged:
        if v == "GO":
            if run_start is None:
                run_start = t
            run_end = t
        else:
            if run_start is not None and run_end is not None:
                length = int((run_end - run_start).total_seconds() // 3600) + 1
                if length > best_len:
                    best_len = length
                    best_start, best_end = run_start, run_end
            run_start = None
            run_end = None
    if run_start is not None:
        run_end = tagged[-1][0]
        length = int((run_end - run_start).total_seconds() // 3600) + 1
        if length > best_len:
            best_len = length
            best_start, best_end = run_start, run_end

    if best_start is None or best_end is None or best_len <= 0:
        return "No solid GO window in the next 12 hours — check MAYBE hours."

    return (
        f"{best_start.strftime('%a %H:%M')} – {best_end.strftime('%H:%M')} "
        f"({best_len}h possible GO)"
    )


def best_stargazing_window(
    hourly: list[HourlyPoint],
    sun: SunTwilightInfo,
    tz: ZoneInfo,
) -> str:
    ns = sun.night_start.astimezone(tz)
    ne = sun.night_end.astimezone(tz)
    night_pts = [h for h in hourly if ns <= (h.time if h.time.tzinfo else h.time.replace(tzinfo=tz)).astimezone(tz) < ne]
    if not night_pts:
        return "Tonight's window lines up outside the 12-hour chart — check after dusk."

    ok_start: datetime | None = None
    ok_end: datetime | None = None
    best_span = -1
    cur_s: datetime | None = None
    cur_e: datetime | None = None
    for h in night_pts:
        c = h.cloud_cover if h.cloud_cover is not None else 100
        r = h.precipitation_probability if h.precipitation_probability is not None else 100
        t = h.time if h.time.tzinfo else h.time.replace(tzinfo=tz)
        t = t.astimezone(tz)
        ok = c < 35 and r < 30 and not is_thunderstorm_code(h.weather_code)
        if ok:
            if cur_s is None:
                cur_s = t
            cur_e = t
        else:
            if cur_s is not None and cur_e is not None:
                span = int((cur_e - cur_s).total_seconds() // 3600) + 1
                if span > best_span:
                    best_span = span
                    ok_start, ok_end = cur_s, cur_e
            cur_s = None
            cur_e = None
    if cur_s is not None:
        last_t = night_pts[-1].time
        last_t = last_t if last_t.tzinfo else last_t.replace(tzinfo=tz)
        last_t = last_t.astimezone(tz)
        end_seg = cur_e if cur_e is not None else last_t
        span = int((end_seg - cur_s).total_seconds() // 3600) + 1
        if span > best_span:
            ok_start, ok_end = cur_s, end_seg
            best_span = span

    if ok_start is None or ok_end is None or best_span <= 0:
        return "No long stretch of clearer skies in the forecast — any clear spell is worth trying."

    return f"{ok_start.strftime('%a %H:%M')} – {ok_end.strftime('%H:%M')}"


def build_scores(
    weather: WeatherBundle | None,
    sun: SunTwilightInfo,
    moon_illumination_pct: float,
    latitude: float,
    longitude: float,
    tz_name: str,
) -> tuple[SoccerScore | None, StargazeScore | None]:
    tz = ZoneInfo(tz_name)
    if weather is None:
        return None, None

    tstorm = is_thunderstorm_code(weather.current_weather_code) or any(
        is_thunderstorm_code(h.weather_code) for h in weather.hourly
    )
    soccer = score_soccer(
        weather.current_temperature_f,
        weather.current_precipitation_probability,
        weather.current_wind_speed_mph,
        tstorm,
    )

    dark = is_astronomical_night_now(latitude, longitude, tz_name)
    cur_v, cur_r = score_stargazing_current(
        dark,
        weather.current_cloud_cover,
        weather.current_precipitation_probability,
        moon_illumination_pct,
    )
    night_slice = _hourly_in_night(weather.hourly, sun.night_start, sun.night_end, tz)
    fc_v, fc_r = score_stargazing_forecast_night(night_slice, moon_illumination_pct)

    st = StargazeScore(verdict=cur_v, reason=cur_r, forecast_verdict=fc_v, forecast_reason=fc_r)
    return soccer, st
