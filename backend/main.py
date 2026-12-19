import base64
import json
import logging
import math
import os
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

import cv2
import numpy as np
from fastapi import FastAPI, File, Form, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from ultralytics import YOLO

logger = logging.getLogger("beram.backend")
if not logger.handlers:
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

BASE_DIR = Path(__file__).resolve().parent
MODEL_PATH = BASE_DIR / "models" / "best.pt"
_DATA_DIR_ENV = os.environ.get("BERAM_DATA_DIR", "").strip()
DATA_DIR = Path(_DATA_DIR_ENV).expanduser() if _DATA_DIR_ENV else BASE_DIR
STATIC_DIR = DATA_DIR / "static"
REPORTS_DIR = STATIC_DIR / "reports"
REPORTS_DB = DATA_DIR / "reports.json"
DASHBOARD_HTML = BASE_DIR.parent / "dashboard" / "index.html"

MAX_UPLOAD_BYTES = int(os.environ.get("MAX_UPLOAD_BYTES", str(25 * 1024 * 1024)))
MAX_IMAGE_PIXELS = int(os.environ.get("MAX_IMAGE_PIXELS", str(40_000_000)))
DUPLICATE_DISTANCE_M = float(os.environ.get("DUPLICATE_DISTANCE_M", "10.0"))
DUPLICATE_WINDOW_S = float(os.environ.get("DUPLICATE_WINDOW_S", "30.0"))

STATIC_DIR.mkdir(parents=True, exist_ok=True)
REPORTS_DIR.mkdir(parents=True, exist_ok=True)
REPORT_LOCK = threading.Lock()
MODEL_LOCK = threading.Lock()

