"""Sun, twilight, moon phase (Astral) and bright planet visibility (Skyfield)."""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone as dt_timezone
from zoneinfo import ZoneInfo

from astral import Depression, Observer
from astral.moon import phase as moon_phase_value
from astral.sun import dawn, dusk, sunset

logger = logging.getLogger(__name__)

SYNODIC_DAYS = 29.53058867


@dataclass
class SunTwilightInfo:
    sunset: datetime
    astronomical_dusk: datetime
    astronomical_dawn_next: datetime
    night_start: datetime
    night_end: datetime


@dataclass
class MoonInfo:
    phase_days: float
    phase_label: str
    illumination_percent: float


@dataclass
class PlanetVisibility:
    name: str
    visible: bool
    detail: str
    direction: str  # Compass toward object at best altitude (e.g. "Southwest"), or "—"


def _compass_direction_8(azimuth_degrees: float) -> str:
    """Map astronomical azimuth (0° = north, 90° = east) to an 8-point compass label."""
    a = (float(azimuth_degrees) % 360.0 + 360.0) % 360.0
    labels = (
        "North",
        "Northeast",
        "East",
        "Southeast",
        "South",
        "Southwest",
        "West",
        "Northwest",
    )
    idx = int((a + 22.5) / 45.0) % 8
    return labels[idx]


@dataclass
class AstronomyBundle:
    sun: SunTwilightInfo
    moon: MoonInfo
    planets: list[PlanetVisibility]
    dso_hints: list[str]
    error: str | None


def _moon_phase_label(phase_days: float) -> str:
    """phase_days is Astral's 0..~27.99 scale (see astral.moon.phase)."""
    if phase_days < 1.75:
        return "New moon"
    if phase_days < 7:
        return "Waxing crescent"
    if phase_days < 10.5:
        return "First quarter"
    if phase_days < 14:
        return "Waxing gibbous"
    if phase_days < 17.5:
        return "Full moon"
    if phase_days < 21:
        return "Waning gibbous"
    if phase_days < 24.75:
        return "Last quarter"
    return "Waning crescent"


def moon_illumination_percent(phase_days: float) -> float:
    """Approximate fraction of Moon illuminated (0=new, 100=full)."""
    p = max(0.0, min(float(phase_days), 28.0))
    return max(
        0.0,
        min(100.0, 50.0 * (1.0 - math.cos(2.0 * math.pi * p / SYNODIC_DAYS))),
    )


def compute_sun_twilight(latitude: float, longitude: float, tz_name: str, on: date) -> SunTwilightInfo:
    obs = Observer(latitude=latitude, longitude=longitude)
    tz = ZoneInfo(tz_name)
    ss = sunset(obs, on, tz)
    astro_dusk = dusk(obs, on, Depression.ASTRONOMICAL, tz)
    next_day = on + timedelta(days=1)
    astro_dawn = dawn(obs, next_day, Depression.ASTRONOMICAL, tz)
    return SunTwilightInfo(
        sunset=ss,
        astronomical_dusk=astro_dusk,
        astronomical_dawn_next=astro_dawn,
        night_start=astro_dusk,
        night_end=astro_dawn,
    )


def tonight_dso_hints(latitude: float, moon_illumination_pct: float, month: int) -> list[str]:
    """Short seasonal deep-sky hints (not a full catalog); complements planet ephemeris."""
    hints: list[str] = []
    illum = moon_illumination_pct
    northern = latitude >= 0.0

    if illum > 70:
        hints.append(
            "Bright Moon washes out faint galaxies and most nebulae—bright planets and star clusters are easier."
        )
    elif illum > 40:
        hints.append(
            "Some moonlight: try brighter Messier targets (e.g. Orion Nebula, globulars) when skies are clear."
        )
    else:
        hints.append(
            "Darker skies tonight: faint galaxies and emission nebulae are realistic if forecast stays clear."
        )

    # Rough hemisphere-aligned seasons by calendar month
    if northern:
        if month in (12, 1, 2):
            hints.append("Winter highlights: Orion Nebula (M42), Andromeda Galaxy (M31), Pleiades (M45).")
        elif month in (3, 4, 5):
            hints.append("Spring highlights: galaxies in Leo/Virgo (e.g. M65/M66), Beehive (M44).")
        elif month in (6, 7, 8):
            hints.append(
                "Summer Milky Way: Lagoon (M8), Swan (M17), Hercules globular (M13), many open clusters."
            )
        else:
            hints.append("Autumn highlights: Andromeda (M31), Pegasus galaxy chain, bright clusters.")
    else:
        if month in (12, 1, 2):
            hints.append("Southern summer sky: Milky Way band; Large/Small Magellanic Clouds; Omega Centauri.")
        elif month in (3, 4, 5):
            hints.append("Autumn (southern): good galaxy fields toward Virgo/Fornax when Moon allows.")
        elif month in (6, 7, 8):
            hints.append("Winter (southern): Orion/Sirius region—Orion Nebula (M42), bright open clusters.")
        else:
            hints.append("Spring (southern): Carina, Southern Cross region—Eta Carinae Nebula, Jewel Box.")

    return hints[:3]


def compute_moon(on_local_date: date) -> MoonInfo:
    # Astral moon.phase expects the calendar date (UTC semantics in doc; local date is fine for V1)
    p = moon_phase_value(on_local_date)
    return MoonInfo(
        phase_days=p,
        phase_label=_moon_phase_label(p),
        illumination_percent=moon_illumination_percent(p),
    )


