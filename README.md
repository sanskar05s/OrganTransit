# OrganTransit

OrganTransit is a React and FastAPI application for monitoring organ transport conditions. It supports Blynk-backed hardware readings and a deterministic simulated source for development. Supabase supplies authentication, PostgreSQL storage, row-level security, and Realtime subscriptions.

## Architecture

```text
ESP32 sensors -> Blynk Cloud -> FastAPI worker -> Supabase tables / Realtime -> React dashboard
                                      |                  |
                                      +-> Gemini API      +-> authenticated browser reads
React dashboard -> FastAPI control and AI routes
```

The API and sensor worker are separate processes. The worker polls active transports every three seconds and uses a database lease so only one worker holder polls at a time. Blynk credentials stay in `transport_secrets` and are read by the backend.

## What exists

- Supabase email/password accounts; doctor role requires an invite code.
- Doctor-owned transports with pending, active, completed, and aborted lifecycle states.
- Hardware (Blynk) and simulated readings, server-side alert rules, durable readings and alerts.
- Doctor controls for temperature mode, system state, transport secrets, and lifecycle.
- A React dashboard with sensor cards, history chart, Leaflet map, CSV download, theme toggle, and AI chat.
- AI chat, structured status, and alert explanation endpoints. Chat history is stored server-side.
- Firmware source and example secrets header under `firmware/v1/`.

## Not yet complete

- Family transport linking and recipient invitations are not implemented. The current family dashboard does not provide a working link-code form or multi-transport selector.
- Route planning, road distance, and ETA are not implemented.
- Family medical document upload, ambulance simulation/dashboard, handover, PDF reports, interventions, offline buffering, audit log, and CI/deployment verification remain future work.
- Hardware readings have not been verified as part of this local code change. Use simulated mode to exercise readings without an ESP32.

## Requirements

- Windows: Python 3.11, Node.js 20.19 or newer, npm.
- A Supabase project for application use.
- A Blynk token only for hardware transports; a Gemini API key only for AI calls.
- Docker Desktop is optional for the Compose path.

## Supabase setup

For a new database, run `supabase/schema.sql` once in the Supabase SQL Editor. For an existing database created from the baseline, apply only unapplied migrations in order. `0002_transport_lifecycle.sql` is for older databases; the baseline already contains its changes. `0003_sources_and_worker.sql` adds simulated sources and worker leasing. `0004_ai_hardening.sql` adds cached alert explanations and removes browser AI-message inserts. Review migration SQL before applying it. Do not rerun the baseline over an existing populated database.

## Local setup on Windows CMD

Create `backend\.env` from the template and fill its values in your local editor. Create `frontend\.env` from its template; only the Supabase publishable/anon key belongs in the frontend.

```cmd
cd /d "C:\Users\YARGANTIWAR\Desktop\Mini Project\OrganTransit\backend"
python -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements-dev.txt
copy .env.example .env
```

Start the API in the first CMD window:

```cmd
cd /d "C:\Users\YARGANTIWAR\Desktop\Mini Project\OrganTransit\backend"
.venv\Scripts\activate
python -m uvicorn main:app --reload --port 8000
```

Start the standalone worker in a second backend CMD window:

```cmd
cd /d "C:\Users\YARGANTIWAR\Desktop\Mini Project\OrganTransit\backend"
.venv\Scripts\activate
python worker.py
```

Start the frontend in a third CMD window:

```cmd
cd /d "C:\Users\YARGANTIWAR\Desktop\Mini Project\OrganTransit\frontend"
copy .env.example .env
npm ci
npm run dev
```

Open `http://localhost:5173`. `/health` is the API liveness endpoint; `/health/deep` checks Supabase and is rate limited. For a no-hardware demo, create a transport with **Simulated demo**, then start it while the worker is running.

## Environment variables

| Variable | Used by | Purpose |
| --- | --- | --- |
| `SUPABASE_URL` | Backend | Supabase project URL |
| `SUPABASE_SERVICE_ROLE_KEY` | Backend only | Service-role access; keep private |
| `GEMINI_API_KEY` | Backend | Gemini API authentication |
| `GEMINI_MODEL` | Backend | Model identifier; default `gemini-3.8-flash` |
| `ALLOWED_ORIGINS` | Backend | Comma-separated browser origins |
| `ENV` | Backend | `dev` or `prod`; default `dev` |
| `RUN_POLLER_IN_API` | Backend | Defaults false; standalone worker is preferred |
| `VITE_SUPABASE_URL` | Frontend | Public Supabase URL |
| `VITE_SUPABASE_ANON_KEY` | Frontend | Public publishable/anon key only |
| `VITE_API_BASE` | Frontend | FastAPI base URL |

## Tests and build

```cmd
cd /d "C:\Users\YARGANTIWAR\Desktop\Mini Project\OrganTransit\backend"
python -m pytest -q
python ..\scripts\check_no_secrets.py
cd /d "C:\Users\YARGANTIWAR\Desktop\Mini Project\OrganTransit\frontend"
npm ci
npm run build
npm audit --omit=dev --audit-level=high
```

On some Windows sandbox setups, Vite's default config loader cannot read its parent directory. If that occurs, use `npm run build -- --configLoader native`.

## Docker Compose

Create the local env files first. From CMD, set the public frontend build variables for the current window, then run Compose:

```cmd
set VITE_SUPABASE_URL=https://your-project.supabase.co
set VITE_SUPABASE_ANON_KEY=your-publishable-key
set VITE_API_BASE=http://localhost:8000
docker compose up --build
```

Compose starts API, worker, and static frontend services. The `VITE_*` values are compiled into the public frontend bundle; never pass a service-role key or other server secret as a frontend build argument.

## Deployment outline

Deployment is not configured or verified in this repository. A host must keep the FastAPI API and worker continuously running as separate processes, serve the frontend as static files with SPA fallback, provide backend environment variables through its secret manager, set the exact HTTPS frontend origin in `ALLOWED_ORIGINS`, and set Supabase Auth site/redirect URLs to the deployed frontend. Confirm `/health` and `/health/deep`, then run the simulated transport walkthrough before considering hardware. No hosting provider has been selected here.

## Security notes

- Backend routes verify Supabase JWTs and check doctor role and transport ownership.
- Supabase RLS limits browser reads; backend writes use the service role.
- Blynk and Gemini credentials are server-side. `backend/.env` and firmware `secrets.h` are ignored by Git.
- The AI receives database-loaded sensor/alert context, keeps chat history in the backend database, and renders model text through normal React text interpolation.
- Production settings require HTTPS origins and disable the API docs.

## Project layout

```text
backend/             FastAPI routes, AI, Blynk source, worker, tests
frontend/            React/Vite dashboard
firmware/v1/         ESP32 sketch and local secrets headers
supabase/            Baseline schema and unapplied upgrade migrations
scripts/             Local repository safety checks
```

Use the protected repository branch policy for any future commits; this README does not perform Git operations.
