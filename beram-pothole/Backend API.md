---
title: Backend API
type: api-reference
tags:
  - beram
  - fastapi
  - api
---

# Backend API

Implementation: [backend/main.py](<Project Files/BeRAM Pothole Detector/backend/main.py>).

## Routes

| Route | Behavior |
|---|---|
| `GET /` | Serves `backend/dashboard/index.html` when present; otherwise returns a JSON service-status response with health/docs paths. |
| `GET /health` | Returns `status` and whether the model-weight path exists. |
| `GET /reports` | Returns `{"reports":[...]}` from SQLAlchemy-backed persistence. |
| `DELETE /reports` | Clears database reports and media, removes stored report images, and broadcasts `reset`. |
| `POST /predict` | Accepts multipart image input, runs segmentation, returns detections and annotated-image data, and optionally persists a GPS report. |
| `WS /ws` | Accepts clients and broadcasts report/reset events. |
| `POST /media` | Uploads image, video, or frame metadata and bytes. |
| `GET /media/{id}` | Redirects/streams a media asset. |
| `/static/reports/...` | Resolves report images through Supabase, DB blobs, or legacy disk files. |

Interactive API documentation is exposed by FastAPI at `/docs` when the service is running.
Request validation errors are formatted as `{"error":"..."}` with HTTP 422.

## Prediction request

`POST /predict` accepts these multipart fields:

| Field | Required | Meaning |
|---|---:|---|
| `file` | Yes | Image file bytes. |
| `conf` | No | YOLO confidence threshold; default `0.35`, allowed range `(0, 1]`. |
| `latitude` | No | GPS latitude in `[-90, 90]`; must be provided with longitude. |
| `longitude` | No | GPS longitude in `[-180, 180]`; must be provided with latitude. |
| `timestamp` | No | ISO-8601 timestamp or numeric epoch; normalized to UTC, with current UTC time as fallback. |

Default limits are 25 MiB per uploaded file and 40,000,000 decoded pixels. They are configurable with `MAX_UPLOAD_BYTES` and `MAX_IMAGE_PIXELS`. Invalid/empty images and invalid request parameters produce 4xx responses; unexpected inference/persistence failures produce a 5xx response.

## Success payload

```json
{
  "detections": [
    {
      "class": "pothole",
      "confidence": 0.91,
      "severity": "moderate",
      "mask_area_pct": 2.4,
      "bbox": [10.0, 20.0, 100.0, 120.0],
      "polygon": []
    }
  ],
  "count": 1,
  "report_created": true,
  "duplicate_skipped": false,
  "report": {},
  "annotated_image_base64": "..."
}
```

`report` is null when no GPS report is created. Detection `bbox` and `polygon` values use original image-pixel coordinates.

## Report schema

Persisted/broadcast report fields include `id`, `type`, `severity`, `confidence`, `detections_count`, `pothole_count`, `crack_count`, `frame_severity`, `latitude`, `longitude`, `timestamp`, `epoch`, and `image_url`. The report uses the highest severity (then confidence) among the frame's detections as its primary class/severity.

Duplicate detection compares matching classes against at most the latest 50 reports. Defaults are within 10 metres and 30 seconds; `DUPLICATE_DISTANCE_M` and `DUPLICATE_WINDOW_S` override these thresholds.

Database rows are serialized into the report shape above. Legacy `reports.json` entries are imported once when a database is initialized. `DELETE /reports` clears SQL reports and removes associated media or local image artifacts.

## Operational behavior

- The segmentation model is initialized from `backend/models/best.onnx`; the application records model-unavailable status if ONNX loading fails.
- Image prediction runs in a worker thread and is protected by a process-local model lock.
- Report reads/writes use SQLAlchemy sessions and a process-local report lock.
- Current CORS middleware allows all origins and does not allow credentials.

See [[System Architecture]] for the request sequence and [[Operations and Configuration]] for startup.
