# Deploying BeRAM

Architecture:

- **Backend (FastAPI + YOLOv8-seg via ONNX Runtime):** Render or Railway, built from the root `Dockerfile` (port from the injected `PORT`).
- **Frontend (Next.js):** Vercel native Next.js builder, configured from `beram/`.
- **Database:** PostgreSQL (`DATABASE_URL`) for reports, photo/video metadata, scan sessions, and processing jobs. Local development defaults to SQLite at `<BERAM_DATA_DIR>/beram.db`.
- **Media storage:** Supabase Storage private bucket (`SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `SUPABASE_STORAGE_BUCKET=road-media`) for photos, videos, frames, and report images. Without Supabase env vars, local development falls back to database blobs + local report image cache.
- **Local fallback data:** `BERAM_DATA_DIR` (default `/app/data` in Docker) holds the SQLite DB when `DATABASE_URL` is unset and a best-effort cache of report JPEGs.

## 1. Deploy the backend on Railway

1. Push the repository to GitHub.
2. In Railway, choose **New Project → Deploy from GitHub repo** and select this repository.
   - Railway automatically detects the root `Dockerfile` (must keep the capital `D`).
3. Open the service **Settings → Networking → Generate Domain**.
   - Do not hardcode port `7860`; Railway injects `PORT` and the container listens on it.
   - Copy the generated `https://...up.railway.app` domain.
4. Configure the database:
   - Add a PostgreSQL service (or use Neon/Supabase) and set the backend service variable:
     `DATABASE_URL=postgresql://user:password@host:5432/dbname?sslmode=require`
   - For Supabase Postgres, use Project → Connect → **Session pooler** URI as `DATABASE_URL`.
   - Add a volume mounted at `/app/data` only if you use SQLite fallback or want the local report-image cache; PostgreSQL is the source of truth.
5. Configure Supabase Storage (private bucket `road-media`):
   - Set backend environment variables:
     - `SUPABASE_URL=https://<project-ref>.supabase.co`
     - `SUPABASE_SERVICE_ROLE_KEY=<service-role-key>` (backend-only secret)
     - `SUPABASE_STORAGE_BUCKET=road-media`
   - The backend stores uploaded frames/videos/report images in `road-media` and serves them through short-lived signed URLs. Raw media bytes are no longer stored in Postgres when Supabase is configured.
6. Configure healthcheck:
   - **Settings → Deploy → Healthcheck Path:** `/health`
   - Optional service variables: `LOG_LEVEL=INFO`, `MAX_UPLOAD_BYTES`, `MAX_IMAGE_PIXELS`, `DUPLICATE_DISTANCE_M`, `DUPLICATE_WINDOW_S`.
7. Deploy and verify:
   - `https://<railway-domain>/health` → `{"status":"ok","model_loaded":true,"model_backend":"onnx","database":"connected","storage":"supabase","device":"cpu"}`
   - `https://<railway-domain>/docs` → FastAPI docs
   - `https://<railway-domain>/reports` → `{"reports":[...]}`

> Keep the backend at **1 replica/instance** for now: WebSocket broadcasts are in-memory. PostgreSQL is shared, so reports/media can move to multiple replicas once WebSocket fan-out is added (e.g. Redis/pub-sub).

### Render alternative

The same root `Dockerfile` also works on Render:

- Create a **Web Service** from the repo with Runtime **Docker**, Dockerfile Path `Dockerfile`.
- Health Check Path: `/health`.
- Do not set a fixed port; Render injects `PORT` and the container listens on it.
- Add a Render PostgreSQL database (or Neon/Supabase) and set `DATABASE_URL` in the web service's Environment Variables.
- Add Supabase Storage env vars (`SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `SUPABASE_STORAGE_BUCKET=road-media`) to the Render backend service. Keep the service-role key backend-only.
- A Render Disk mounted at `/app/data` is optional: needed only for SQLite fallback / local report-image cache, not for PostgreSQL data or Supabase media.
- Trigger **Clear build cache & deploy** after pulling dependency changes (Runtime packages are now ONNX Runtime instead of Ultralytics/PyTorch, plus SQLAlchemy/psycopg).
- If the build previously installed a broken OpenCV, trigger **Clear build cache & deploy** after pulling the updated `requirements.txt`.

#### Render free-tier memory notes (512 MB limit)

The backend previously exceeded Render's memory limit because importing PyTorch/Ultralytics plus a CPU segmentation prediction peaked around 600-900 MB. Runtime inference now uses `onnxruntime` with the exported `backend/models/best.onnx` (tracked in git), and never imports PyTorch/Ultralytics unless the ONNX file is missing. Local measurements after prediction are ~175-180 MB RSS for both 640x480 live frames and full-size images.

- `BERAM_PRIVACY_BLUR` is **off by default**. OpenCV 4.11's Haar cascade face/plate detector allocates ~150-300 MB on first use; enable `BERAM_PRIVACY_BLUR=1` only on hosts with more than 1 GB RAM.
- `MAX_IMAGE_PIXELS` defaults to `16_000_000` so very large uploads cannot allocate huge decode/annotation copies.
- Prediction processing is serialized to prevent concurrent requests from stacking memory spikes.
- `BERAM_ORT_THREADS` (default `1`) and `BERAM_CV_THREADS` (default `1`) tune CPU use; raise `BERAM_ORT_THREADS` on local multi-core machines.
- Keep the service at **1 instance** and set Health Check Path to `/health`; after deploy, `/health` should report `"model_backend":"onnx"` and `"device":"cpu"`.

## Database schema

The backend creates tables automatically on startup (`backend/database.py`):

| Table | Purpose |
|---|---|
| `reports` | Pothole/crack reports with GPS coordinates, severity, timestamp, and linked report image |
| `media_assets` | Photos, videos, and camera frames metadata; bytes live in Supabase Storage (`storage_provider`, `storage_bucket`, `storage_path`) or in the DB blob column when Supabase is not configured |
| `scan_sessions` | Groups rear-camera/video scan frames into a session |
| `processing_jobs` | Queue rows (`queued`/`processing`/`completed`/`failed`) for future asynchronous model inference |
| `app_meta` | Internal migration flags (e.g. one-time legacy `reports.json` import) |

Supported database configuration:

- `DATABASE_URL=postgresql://...` (also accepts `postgres://`) → normalized to `postgresql+psycopg://` for psycopg 3.
- `DATABASE_URL` unset → SQLite file at `BERAM_DATA_DIR/beram.db` (or `backend/beram.db` locally).
- On first startup with an existing `backend/reports.json`, reports and their local report images are imported once into the database.

Media API currently exposed:

- `POST /media` — multipart upload (`file`, optional `kind=image|video|frame`, `source`, `scan_session_id`, `sequence_number`); uploads bytes to Supabase Storage (`frames/`, `images/`, `videos/`) and stores metadata in `media_assets`, returning a `/media/<id>` URL.
- `GET /media/<id>` — redirects to a short-lived Supabase signed URL (or serves local DB blob fallback).
- `GET /static/reports/<file>` — redirects to a signed Supabase URL for report JPEGs, with DB/legacy file fallback.
- `GET /health` — includes `"model_backend":"onnx"`, `"database":"connected"`, `"device":"cpu"`, and `"storage":"supabase"` (or `"database"` when Supabase Storage is not configured).

Supabase Storage free tier note: keep the bucket private, auto-delete raw frames after processing, and avoid retaining full video streams to stay within the free storage/egress limits.

The `scan_sessions` and `processing_jobs` tables and repository functions are ready for the rear-camera streaming phase, where frames will be uploaded/queued and processed asynchronously instead of holding the camera stream inside one request.

## 2. Deploy the frontend on Vercel

Vercel's native Next.js builder is the recommended path and does not need Docker:

1. In Vercel, choose **Add New Project** and import the same repository.
2. Set **Root Directory** to `beram`.
3. Framework Preset: **Next.js** (default). Leave Build Command / Output Directory / Install Command empty.
   - `next.config.mjs` only enables `output: "standalone"` when `NEXT_STANDALONE=1` (used by `Dockerfile.vercel`), so Vercel's native build does not use standalone output.
4. Add these Environment Variables for **Production** (and Preview if desired):

   | Name | Value |
   |---|---|
   | `NEXT_PUBLIC_API_URL` | `https://<backend-domain>` |
   | `NEXT_PUBLIC_WS_URL` | `wss://<backend-domain>/ws` |
   | `NEXT_PUBLIC_DEFAULT_CONF` | `0.35` |
   | `PORT` | `3000` |

   - `NEXT_PUBLIC_*` values are inlined during the build, so update them and redeploy whenever the backend URL changes.
   - `PORT=3000` is required when using the Container preset with `Dockerfile.vercel`; it is harmless for the native Next.js preset.
5. Deploy, then verify:
   - `https://<vercel-domain>/` → dashboard loads without backend connection errors
   - `https://<vercel-domain>/scan` → camera/GPS page loads
   - Upload a test image or capture a scan; the report appears in the feed/map and via WebSocket.

**Container alternative:** if you specifically want Vercel Container Runtime, set Framework Preset to **Container** so Vercel builds `beram/Dockerfile.vercel`. That Dockerfile sets `NEXT_STANDALONE=1` before `next build` so the standalone server output is generated for the container.

If the backend domain changes, update `NEXT_PUBLIC_API_URL` and `NEXT_PUBLIC_WS_URL` in Vercel and redeploy (a rebuild is required for `NEXT_PUBLIC_*` changes).

## Local Docker smoke tests

Backend:

```bash
docker build -t beram-api .
docker run --rm -p 7860:7860 -v beram-data:/app/data beram-api
# check http://localhost:7860/health
```

Frontend:

```bash
cd beram
docker build -f Dockerfile.vercel \
  --build-arg NEXT_PUBLIC_API_URL=http://localhost:7860 \
  --build-arg NEXT_PUBLIC_WS_URL=ws://localhost:7860/ws \
  -t beram-web .
docker run --rm -p 3000:3000 beram-web
# check http://localhost:3000 and /scan
```

## Notes

- `requirements.txt` pins `opencv-python==4.11.0.86` (4.x) and `onnxruntime==1.32.0`. OpenCV 5.x removed `cv2.CascadeClassifier`/`cv2.data`, and installing `opencv-python-headless` alongside `opencv-python` corrupts the shared `cv2` package.
- Training and ONNX export dependencies (`ultralytics`, `onnx`, `onnxslim`) live in `requirements-training.txt` and are not needed on Render. Export `backend/models/best.onnx` at `imgsz=640` after retraining `best.pt`.
- `SQLAlchemy==2.0.36` + `psycopg[binary]==3.2.3` provide the database layer for both SQLite and PostgreSQL.
- `beram/.env.local` is excluded from Docker builds by `beram/.dockerignore`; production config comes from build args/environment variables.
- The backend CORS policy allows all origins and supports cross-origin WebSockets, so the Vercel frontend can call the Railway backend domain directly.
- Backend entrypoint still works locally and on Hugging Face Spaces: `PORT` defaults to `7860` (and `python -m backend` / local Uvicorn defaults to `8000`).
