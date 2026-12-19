# Deploying BeRAM

Architecture:

- **Backend (FastAPI + YOLO):** Railway, built from the root `Dockerfile` (port from Railway's injected `PORT`).
- **Frontend (Next.js):** Vercel Container Runtime, built from `beram/Dockerfile.vercel` (port `3000`).
- **Persistent data:** Railway volume mounted at `/app/data` (`BERAM_DATA_DIR=/app/data`), storing `reports.json` and `static/reports/*.jpg`.

## 1. Deploy the backend on Railway

1. Push the repository to GitHub.
2. In Railway, choose **New Project → Deploy from GitHub repo** and select this repository.
   - Railway automatically detects the root `Dockerfile` (must keep the capital `D`).
3. Open the service **Settings → Networking → Generate Domain**.
   - Do not hardcode port `7860`; Railway injects `PORT` and the container listens on it.
   - Copy the generated `https://...up.railway.app` domain.
4. Add a volume so reports survive restarts/redeploys:
   - **Settings → Volumes → Add Volume**
   - Mount path: `/app/data`
   - `BERAM_DATA_DIR=/app/data` is already set in the Dockerfile.
5. Configure healthcheck:
   - **Settings → Deploy → Healthcheck Path:** `/health`
   - Optional service variables: `LOG_LEVEL=INFO`, `MAX_UPLOAD_BYTES`, `MAX_IMAGE_PIXELS`, `DUPLICATE_DISTANCE_M`, `DUPLICATE_WINDOW_S`.
6. Deploy and verify:
   - `https://<railway-domain>/health` → `{"status":"ok","model_loaded":true}`
   - `https://<railway-domain>/docs` → FastAPI docs
   - `https://<railway-domain>/reports` → `{"reports":[...]}`

> Keep the backend at **1 replica/instance**. Reports are stored in a JSON file and WebSocket broadcasts are in-memory; multiple replicas would not share state.

### Render alternative

The same root `Dockerfile` also works on Render:

- Create a **Web Service** from the repo with Runtime **Docker**, Dockerfile Path `Dockerfile`.
- Health Check Path: `/health`.
- Do not set a fixed port; Render injects `PORT` and the container listens on it.
- Add a Render Disk mounted at `/app/data` if reports/images must survive redeploys.
- If the build previously installed a broken OpenCV, trigger **Clear build cache & deploy** after pulling the updated `requirements.txt`.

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

- `requirements.txt` pins `opencv-python==4.11.0.86` (4.x). OpenCV 5.x removed `cv2.CascadeClassifier`/`cv2.data`, and installing `opencv-python-headless` alongside ultralytics' required `opencv-python` corrupts the shared `cv2` package.
- `beram/.env.local` is excluded from Docker builds by `beram/.dockerignore`; production config comes from build args/environment variables.
- The backend CORS policy allows all origins and supports cross-origin WebSockets, so the Vercel frontend can call the Railway backend domain directly.
- Backend entrypoint still works locally and on Hugging Face Spaces: `PORT` defaults to `7860` (and `python -m backend` / local Uvicorn defaults to `8000`).
