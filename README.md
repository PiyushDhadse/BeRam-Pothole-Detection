# BeRAM Pothole Detector

BeRAM is a full-stack road-damage scanner that detects potholes and cracks, estimates severity, attaches GPS coordinates, stores reports, and broadcasts new detections to connected dashboards.

## Stack

| Area | Technology |
|---|---|
| Frontend | Next.js 16.5.3, React 19.3.1, Tailwind CSS 4.3.3, Leaflet 1.9.4 |
| API | Python 3.11, FastAPI 0.115.6, Uvicorn 0.34.0 |
| Inference | ONNX Runtime 1.32.0, YOLOv8-seg, OpenCV 4.11.0.86, NumPy 2.2.2 |
| Persistence | PostgreSQL in production or SQLite locally, SQLAlchemy 2.0.36 |
| Media | Supabase Storage with private `road-media` bucket; database/DB-blob fallback |
| Realtime | FastAPI WebSockets |

## Features

- Photo and video-frame road-damage detection
- Rear-camera/live webcam scanning
- Pothole and crack counts plus frame-level severity
- Optional GPS report creation and duplicate suppression
- Live dashboard with report feed, Leaflet map, and WebSocket updates
- Report image storage in Supabase Storage or local/database fallback storage
- ONNX Runtime serving without PyTorch/Ultralytics on the backend
- PostgreSQL support and automatic SQLite fallback

## Repository layout

```text
backend/
  main.py                 FastAPI routes and prediction/report workflow
  database.py             SQLAlchemy models, migrations, and repositories
  inference.py            ONNX preprocessing, NMS, and segmentation postprocessing
  storage.py              Supabase Storage client
  models/best.onnx        Deployed segmentation model
beram/
  src/app/                Dashboard and /scan routes
  src/components/         Map, feed, header, and upload UI
  src/hooks/              WebSocket/report state
  src/lib/                API and environment configuration
Dockerfile                Production backend image
DEPLOYMENT.md             Railway, Render, and Vercel instructions
requirements.txt          Backend runtime dependencies
requirements-training.txt Training/export dependencies
```

## Local development

### 1. Start the backend

Python 3.11 is recommended.

```powershell
python -m pip install -r requirements.txt
python -m uvicorn backend.main:app --reload --host 0.0.0.0 --port 8000
```

The backend uses SQLite when `DATABASE_URL` is unset. The local data directory is `backend/` unless `BERAM_DATA_DIR` is set.

- Health: `http://localhost:8000/health`
- API docs: `http://localhost:8000/docs`
- Reports: `http://localhost:8000/reports`

The model must exist at `backend/models/best.onnx`. The Docker build also verifies this file.

### 2. Start the frontend

```powershell
cd beram
npm ci
npm run dev
```

Open `http://localhost:3000`.

`NEXT_PUBLIC_API_URL` defaults to `http://localhost:8000` in local development. `NEXT_PUBLIC_WS_URL` is derived from the API URL unless explicitly set.

## API overview

| Method | Route | Purpose |
|---|---|---|
| `GET` | `/` | API status or legacy dashboard HTML if present |
| `GET` | `/health` | Model, database, storage, and inference status |
| `GET` | `/reports` | Saved GPS reports |
| `DELETE` | `/reports` | Clear reports and associated images |
| `POST` | `/predict` | Predict from a multipart image and optionally create a GPS report |
| `POST` | `/media` | Upload image, video, or frame media |
| `GET` | `/media/{media_id}` | Redirect/serve an uploaded media asset |
| `GET` | `/static/reports/{filename}` | Redirect/serve a report image |
| `WS` | `/ws` | Receive `new_report` and `reset` events |

Prediction responses include per-detection severity and polygon data plus frame summary fields:

```json
{
  "count": 2,
  "pothole_count": 1,
  "crack_count": 1,
  "total_damage_count": 2,
  "frame_severity": "moderate",
  "report_created": true,
  "duplicate_skipped": false
}
```

Optional `live_scan=true` on `POST /predict` keeps the response identical but skips annotated JPEG/base64 encoding on live hot-tick frames with no detections. Detections with GPS still create/deduplicate reports and broadcast `new_report` over `/ws`; omitting the flag preserves the original full response behavior.

## Configuration

Copy `.env.example` and configure production services as needed.

Key variables:

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL URL; unset for SQLite |
| `SUPABASE_URL` | Supabase project URL |
| `SUPABASE_SERVICE_ROLE_KEY` | Backend-only Storage service key |
| `SUPABASE_STORAGE_BUCKET` | Private media bucket; default `road-media` |
| `BERAM_DATA_DIR` | SQLite and local-cache directory |
| `MAX_UPLOAD_BYTES` | Maximum uploaded image bytes |
| `MAX_IMAGE_PIXELS` | Maximum decoded image dimensions |
| `DUPLICATE_DISTANCE_M` | Duplicate GPS distance threshold |
| `DUPLICATE_WINDOW_S` | Duplicate report time window |
| `BERAM_PRIVACY_BLUR` | Enable optional Haar-cascade privacy blur |
| `BERAM_ORT_THREADS` | ONNX Runtime CPU threads |
| `BERAM_CV_THREADS` | OpenCV CPU threads |
| `BERAM_DEVICE` | Set to `cuda:0` to prefer CUDA when available |
| `NEXT_PUBLIC_API_URL` | Frontend HTTP API base URL |
| `NEXT_PUBLIC_WS_URL` | Optional frontend WebSocket URL |
| `NEXT_PUBLIC_DEFAULT_CONF` | Frontend default confidence threshold |

See [DEPLOYMENT.md](DEPLOYMENT.md) for deployment and service configuration.