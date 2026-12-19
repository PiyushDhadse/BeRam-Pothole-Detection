---
title: System Architecture
type: architecture
tags:
  - beram
  - architecture
  - data-flow
---

# System Architecture

## Components

```mermaid
flowchart LR
    scanner["Next.js scanner /scan"]
    dashboard["Next.js dashboard /"]
    api["FastAPI service"]
    vision["OpenCV decode + YOLO segmentation"]
    data["PostgreSQL / SQLite"]
    media["Supabase Storage / DB blobs"]
    ws["WebSocket /ws"]
    map["Leaflet map + report feed"]
    scanner -->|"multipart POST /predict"| api
    api --> vision
    vision -->|"detections + preview"| scanner
    api -->|"GPS report persistence"| data
    api -->|"report and media objects"| media
    api -->|"new_report / reset"| ws
    dashboard -->|"GET /reports"| api
    dashboard -->|"connect /ws"| ws
    ws --> map
    dashboard --> map
```

## End-to-end request lifecycle

1. The scanner obtains an image from an upload, a video frame, or a camera frame. GPS is optional and is attached only when a current coordinate pair is available.
2. The browser sends `file`, `conf`, and (when available) `latitude`, `longitude`, and `timestamp` as multipart form data to `POST /predict`.
3. FastAPI validates the confidence, paired coordinates, upload byte limit, image decode, and pixel limit. The file is decoded to a BGR image with OpenCV.
4. ONNX Runtime runs segmentation on a 640x640 letterboxed copy of the original decoded image. The privacy blur cascade is disabled by default and, when enabled, only affects the rendered/stored annotation.
5. Each usable model result is converted into a class, confidence, original-pixel bounding box, original-pixel segmentation polygon, mask-area percentage, and severity. The response also includes pothole/crack counts and frame-level severity.
6. If at least one detection and valid GPS coordinates are present, the highest-severity detection becomes the primary report. A same-class report within the configured distance/time window is skipped; otherwise an SQL report and annotated JPEG/media asset are saved.
7. The API broadcasts `new_report` after a successful save. Dashboard clients also load the current report list with `GET /reports`; WebSocket messages update the feed and map without a manual refresh.
8. Clearing reports calls `DELETE /reports`, removes reports/media references and associated images, and broadcasts `reset`. Storage deletion failures are logged and do not change the cleared-list response.

## Persistence and concurrency

- `reports` stores GPS report records; `media_assets` stores image/video/frame metadata and blob or storage references.
- PostgreSQL is used when `DATABASE_URL` is set. Otherwise SQLite is stored below `BERAM_DATA_DIR` or `backend/beram.db`.
- Supabase Storage holds private media objects when configured. Database blob columns and legacy local files provide fallbacks.
- SQLAlchemy session operations protect database writes; a process-local lock also serializes ONNX predictions and report creation.

## Realtime protocol

- URL: `ws(s)://<backend-host>/ws`.
- Server-to-client event shapes: `{"event":"new_report","report":...}` and `{"event":"reset"}`.
- The client reconnects after a closed socket with a two-second delay and deduplicates incoming report IDs.

Key implementations: [scanner page](<Project Files/BeRAM Pothole Detector/beram/src/app/scan/page.js>), [API client](<Project Files/BeRAM Pothole Detector/beram/src/lib/api.js>), [backend](<Project Files/BeRAM Pothole Detector/backend/main.py>).

See [[Backend API]] for exact payload fields and [[Web Frontend]] for page behavior.