app = FastAPI(title="BeRAM Pothole & Crack Detection API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(_request, exc: RequestValidationError):
    errors = exc.errors()
    if errors:
        first = errors[0]
        location = ".".join(
            str(part)
            for part in first.get("loc", [])
            if part not in ("body", "query", "path")
        )
        message = str(first.get("msg") or "Invalid request")
        error_text = f"{location}: {message}" if location else message
    else:
        error_text = "Invalid request"
    return JSONResponse(status_code=422, content={"error": error_text})

if not MODEL_PATH.is_file():
    raise FileNotFoundError(f"YOLO model weights not found at {MODEL_PATH}")

# Load trained YOLOv8s-seg model
model = YOLO(str(MODEL_PATH))

# Built-in OpenCV Haar cascades for face & license plate privacy blurring.
# OpenCV 5.x wheels no longer ship CascadeClassifier/cv2.data, so degrade
# gracefully (with a warning) instead of crashing the whole API at startup.
def _load_cascade(filename: str):
    classifier_cls = getattr(cv2, "CascadeClassifier", None)
    haarcascades = getattr(getattr(cv2, "data", None), "haarcascades", None)
    if classifier_cls is None or not haarcascades:
        logger.warning(
            "Installed OpenCV %s lacks Haar cascade support; privacy blur is disabled",
            getattr(cv2, "__version__", "unknown"),
        )
        return None
    try:
        return classifier_cls(os.path.join(haarcascades, filename))
    except Exception as exc:
        logger.warning("Could not load Haar cascade %s: %s", filename, exc)
        return None


face_cascade = _load_cascade("haarcascade_frontalface_default.xml")
plate_cascade = _load_cascade("haarcascade_russian_plate_number.xml")


class ImageInputError(ValueError):
    """Raised when the uploaded image or parameters cannot be processed."""


class ConnectionManager:
    def __init__(self):
        self.active_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def broadcast(self, message: dict):
        dead = []
        for connection in list(self.active_connections):
            try:
                await connection.send_json(message)
            except Exception:
                dead.append(connection)
        for conn in dead:
            self.disconnect(conn)


manager = ConnectionManager()


VALID_SEVERITIES = ("minor", "moderate", "severe")


def _as_finite_float(value, default=None):
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return default
    return parsed if math.isfinite(parsed) else default


def _sanitize_reports(raw) -> list:
    if not isinstance(raw, list):
        return []
    cleaned = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            continue
        lat = _as_finite_float(item.get("latitude"))
        lon = _as_finite_float(item.get("longitude"))
        if lat is None or lon is None:
            continue
        if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
            continue

        entry = dict(item)
        entry["latitude"] = lat
        entry["longitude"] = lon

        report_type = entry.get("type")
        report_type = (
            report_type.strip().lower()
            if isinstance(report_type, str) and report_type.strip()
            else "unknown"
        )
        entry["type"] = report_type

        severity = entry.get("severity")
        severity = severity.strip().lower() if isinstance(severity, str) else ""
        entry["severity"] = severity if severity in VALID_SEVERITIES else "minor"

        confidence = _as_finite_float(entry.get("confidence"), 0.0)
        entry["confidence"] = max(0.0, min(1.0, confidence))

        report_id = entry.get("id")
        report_id = str(report_id).strip() if report_id is not None else ""
        entry["id"] = report_id or f"legacy-{index + 1}"

        timestamp = entry.get("timestamp")
        if not isinstance(timestamp, str) or not timestamp.strip():
            entry["timestamp"] = datetime.now(timezone.utc).isoformat()
        else:
            entry["timestamp"] = timestamp.strip()

        epoch = _as_finite_float(entry.get("epoch"), 0.0)
        entry["epoch"] = epoch

        count = _as_finite_float(entry.get("detections_count"), 1.0)
        entry["detections_count"] = max(0, int(count))

        image_url = entry.get("image_url")
        entry["image_url"] = image_url.strip() if isinstance(image_url, str) else ""

        cleaned.append(entry)
    return cleaned


def load_reports() -> list:
    if not REPORTS_DB.exists():
        return []
    try:
        return _sanitize_reports(json.loads(REPORTS_DB.read_text(encoding="utf-8")))
    except Exception as exc:
        logger.warning("Could not read reports database %s: %s", REPORTS_DB, exc)
        return []


def save_reports(reports: list):
    tmp_path = REPORTS_DB.with_name(
        f"{REPORTS_DB.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    )
    try:
        tmp_path.write_text(json.dumps(reports, indent=2), encoding="utf-8")
        os.replace(tmp_path, REPORTS_DB)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = (
        math.sin(dphi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    )
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def is_duplicate_report(
    reports: list,
    det_type: str,
    lat: float,
    lon: float,
    now_ts: float,
    dist_thresh_m: float = DUPLICATE_DISTANCE_M,
    time_thresh_s: float = DUPLICATE_WINDOW_S,
) -> bool:
    for rep in reversed(reports[-50:]):
        if rep.get("type") != det_type:
            continue
        try:
            rep_ts = float(rep.get("epoch", 0))
        except (TypeError, ValueError):
            continue
        if abs(now_ts - rep_ts) <= time_thresh_s:
            dist = haversine_meters(lat, lon, rep["latitude"], rep["longitude"])
            if dist <= dist_thresh_m:
                return True
    return False


def classify_severity(mask_area_ratio: float) -> str:
    # Ratio of segmentation mask pixels to total image pixels
    if mask_area_ratio < 0.015:
        return "minor"
    elif mask_area_ratio < 0.05:
        return "moderate"
    return "severe"


def blur_sensitive_regions(img: np.ndarray) -> np.ndarray:
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    for cascade in (face_cascade, plate_cascade):
        if cascade is None or cascade.empty():
            continue
        try:
            boxes = cascade.detectMultiScale(
                gray, scaleFactor=1.1, minNeighbors=4, minSize=(24, 24)
            )
        except cv2.error:
            continue
        for (x, y, w, h) in boxes:
            roi = img[y:y + h, x:x + w]
            if roi.size > 0:
                try:
                    img[y:y + h, x:x + w] = cv2.GaussianBlur(roi, (51, 51), 30)
                except cv2.error:
                    continue
    return img


def normalize_timestamp(value: Optional[str]) -> str:
    if value:
        text = value.strip()
        if text:
            try:
                parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                return parsed.astimezone(timezone.utc).isoformat()
            except ValueError:
                try:
                    return datetime.fromtimestamp(
                        float(text), tz=timezone.utc
                    ).isoformat()
                except (ValueError, OverflowError, OSError):
                    pass
    return datetime.now(timezone.utc).isoformat()


def _resolve_class_label(cls_id: int) -> str:
    names = getattr(model, "names", None)
    if isinstance(names, dict):
        label = names.get(cls_id, str(cls_id))
    elif isinstance(names, (list, tuple)) and 0 <= cls_id < len(names):
        label = names[cls_id]
    else:
        label = str(cls_id)
    label = str(label).strip().lower()
    return label or str(cls_id)


def _process_prediction(raw_bytes: bytes, conf: float) -> dict:
    np_arr = np.frombuffer(raw_bytes, np.uint8)
    try:
        img = cv2.imdecode(np_arr, cv2.IMREAD_COLOR)
    except cv2.error as exc:
        raise ImageInputError("Invalid image file") from exc

    if img is None or img.size == 0:
        raise ImageInputError("Invalid image file")

    h, w = img.shape[:2]
    if h <= 0 or w <= 0:
        raise ImageInputError("Invalid image dimensions")
    if h * w > MAX_IMAGE_PIXELS:
        raise ImageInputError(
            f"Image is too large (max {MAX_IMAGE_PIXELS:,} pixels)"
        )

    total_pixels = float(h * w)

    # Privacy bonus: blur faces & number plates before annotation/storage
    try:
        annotated = blur_sensitive_regions(img.copy())
    except cv2.error as exc:
        raise ImageInputError("Unable to process image privacy regions") from exc
    overlay = annotated.copy()

    with MODEL_LOCK:
        try:
            results = model.predict(img, conf=conf, verbose=False)
        except Exception as exc:
            logger.exception("Model prediction failed")
            raise RuntimeError("Model prediction failed") from exc

    detections = []

    if results and len(results) > 0:
        res = results[0]
        boxes = getattr(res, "boxes", None)
        masks = getattr(res, "masks", None)
        mask_xy = getattr(masks, "xy", None) if masks is not None else None

        if boxes is not None and len(boxes) > 0:
            for i in range(len(boxes)):
                try:
                    cls_id = int(boxes.cls[i].item())
                    label = _resolve_class_label(cls_id)
                    score = round(float(boxes.conf[i].item()), 4)
                    coords = boxes.xyxy[i].tolist()
                    if len(coords) < 4:
                        continue
                    raw_x1, raw_y1, raw_x2, raw_y2 = [float(v) for v in coords[:4]]
                    if not all(math.isfinite(v) for v in (raw_x1, raw_y1, raw_x2, raw_y2)):
                        continue
                    x1 = min(max(raw_x1, 0.0), float(w))
                    x2 = min(max(raw_x2, 0.0), float(w))
                    y1 = min(max(raw_y1, 0.0), float(h))
                    y2 = min(max(raw_y2, 0.0), float(h))
                    if x2 <= x1 or y2 <= y1:
                        continue
                    x1, y1, x2, y2 = [round(v, 1) for v in (x1, y1, x2, y2)]

                    mask_pixels = 0.0
                    polygon_pts = []
                    color = (0, 69, 255) if label == "pothole" else (0, 215, 255)

                    if mask_xy is not None and i < len(mask_xy):
                        pts = np.asarray(mask_xy[i], dtype=np.int32)
                        if pts.ndim == 2 and len(pts) >= 3:
                            mask_pixels = float(cv2.contourArea(pts))
                            polygon_pts = [
                                [
                                    round(min(max(float(p[0]) / w, 0.0), 1.0), 4),
                                    round(min(max(float(p[1]) / h, 0.0), 1.0), 4),
                                ]
                                for p in pts
                            ]
                            pts_poly = pts.reshape(-1, 1, 2)
                            cv2.fillPoly(overlay, [pts_poly], color)
                            cv2.polylines(
                                annotated,
                                [pts_poly],
                                isClosed=True,
                                color=color,
                                thickness=2,
                            )

                    if mask_pixels <= 0.0:
                        mask_pixels = max(1.0, (x2 - x1) * (y2 - y1) * 0.6)

                    area_ratio = max(0.0, min(1.0, mask_pixels / total_pixels))
                    sev = classify_severity(area_ratio)

                    cv2.rectangle(
                        annotated, (int(x1), int(y1)), (int(x2), int(y2)), color, 2
                    )
                    tag = f"{label} {score:.2f} [{sev}]"
                    cv2.putText(
                        annotated,
                        tag,
                        (int(x1), max(20, int(y1) - 8)),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.55,
                        color,
                        2,
                    )

                    detections.append(
                        {
                            "class": label,
                            "confidence": score,
                            "severity": sev,
                            "mask_area_pct": round(area_ratio * 100, 2),
                            "bbox": [x1, y1, x2, y2],
                            "polygon": polygon_pts,
                        }
                    )
                except Exception:
                    logger.exception(
                        "Skipping malformed detection %s in prediction result", i
                    )
                    continue

    cv2.addWeighted(overlay, 0.38, annotated, 0.62, 0, annotated)

    try:
        ok, buf = cv2.imencode(
            ".jpg", annotated, [cv2.IMWRITE_JPEG_QUALITY, 85]
        )
    except cv2.error as exc:
        raise RuntimeError("Failed to encode annotated image") from exc
    if not ok:
        raise RuntimeError("Failed to encode annotated image")

    jpeg_bytes = buf.tobytes()
    annotated_b64 = base64.b64encode(jpeg_bytes).decode("utf-8")

    return {
        "detections": detections,
        "jpeg_bytes": jpeg_bytes,
        "annotated_b64": annotated_b64,
    }


@app.get("/")
async def serve_dashboard():
    if DASHBOARD_HTML.exists():
        return FileResponse(str(DASHBOARD_HTML))
    return JSONResponse(
        {
            "status": "running",
            "message": "BeRAM API is running",
            "health": "/health",
            "docs": "/docs",
        }
    )


@app.get("/health")
async def health():
    return {"status": "ok", "model_loaded": MODEL_PATH.exists()}


@app.get("/reports")
async def get_reports():
    with REPORT_LOCK:
        reports = load_reports()
    return {"reports": reports}


@app.delete("/reports")
async def clear_reports():
    with REPORT_LOCK:
        save_reports([])
        for entry in REPORTS_DIR.iterdir():
            if not entry.is_file():
                continue
            try:
                entry.unlink()
            except OSError as exc:
                logger.warning("Could not remove report image %s: %s", entry, exc)

    await manager.broadcast({"event": "reset"})
    return {"status": "cleared"}


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    try:
        await manager.connect(websocket)
    except Exception:
        return
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)
    except Exception:
        manager.disconnect(websocket)


@app.post("/predict")
async def predict(
    file: UploadFile = File(...),
    latitude: Optional[float] = Form(None),
    longitude: Optional[float] = Form(None),
    timestamp: Optional[str] = Form(None),
    conf: float = Form(0.35),
):
    if not math.isfinite(conf) or conf <= 0.0 or conf > 1.0:
        return JSONResponse(
            status_code=400,
            content={"error": "Confidence must be greater than 0 and at most 1"},
        )

    if (latitude is None) != (longitude is None):
        return JSONResponse(
            status_code=400,
            content={"error": "Provide both latitude and longitude, or neither"},
        )

    if latitude is not None:
        if not math.isfinite(latitude) or not (-90.0 <= latitude <= 90.0):
            return JSONResponse(
                status_code=400,
                content={"error": "Latitude must be between -90 and 90"},
            )
        if not math.isfinite(longitude) or not (-180.0 <= longitude <= 180.0):
            return JSONResponse(
                status_code=400,
                content={"error": "Longitude must be between -180 and 180"},
            )

    try:
        raw_bytes = await file.read(MAX_UPLOAD_BYTES + 1)
    except Exception:
        logger.exception("Could not read uploaded file")
        return JSONResponse(
            status_code=400, content={"error": "Could not read uploaded file"}
        )
    finally:
        try:
            await file.close()
        except Exception:
            pass

    if not raw_bytes:
        return JSONResponse(status_code=400, content={"error": "Empty image file"})
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        return JSONResponse(
            status_code=413,
            content={
                "error": f"Image file too large (max {MAX_UPLOAD_BYTES // (1024 * 1024)} MB)"
            },
        )

    try:
        processed = await run_in_threadpool(_process_prediction, raw_bytes, conf)
    except ImageInputError as exc:
        return JSONResponse(status_code=400, content={"error": str(exc)})
    except RuntimeError as exc:
        return JSONResponse(status_code=500, content={"error": str(exc)})
    except Exception:
        logger.exception("Unexpected error while processing prediction")
        return JSONResponse(
            status_code=500,
            content={"error": "Unexpected server error while processing image"},
        )

    detections = processed["detections"]
    jpeg_bytes = processed["jpeg_bytes"]
    annotated_b64 = processed["annotated_b64"]

    report_created = False
    duplicate_skipped = False
    saved_report = None

    # Save and broadcast GPS report if detections exist and valid coordinates were sent
    if detections and latitude is not None and longitude is not None:
        primary = max(
            detections,
            key=lambda d: (severity_rank_value(d["severity"]), d["confidence"]),
        )
        iso_time = normalize_timestamp(timestamp)

        with REPORT_LOCK:
            now_epoch = time.time()
            reports = load_reports()

            if is_duplicate_report(
                reports,
                primary["class"],
                latitude,
                longitude,
                now_epoch,
            ):
                duplicate_skipped = True
            else:
                existing_ids = {rep.get("id") for rep in reports if isinstance(rep, dict)}
                report_id = uuid.uuid4().hex[:8]
                while (
                    report_id in existing_ids
                    or (REPORTS_DIR / f"{report_id}.jpg").exists()
                ):
                    report_id = uuid.uuid4().hex[:8]
                img_filename = f"{report_id}.jpg"
                image_path = REPORTS_DIR / img_filename
                try:
                    image_path.write_bytes(jpeg_bytes)
                    saved_report = {
                        "id": report_id,
                        "type": primary["class"],
                        "severity": primary["severity"],
                        "confidence": primary["confidence"],
                        "detections_count": len(detections),
                        "latitude": round(latitude, 6),
                        "longitude": round(longitude, 6),
                        "timestamp": iso_time,
                        "epoch": now_epoch,
                        "image_url": f"/static/reports/{img_filename}",
                    }
                    reports.append(saved_report)
                    save_reports(reports)
                    report_created = True
                except Exception:
                    logger.exception("Failed to persist report %s", report_id)
                    saved_report = None
                    report_created = False
                    if image_path.exists():
                        try:
                            image_path.unlink()
                        except OSError:
                            pass
                    return JSONResponse(
                        status_code=500,
                        content={"error": "Failed to save detection report"},
                    )

    if report_created and saved_report:
        await manager.broadcast({"event": "new_report", "report": saved_report})

    return {
        "detections": detections,
        "count": len(detections),
        "report_created": report_created,
        "duplicate_skipped": duplicate_skipped,
        "report": saved_report,
        "annotated_image_base64": annotated_b64,
    }


def severity_rank_value(severity: str) -> int:
    return {"minor": 1, "moderate": 2, "severe": 3}.get(severity, 0)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        app,
        host=os.environ.get("HOST", "0.0.0.0"),
        port=int(os.environ.get("PORT", "8000")),
    )
