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
    files["reports.json + annotated JPEGs"]
    ws["WebSocket /ws"]
    map["Leaflet map + report feed"]
    scanner -->|"multipart POST /predict"| api
    api --> vision
    vision -->|"detections + preview"| scanner
    api -->|"GPS report persistence"| files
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
4. Haar cascades blur detected faces and license plates on a copy used for the rendered annotation. YOLO runs on the original decoded image; therefore this redaction applies to the returned/stored annotation, not to the model input.
5. Each usable model result is converted into a class, confidence, bounding box, normalized segmentation polygon, mask-area percentage, and severity. An annotated JPEG is returned as base64.
6. If at least one detection and valid GPS coordinates are present, the highest-severity detection becomes the primary report. A same-class report within the configured distance/time window is skipped; otherwise an ID, JSON entry, and annotated JPEG are saved.
7. The API broadcasts `new_report` after a successful save. Dashboard clients also load the current report list with `GET /reports`; WebSocket messages update the feed and map without a manual refresh.
8. Clearing reports calls `DELETE /reports`, writes an empty report list, attempts to remove stored report JPEGs, and broadcasts `reset`. Image deletion failures are logged and do not change the cleared-list response.

## Persistence and concurrency

- `backend/reports.json` stores report objects.
- `backend/static/reports/<id>.jpg` stores report images, served below `/static`.
- The report JSON is replaced atomically from a temporary file. A process-local lock protects report reads/writes; a separate lock serializes model prediction.
- Report loading sanitizes legacy or malformed entries into the expected basic report shape before returning them.
- This is single-process local persistence. There is no database migration, cross-process coordination, or automatic image-retention policy in the inspected implementation.

## Realtime protocol

- URL: `ws(s)://<backend-host>/ws`.
- Server-to-client event shapes: `{"event":"new_report","report":...}` and `{"event":"reset"}`.
- The client reconnects after a closed socket with a two-second delay and deduplicates incoming report IDs.

Key implementations: [scanner page](<Project Files/BeRAM Pothole Detector/beram/src/app/scan/page.js>), [API client](<Project Files/BeRAM Pothole Detector/beram/src/lib/api.js>), [backend](<Project Files/BeRAM Pothole Detector/backend/main.py>).

See [[Backend API]] for exact payload fields and [[Web Frontend]] for page behavior.
