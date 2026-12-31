# OrganTransit

OrganTransit is an educational prototype for organ-transport monitoring. It combines a React dashboard, a FastAPI API and worker, Supabase Auth/Postgres/Realtime, simulated readings, and ESP32/Blynk firmware. It is not validated or authorized for clinical decisions or life-critical use.

## Architecture

```text
ESP32 v2 -> Blynk Cloud -> FastAPI worker -> Supabase
                                  ^              |
React dashboard <-> FastAPI API  |              +-> Realtime -> dashboard
React dashboard -------------------------------> Supabase Auth / permitted reads
Synthetic ambulance trips -> leased FastAPI worker -> Supabase -> doctor dashboard
```

The ESP32 publishes valid sensor datastreams to Blynk. The worker reads configured datastreams, applies sensor-health and alert rules, and stores readings. Simulated transports use the same worker processing path without an ESP32 or Blynk token. Browser writes, AI requests, route requests, and CSV exports go through FastAPI. Browser reads and Realtime subscriptions use Supabase with the signed-in user's permissions.

## Current scope

- Doctor transport lifecycle: create, start, complete, abort, and read-only terminal states.
- Hardware (Blynk) and simulated reading sources, sensor health, alerts, transport history, event timeline, and summaries.
- Family share codes bound to two normalized email addresses, limited to two uses/viewers, with doctor revoke/remove controls.
- Transport details, route/ETA, CSV export, AI chat/status/alert explanations, charts, gauges, and map.
- Firmware v1 and v2 source in `firmware/`; v2 bench behavior has **not been verified on hardware**.
- Synthetic ambulance trips: doctor-only fleet overview, lifecycle and crew console, NEWS2, simulated ECG, routes, alerts, summary and CSV export. These are implemented but have not been checked in a browser or against the live database.
- Family and visitors can use an isolated, stateless ambulance vitals demo. Clinical AI handover, PDF reports, offline buffering, and production deployment are not part of the current scope.

## Requirements

- Windows: Python 3.11, Node.js 20.19+ and npm.
- A Supabase project for application use.
- Gemini API key for AI features; ORS API key for real road routing. Simulated demo routing works without ORS.
- Blynk device token for a hardware transport. Keep device credentials server-side in backend environment/transport secrets and local firmware secrets; do not put them in frontend env files or Git.

## Supabase setup

For a new project, run `supabase/schema.sql` once. For an existing database, apply only unapplied migrations, in order. Never rerun the baseline schema over a populated project.

| Migration | Purpose | Read-only verification |
| --- | --- | --- |
| `0002_transport_lifecycle.sql` | Lifecycle timestamps, code, transition guards, Realtime tables | Check lifecycle columns, trigger functions, and `supabase_realtime` membership. Skip when the baseline already contains it. |
| `0003_sources_and_worker.sql` | Source/device state and worker lease | Check `transports.source_type`, `device_online`, `last_error`, and `acquire_worker_lease`. |
| `0004_ai_hardening.sql` | Cached alert explanation and AI-message policy | Check `alerts.ai_explanation`, `alerts.ai_explained_at`, and the AI message policies. |
| `0005_share_links.sql` | Email-bound family codes and redemption function | Check function signature/settings, table constraints, RLS, policies, and role grants. |
| `0006_transport_details.sql` | Organ, origin, destination, case reference and notes | Check the five columns and their named constraints on `transports`. |
| `0007_transport_events.sql` | Append-only event timeline and family event policy | Check table, guards, two SELECT policies, and Realtime publication membership. |
| `0008_sensor_health.sql` | Sensor-health JSON state | Check `transports.sensor_health`. |
| `0009_routes.sql` | Saved route geometry and terminal write guard | Check `transport_routes`, its guard trigger, SELECT policies, and Realtime membership. |
| `0010_reading_extras.sql` | Peak acceleration, speed, GPS validity and device-status fields | Check the four added `sensor_readings` columns. |
| `0011_ambulance_core.sql` | Synthetic ambulance tables, lifecycle, RLS and Realtime | Review and apply only after earlier migrations; confirm seven tables and the lifecycle trigger. |
| `0012_ambulance_routes.sql` | Ambulance routes and terminal write guard | Apply after 0011; confirm route table, doctor policy and trigger. |

Migration SQL is in `supabase/migrations/`. Verify the exact objects and policy expectations before applying any migration. `supabase/migrations/README.md` contains lifecycle checks; run `python scripts/check_migrations.py` to check migration object names against the full baseline.

## Local setup (Windows CMD)

Create `backend\.env` from the example and fill it in your local editor. Create `frontend\.env` from its example. Only public Supabase URL/publishable key, API URL, and map display settings belong in the frontend file.

