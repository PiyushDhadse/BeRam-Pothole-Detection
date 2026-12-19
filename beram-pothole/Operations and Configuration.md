---
title: Operations and Configuration
type: runbook
tags:
  - beram
  - operations
  - setup
---

# Operations and Configuration

## Prerequisites

- Python 3.11 is used by the supplied Dockerfile.
- Node.js/npm for the Next.js client.
- The ONNX model file `backend/models/best.onnx`.

## Start the API

From the project root:

Install the pinned dependencies listed in [requirements.txt](<Project Files/BeRAM Pothole Detector/requirements.txt>):

```powershell
python -m pip install -r requirements.txt
python -m uvicorn backend.main:app --reload --host 0.0.0.0 --port 8000
```

Health check: `http://localhost:8000/health`. Interactive API docs: `http://localhost:8000/docs`.

## Start the web app

In a second terminal:

```powershell
Set-Location .\beram
npm ci
npm run dev
```

Open `http://localhost:3000`. Other available scripts are `npm run build`, `npm start`, and `npm run lint`.

The repository root is the canonical API working directory. A compatibility package also exists under `beram/backend/`, so `python -m backend` can be launched from `beram/`; it delegates the application to the root `backend/` implementation.

## Environment

| Variable | Component | Default / purpose |
|---|---|---|
| `NEXT_PUBLIC_API_URL` | Web | `http://localhost:8000`; HTTP API base URL. |
| `NEXT_PUBLIC_WS_URL` | Web | Derived from API base URL; optional explicit WebSocket URL. |
| `NEXT_PUBLIC_DEFAULT_CONF` | Web | `0.35`; scanner model confidence threshold, constrained to `(0, 1]`. |
| `MAX_UPLOAD_BYTES` | API | `26214400` bytes (25 MiB). |
| `MAX_IMAGE_PIXELS` | API | `16000000`. |
| `DATABASE_URL` | API | PostgreSQL URL; unset uses SQLite. |
| `SUPABASE_URL` / `SUPABASE_SERVICE_ROLE_KEY` | API | Private Supabase Storage configuration. |
| `DUPLICATE_DISTANCE_M` | API | `10.0` metres. |
| `DUPLICATE_WINDOW_S` | API | `30.0` seconds. |
| `LOG_LEVEL` | API | `INFO`. |
| `HOST` / `PORT` | API module entry point | `0.0.0.0` / `8000`. |
| `RELOAD` | `python -m backend` entry point | Enables Uvicorn reload when set to `1`, `true`, or `yes`; default disabled. |

The snapshot contains `beram/.env.local`; it was copied as requested. Its contents are intentionally not reproduced in these notes. Treat the vault as sensitive, especially if it is synced or shared.

## Docker

The root [dockerfile](<Project Files/BeRAM Pothole Detector/dockerfile>) builds the API using `python:3.11-slim`, installs `requirements.txt`, copies `backend/`, and runs Uvicorn on port 7860:

```powershell
docker build -f dockerfile -t beram-api .
docker run --rm -p 7860:7860 beram-api
```

The API container does not build or serve the Next.js web app. Confirm that the model weights are present in the build context.

## Troubleshooting

- **Frontend cannot reach API:** ensure the API is listening at the configured base URL; a phone cannot use its own `localhost` to reach a different host.
- **Camera/GPS unavailable:** use HTTPS or localhost and grant browser permissions; desktop camera use requires enabling it in the scanner UI.
- **Model startup failure:** verify `backend/models/best.onnx` exists and ONNX Runtime is installed.
- **No map pins:** reports are persisted only when a detection and both GPS coordinates are present; confirm the scanner has a GPS fix.
- **No dashboard HTML at API root:** current snapshot lacks `backend/dashboard/index.html`; the FastAPI route intentionally responds with JSON when that file is absent. The Next.js dashboard is served separately.

See [[Project Overview]] for system boundaries and [[Backend API]] for response/error details.
