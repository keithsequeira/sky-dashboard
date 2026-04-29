# Sky Dashboard (Version 1)

A simple always-on web dashboard for a Raspberry Pi that answers:

1. Is it reasonable to play soccer outside?
2. Is it reasonable to stargaze with a telescope tonight?
3. Which bright objects (Moon, Venus, Mars, Jupiter, Saturn) are likely up after astronomical dusk?

Weather comes from [Open-Meteo](https://open-meteo.com/). Sun, twilight, and moon phase use [Astral](https://pypi.org/project/astral/). Planet positions use [Skyfield](https://rhodesmill.org/skyfield/) with the JPL `de421.bsp` ephemeris (downloaded on first use, cached in the container volume or under `~/.skyfield-data` locally).

## Requirements

- Python 3.11+ (3.12 recommended)
- Or Docker / Docker Compose

## Setup

1. Clone or copy this repository.

2. Copy the example environment file and edit coordinates and label:

   ```bash
   cp .env.example .env
   ```

   Set at least:

   - `LATITUDE`, `LONGITUDE` — decimal degrees  
   - `TIMEZONE` — IANA name, e.g. `America/New_York`  
   - `LOCATION_NAME` — label shown on the dashboard  

   Defaults match the example (Tampa, FL).

3. Install dependencies (virtual environment recommended):

   ```bash
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```

   On Linux/macOS use `source .venv/bin/activate`.

## Run locally (without Docker)

From the **project root** (the folder that contains `app/` and `requirements.txt`):

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Open `http://127.0.0.1:8000/`. The page auto-refreshes every 15 minutes via a meta refresh.

## Run with Docker Compose

Ensure `.env` exists next to `docker-compose.yml`, then:

```bash
docker compose up --build
```

Browse to `http://localhost:8000/`. A named volume stores Skyfield ephemeris data so the large download is reused across restarts.

## Deploy on a Raspberry Pi

1. Install Docker on the Pi (official Docker docs for Debian/Raspberry Pi OS).

2. Copy the project to the Pi (for example with `scp` or `git clone`).

3. Create `.env` on the Pi with your latitude, longitude, timezone, and location name.

4. From the project directory:

   ```bash
   docker compose up --build -d
   ```

5. On a small display, point Chromium or the system browser at `http://127.0.0.1:8000/` (or the Pi’s LAN IP from another device).

**Note:** The first Skyfield run downloads `de421.bsp` (~17 MB). Keep the `skyfield-data` volume or allow one-time network access.

## Open Chromium full-screen on boot (Raspberry Pi OS)

These steps are typical for kiosk-style use; adjust paths if your project lives elsewhere.

1. Install Chromium if needed (`sudo apt install chromium-browser` or use the preinstalled browser).

2. Create an autostart entry, for example `~/.config/autostart/sky-dashboard.desktop`:

   ```ini
   [Desktop Entry]
   Type=Application
   Name=Sky Dashboard
   Exec=chromium-browser --kiosk --app=http://127.0.0.1:8000/
   X-GNOME-Autostart-enabled=true
   ```

3. Ensure the dashboard container or `uvicorn` starts before the browser (e.g. enable Docker service, or add a short `sleep` in a wrapper script).

4. Reboot and confirm the dashboard loads. Exit kiosk mode with `Alt+F4` or configured shortcut.

## Project layout

- `app/main.py` — FastAPI routes and template context  
- `app/weather.py` — Open-Meteo client  
- `app/astronomy.py` — Astral + Skyfield  
- `app/scoring.py` — Soccer / stargazing rules and “best window” text  
- `app/config.py` — `pydantic-settings` from `.env`  
- `app/templates/index.html` — Jinja2 dashboard  
- `app/static/style.css` — Layout and dark theme  

## Future enhancement ideas

- Push notifications or LED integration for GO/NO changes  
- Longer-range forecast and historical “how often we were right”  
- Deeper ephemeris (fainter DSOs) with rise/set tables  
- Per-user saved locations  
- Offline cache of last good weather JSON when the API fails  
- Lighter ephemeris or bundled BSP for fully air-gapped Pis  

## License

Use and modify for personal projects as you like; respect third-party data and ephemeris terms (Open-Meteo, JPL DE421, etc.).