```cmd
cd /d "C:\Users\YARGANTIWAR\Desktop\Mini Project\OrganTransit\backend"
python -m venv .venv
.venv\Scripts\activate.bat
python -m pip install -r requirements-dev.txt
copy .env.example .env
```

Start the API in one CMD window:

```cmd
cd /d "C:\Users\YARGANTIWAR\Desktop\Mini Project\OrganTransit\backend"
.venv\Scripts\activate.bat
python -m uvicorn main:app --reload --port 8000
```

Start the worker in a second CMD window:

```cmd
cd /d "C:\Users\YARGANTIWAR\Desktop\Mini Project\OrganTransit\backend"
.venv\Scripts\activate.bat
python worker.py
```

Start the frontend in a third CMD window:

```cmd
cd /d "C:\Users\YARGANTIWAR\Desktop\Mini Project\OrganTransit\frontend"
copy .env.example .env
npm ci
npm run dev
```

Open `http://localhost:5173`. The API liveness endpoint is `/health`; `/health/deep` performs a database check and is rate limited. For a no-hardware demo, create a **Simulated demo** transport and start it while the worker runs.

After migrations 0011 and 0012 are reviewed and applied, doctors can use Home → Ambulance Monitoring to create units and dispatch synthetic trips. The worker produces one reading per active trip every `VITALS_INTERVAL_S` seconds. Enter manual origin/destination coordinates for a route; without ORS, the route is explicitly labelled as a demo. Family accounts see only the separate, stateless interactive ambulance demo.

## Environment variables

Templates are `backend/.env.example` and `frontend/.env.example`. Keep values local; names and purposes are:

| Name | Where | Purpose |
| --- | --- | --- |
| `SUPABASE_URL` | Backend | Supabase project URL. |
| `SUPABASE_SERVICE_ROLE_KEY` | Backend only | Server database/auth access. Secret. |
| `GEMINI_API_KEY` | Backend | Gemini authentication. Secret. |
| `GEMINI_MODEL` | Backend | Model identifier; default is configured in `backend/config.py`. |
| `ORS_API_KEY` | Backend | OpenRouteService routing; optional for simulated demo routes. Secret. |
| `ALLOWED_ORIGINS` | Backend | Comma-separated exact browser origins. |
| `ENV` | Backend | `dev` or `prod`. |
| `RUN_POLLER_IN_API` | Backend | Optional in-process poller switch; standalone worker is preferred. |
| `BLYNK_BACKEND_PROFILE` | Backend | Profile metadata slug selected by the backend. |
| `BLYNK_UPLOAD_INTERVAL_S` | Backend/firmware config | Upload interval in seconds. |
| `BLYNK_POLL_INTERVAL_S` | Backend | Worker poll interval; cannot be below upload interval. |
| `VITALS_INTERVAL_S` | Worker | Ambulance reading interval, default 2 seconds. |
| `HOSPITAL_NAME`, `HOSPITAL_LAT`, `HOSPITAL_LNG` | Backend | Optional public hospital destination. Both coordinates must be provided together; manual destination coordinates can be entered at dispatch. |
| `BLYNK_TOKEN_BENCH`, `BLYNK_TOKEN_DEMO`, `BLYNK_TOKEN_SPARE` | Backend environment only | Profile credentials, when configured. Never put these in frontend env. |
| `SIMULATE_SENSOR_FAULTS` | Worker | `true` enables simulated fault phases for testing. |
| `VITE_SUPABASE_URL` | Frontend build/runtime | Public Supabase project URL. |
| `VITE_SUPABASE_ANON_KEY` | Frontend build/runtime | Public publishable/anon key; never a service-role key. |
| `VITE_API_BASE` | Frontend | FastAPI base URL. |
| `VITE_MAP_TILE_URL`, `VITE_MAP_ATTRIBUTION` | Frontend | Map tile URL and required attribution. |

## Tests and build

```cmd
cd /d "C:\Users\YARGANTIWAR\Desktop\Mini Project\OrganTransit\backend"
.venv\Scripts\activate.bat
python -m pytest -q
python ..\scripts\check_migrations.py
cd /d "C:\Users\YARGANTIWAR\Desktop\Mini Project\OrganTransit\frontend"
npm run build
```

If Vite's default config loader fails in the local sandbox, use `npm run build -- --configLoader native`.

The detailed API reference and demo script are maintained locally under `docs/`. That directory is intentionally ignored by Git and is not included in this commit.

## Deployment and safety

Deployment is **not configured or verified**. A deployment needs a continuously running API and worker, a static frontend with SPA fallback, managed backend secrets, HTTPS, exact CORS origins, and correct Supabase Auth redirect URLs. Do not use the prototype for patient care or life-critical transport monitoring.

`legacy/` is historical reference only and is not part of the current application. Firmware build and device behavior require separate review and bench verification before any upload.