def _ensure_local(dt: datetime, tz: ZoneInfo) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=tz)
    return dt.astimezone(tz)


def _fmt_ampm(local: datetime) -> str:
    h12 = local.hour % 12
    if h12 == 0:
        h12 = 12
    ampm = "AM" if local.hour < 12 else "PM"
    return f"{h12}:{local.minute:02d} {ampm}"


def _planet_visibility_skyfield(
    latitude: float,
    longitude: float,
    tz_name: str,
    night_start: datetime,
    night_end: datetime,
) -> list[PlanetVisibility]:
    """Sample altitudes during the night window; visible if any sample > min degrees."""
    from skyfield.api import load, wgs84

    tz = ZoneInfo(tz_name)
    night_start = _ensure_local(night_start, tz)
    night_end = _ensure_local(night_end, tz)
    if night_end <= night_start:
        night_end = night_start + timedelta(hours=8)

    min_alt_deg = 10.0
    targets: list[tuple[str, str]] = [
        ("Moon", "moon"),
        ("Venus", "venus"),
        ("Mars", "mars"),
        ("Jupiter", "jupiter barycenter"),
        ("Saturn", "saturn barycenter"),
    ]

    logger.info("Loading ephemeris for planet visibility (may download on first run)")
    eph = load("de421.bsp")
    ts = load.timescale()
    earth = eph["earth"]
    here = earth + wgs84.latlon(latitude_degrees=latitude, longitude_degrees=longitude)

    results: list[PlanetVisibility] = []
    step = timedelta(minutes=45)
    samples: list[datetime] = []
    t = night_start
    while t <= night_end:
        samples.append(t)
        t += step
    if len(samples) < 2:
        samples = [night_start, night_start + timedelta(hours=2), night_end]

    for label, key in targets:
        best_alt = -90.0
        best_az_deg = 0.0
        best_when: datetime | None = None
        visible_any = False
        for sample in samples:
            utc = sample.astimezone(dt_timezone.utc)
            sky_t = ts.from_datetime(utc)
            body = eph["moon"] if key == "moon" else eph[key]
            apparent = here.at(sky_t).observe(body).apparent()
            altaz = apparent.altaz()
            alt = altaz[0]
            az = altaz[1]
            deg = alt.degrees
            az_deg = az.degrees
            if deg > best_alt:
                best_alt = deg
                best_when = sample
                best_az_deg = az_deg
            if deg >= min_alt_deg:
                visible_any = True
        if visible_any and best_when is not None:
            tw = best_when.astimezone(tz)
            detail = f"Up to ~{best_alt:.0f}° near {_fmt_ampm(tw)}"
            direction = _compass_direction_8(best_az_deg)
        else:
            detail = f"Below ~{min_alt_deg:.0f}° or not up this night"
            direction = "—"
        results.append(
            PlanetVisibility(name=label, visible=visible_any, detail=detail, direction=direction)
        )

    return results


def build_astronomy_bundle(latitude: float, longitude: float, tz_name: str) -> AstronomyBundle:
    tz = ZoneInfo(tz_name)
    now = datetime.now(tz)
    today = now.date()

    try:
        sun_info = compute_sun_twilight(latitude, longitude, tz_name, today)
    except ValueError as e:
        logger.warning("Sun/twilight calculation failed: %s", e)
        msg = "Sun or twilight could not be computed for this location or date."
        dummy = datetime.now(ZoneInfo(tz_name))
        sun_info = SunTwilightInfo(
            sunset=dummy,
            astronomical_dusk=dummy,
            astronomical_dawn_next=dummy + timedelta(hours=8),
            night_start=dummy,
            night_end=dummy + timedelta(hours=8),
        )
        return AstronomyBundle(
            sun=sun_info,
            moon=compute_moon(today),
            planets=[],
            dso_hints=[],
            error=msg,
        )

    moon = compute_moon(today)

    planets: list[PlanetVisibility] = []
    try:
        planets = _planet_visibility_skyfield(
            latitude, longitude, tz_name, sun_info.night_start, sun_info.night_end
        )
    except Exception as e:
        logger.warning("Skyfield planet check failed: %s", e)
        return AstronomyBundle(
            sun=sun_info,
            moon=moon,
            planets=[],
            dso_hints=tonight_dso_hints(latitude, moon.illumination_percent, today.month),
            error="Planet visibility could not be computed (ephemeris or network issue).",
        )

    dso = tonight_dso_hints(latitude, moon.illumination_percent, today.month)
    return AstronomyBundle(sun=sun_info, moon=moon, planets=planets, dso_hints=dso, error=None)


def is_astronomical_night_now(latitude: float, longitude: float, tz_name: str, now: datetime | None = None) -> bool:
    """True if local time is between today's astronomical dusk and following astronomical dawn."""
    tz = ZoneInfo(tz_name)
    n = (now or datetime.now(tz)).astimezone(tz)
    today = n.date()
    yesterday = today - timedelta(days=1)
    try:
        s_today = compute_sun_twilight(latitude, longitude, tz_name, today)
        s_yesterday = compute_sun_twilight(latitude, longitude, tz_name, yesterday)
    except ValueError:
        return False
    start_t = _ensure_local(s_today.night_start, tz)
    end_t = _ensure_local(s_today.night_end, tz)
    start_y = _ensure_local(s_yesterday.night_start, tz)
    end_y = _ensure_local(s_yesterday.night_end, tz)
    return (start_y <= n < end_y) or (start_t <= n < end_t)
