---
title: Project File Index
type: file-index
tags:
  - beram
  - source-map
---

# Project File Index

The copied tree is located at `Project Files/BeRAM Pothole Detector/`.

## Root

| Path | Responsibility |
|---|---|
| `README.md` | Project overview, local setup, API summary, and configuration. |
| [requirements.txt](<Project Files/BeRAM Pothole Detector/requirements.txt>) | Pinned Python runtime dependencies. |
| [Dockerfile](<Project Files/BeRAM Pothole Detector/Dockerfile>) | API container build/run definition. |
| [DEPLOYMENT.md](<Project Files/BeRAM Pothole Detector/DEPLOYMENT.md>) | Railway, Render, Vercel, database, and Storage deployment guidance. |
| [.gitignore](<Project Files/BeRAM Pothole Detector/.gitignore>) | Python, ML/data, mobile, editor, and generated report-data ignore rules. |
| [test_road.jpg](<Project Files/BeRAM Pothole Detector/test_road.jpg>) | Sample road image. |
| `.venv/` | Captured local Python virtual environment (ignored/generated). |
| `.git/` | Intentionally not copied. |

## Backend

| Path | Responsibility |
|---|---|
| `backend/__init__.py`, `backend/__main__.py` | Python package/entry-point files present in the copied working tree. |
| [backend/main.py](<Project Files/BeRAM Pothole Detector/backend/main.py>) | FastAPI routes, model startup/inference, validation, annotation, report persistence, duplicate detection, and WebSocket broadcast. |
| `backend/__pycache__/` | Captured Python bytecode cache. |
| [beram/backend/main.py](<Project Files/BeRAM Pothole Detector/beram/backend/main.py>), `beram/backend/__init__.py`, `__main__.py` | Compatibility package and Uvicorn entry point for launching the root API from the web-client directory; `main.py` re-exports the root app. |
| [backend/models/best.onnx](<Project Files/BeRAM Pothole Detector/backend/models/best.onnx>) | ONNX Runtime inference model. |
| [backend/models/best.pt](<Project Files/BeRAM Pothole Detector/backend/models/best.pt>) | Optional PyTorch/training source weights. |
| [backend/inference.py](<Project Files/BeRAM Pothole Detector/backend/inference.py>) | ONNX preprocessing and segmentation postprocessing. |
| [backend/database.py](<Project Files/BeRAM Pothole Detector/backend/database.py>) | SQLAlchemy models, migrations, and report/media repositories. |
| [backend/storage.py](<Project Files/BeRAM Pothole Detector/backend/storage.py>) | Supabase Storage client. |
| `backend/ml_training/` | Confusion matrix, training results, and validation prediction visual. |
| `backend/static/` | Legacy static/report-image serving root. |
| `backend/beram.db` | Default local SQLite database, if enabled and `BERAM_DATA_DIR` is unset. |
| `backend/dashboard/index.html` | Tracked in repository history but deleted in the current worktree; not present in the snapshot. |
| `backend/mobile/` | No files were present during the inventory. |

## Web client (`beram/`)

| Path | Responsibility |
|---|---|
| `package.json`, `package-lock.json` | Next.js scripts and locked npm dependencies. |
| [README.md](<Project Files/BeRAM Pothole Detector/beram/README.md>) | Web-client pages, scripts, and environment variables. |
| `AGENTS.md` | Project-specific guidance for coding agents. |
| `eslint.config.mjs`, `jsconfig.json`, `next.config.mjs` | Lint, JavaScript project/alias, and Next.js configuration. |
| [.env.local](<Project Files/BeRAM Pothole Detector/beram/.env.local>) | Local frontend environment configuration; copied, but values are not documented here. |
| `node_modules/`, `.next/` | Captured installed packages and generated build output. |
| `src/app/layout.js` | Root layout, fonts, viewport, metadata, and global styles. |
| `src/app/page.js` | Dashboard route entry. |
| `src/app/scan/page.js` | Photo/video/camera scanner and phone-pairing flow. |
| `src/app/globals.css`, `src/app/favicon.ico` | Global CSS and app favicon. |
| `src/components/DashboardClient.js` | Dashboard composition and report-selection state. |
| `src/components/Header.js` | Dashboard title, connection state, counts, scan link, and clear action. |
| `src/components/ReportsFeed.js` | Recent report list. |
| `src/components/RoadMap.js` | Leaflet map, layers, markers, route segments, and popups. |
| `src/components/UploadTester.js` | Single-image prediction form. |
| `src/hooks/useRoadReports.js` | Initial report loading and WebSocket/reconnect state. |
| `src/lib/api.js` | HTTP API methods and client-facing error handling. |
| `src/lib/config.js` | API/WebSocket config, map center, severity styles, and image URL handling. |
| `src/types/detection.js` | JSDoc types for API and WebSocket data. |
| `backend/__init__.py`, `backend/__main__.py`, `backend/main.py` | Frontend-directory compatibility shims for root backend commands. |
| `public/file.svg`, `globe.svg`, `next.svg`, `vercel.svg`, `window.svg` | Default Next.js starter SVG assets. |
| `src/` | Application sources. |

## Worktree state at snapshot

The snapshot includes the current working tree, including untracked project files. It does not include Git history or the Obsidian vault itself. The tagged reference `Header.tsx` did not match the actual source filename `Header.js`.

See [[Snapshot Notes]] for copy scope and [[Web Frontend]] / [[Backend API]] for behavior.
