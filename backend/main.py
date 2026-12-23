import base64
import hashlib
import json
import logging
import math
import mimetypes
import os
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

import cv2
import numpy as np
from fastapi import (
    FastAPI,
    File,
    Form,
    HTTPException,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from backend.database import (
    check_database,
    clear_reports as clear_reports_db,
    create_media_asset,
    create_report_with_image,
    create_report_with_storage,
    database_backend,
    get_media_by_storage_key,
    get_media_payload,
    get_scan_session,
    init_db,
    list_reports,
    migrate_legacy_reports,
    report_id_exists,
)
from backend.storage import SupabaseStorageError, storage

logger = logging.getLogger("beram.backend")
if not logger.handlers:
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

BASE_DIR = Path(__file__).resolve().parent
MODEL_PATH = BASE_DIR / "models" / "best.pt"
MODEL_ONNX_PATH = BASE_DIR / "models" / "best.onnx"
_DATA_DIR_ENV = os.environ.get("BERAM_DATA_DIR", "").strip()
DATA_DIR = Path(_DATA_DIR_ENV).expanduser() if _DATA_DIR_ENV else BASE_DIR
STATIC_DIR = DATA_DIR / "static"
REPORTS_DIR = STATIC_DIR / "reports"
REPORTS_DB = DATA_DIR / "reports.json"
DASHBOARD_HTML = BASE_DIR.parent / "dashboard" / "index.html"

MAX_UPLOAD_BYTES = int(os.environ.get("MAX_UPLOAD_BYTES", str(25 * 1024 * 1024)))
MAX_IMAGE_PIXELS = int(os.environ.get("MAX_IMAGE_PIXELS", str(16_000_000)))
DUPLICATE_DISTANCE_M = float(os.environ.get("DUPLICATE_DISTANCE_M", "10.0"))
DUPLICATE_WINDOW_S = float(os.environ.get("DUPLICATE_WINDOW_S", "30.0"))

try:
    cv2.setNumThreads(max(1, int(os.environ.get("BERAM_CV_THREADS", "1"))))
except (TypeError, ValueError):
    cv2.setNumThreads(1)

INFERENCE_DEVICE = "cpu"


def _resolve_torch_device() -> str:
    requested = os.environ.get("BERAM_DEVICE", "").strip()
    if requested:
        return requested
    try:
        import torch

        if torch.cuda.is_available():
            return "cuda:0"
    except Exception:
        pass
    return "cpu"


STATIC_DIR.mkdir(parents=True, exist_ok=True)
REPORTS_DIR.mkdir(parents=True, exist_ok=True)
REPORT_LOCK = threading.Lock()
MODEL_LOCK = threading.Lock()
# Serialize full frame processing so concurrent requests cannot stack decoded
# full-resolution images and overlay copies above a small host's memory limit.
PREDICT_LOCK = threading.Lock()

# Create the SQLite/PostgreSQL schema before serving requests.
init_db()

app = FastAPI(title="BeRAM Pothole & Crack Detection API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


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

if not MODEL_PATH.is_file() and not MODEL_ONNX_PATH.is_file():
    raise FileNotFoundError(
        f"Segmentation model not found at {MODEL_ONNX_PATH} or {MODEL_PATH}"
    )

# Prefer the exported ONNX Runtime model: it runs the same YOLOv8s-seg weights
# without importing PyTorch/Ultralytics, keeping memory low on 512 MB hosts.
MODEL_READY = False
MODEL_BACKEND = "onnx" if MODEL_ONNX_PATH.is_file() else "ultralytics"
DETECTOR = None
model = None
if MODEL_ONNX_PATH.is_file():
    from backend.inference import OnnxSegmentationModel

    DETECTOR = OnnxSegmentationModel(MODEL_ONNX_PATH)
    INFERENCE_DEVICE = DETECTOR.device
    MODEL_READY = True
else:
    from ultralytics import YOLO

    INFERENCE_DEVICE = _resolve_torch_device()
    logger.info("Inference device: %s", INFERENCE_DEVICE)
    model = YOLO(str(MODEL_PATH))
    MODEL_READY = True

logger.info("Model backend: %s (%s)", MODEL_BACKEND, INFERENCE_DEVICE)

# Built-in OpenCV Haar cascades for face & license plate privacy blurring.
# OpenCV 5.x wheels no longer ship CascadeClassifier/cv2.data, so degrade
# gracefully (with a warning) instead of crashing the whole API at startup.
# OpenCV 4.11's Haar detector allocates ~150-300 MB on its first call, so the
# bonus blur is opt-in to keep Render's 512 MB free instance stable.
PRIVACY_BLUR_ENABLED = os.environ.get("BERAM_PRIVACY_BLUR", "").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)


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


if PRIVACY_BLUR_ENABLED:
    face_cascade = _load_cascade("haarcascade_frontalface_default.xml")
    plate_cascade = _load_cascade("haarcascade_russian_plate_number.xml")
else:
    face_cascade = None
    plate_cascade = None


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


def _load_legacy_reports_file() -> list:
    if not REPORTS_DB.exists():
        return []
    try:
        return _sanitize_reports(json.loads(REPORTS_DB.read_text(encoding="utf-8")))
    except Exception as exc:
        logger.warning("Could not read legacy reports file %s: %s", REPORTS_DB, exc)
        return []


def load_reports() -> list:
    return list_reports()


def _migrate_legacy_reports_once() -> None:
    if not REPORTS_DB.exists():
        return
    try:
        migrated = migrate_legacy_reports(_load_legacy_reports_file(), REPORTS_DIR)
        if migrated:
            logger.info("Migrated %d legacy reports into the database", migrated)
    except Exception:
        logger.exception("Failed to migrate legacy reports file into database")


_migrate_legacy_reports_once()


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


def _persist_report_if_new(
    primary: dict,
    detections_count: int,
    latitude: float,
    longitude: float,
    iso_time: str,
    jpeg_bytes: bytes,
    width: Optional[int],
    height: Optional[int],
    summary: Optional[dict] = None,
):
    with REPORT_LOCK:
        now_epoch = time.time()
        recent_reports = list_reports(limit=50)
        if is_duplicate_report(
            recent_reports,
            primary["class"],
            latitude,
            longitude,
            now_epoch,
        ):
            return None, True, False

        report_id = uuid.uuid4().hex[:8]
        while (
            report_id_exists(report_id)
            or (REPORTS_DIR / f"{report_id}.jpg").exists()
        ):
            report_id = uuid.uuid4().hex[:8]

        img_filename = f"{report_id}.jpg"
        summary = summary or {}
        frame_severity = (
            summary.get("frame_severity") or primary["severity"] or "minor"
        )
        report_data = {
            "id": report_id,
            "type": primary["class"],
            "severity": primary["severity"],
            "confidence": primary["confidence"],
            "detections_count": detections_count,
            "pothole_count": summary.get("pothole_count", 0),
            "crack_count": summary.get("crack_count", 0),
            "frame_severity": frame_severity,
            "latitude": round(latitude, 6),
            "longitude": round(longitude, 6),
            "timestamp": iso_time,
            "epoch": now_epoch,
            "image_url": f"/static/reports/{img_filename}",
        }
        if storage.configured:
            storage_path = f"reports/{img_filename}"
            storage.upload(
                storage_path,
                jpeg_bytes,
                content_type="image/jpeg",
                upsert=False,
            )
            try:
                saved_report = create_report_with_storage(
                    report_data,
                    storage_provider="supabase",
                    storage_bucket=storage.bucket,
                    storage_path=storage_path,
                    size_bytes=len(jpeg_bytes),
                    sha256=hashlib.sha256(jpeg_bytes).hexdigest(),
                    width=width,
                    height=height,
                )
            except Exception:
                try:
                    storage.delete(storage_path)
                except Exception as cleanup_exc:
                    logger.warning(
                        "Could not remove orphaned report image %s: %s",
                        storage_path,
                        cleanup_exc,
                    )
                raise
        else:
            saved_report = create_report_with_image(
                report_data,
                jpeg_bytes,
                width=width,
                height=height,
            )
            # Local development fallback keeps a legacy disk cache.
            try:
                (REPORTS_DIR / img_filename).write_bytes(jpeg_bytes)
            except OSError as exc:
                logger.warning(
                    "Report saved in database but local cache write failed for %s: %s",
                    img_filename,
                    exc,
                )
        return saved_report, False, True


def classify_severity(mask_area_ratio: float) -> str:
    # Ratio of segmentation mask pixels to total image pixels
    if mask_area_ratio < 0.015:
        return "minor"
    elif mask_area_ratio < 0.05:
        return "moderate"
    return "severe"


def blur_sensitive_regions(img: np.ndarray) -> np.ndarray:
    if not PRIVACY_BLUR_ENABLED or (face_cascade is None and plate_cascade is None):
        return img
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
    names = getattr(DETECTOR, "names", None)
    if names is None:
        names = getattr(model, "names", None)
    if isinstance(names, dict):
        label = names.get(cls_id, str(cls_id))
    elif isinstance(names, (list, tuple)) and 0 <= cls_id < len(names):
        label = names[cls_id]
    else:
        label = str(cls_id)
    label = str(label).strip().lower()
    return label or str(cls_id)


def _detect_objects(img: np.ndarray, conf: float) -> list:
    """Run the active segmentation backend and return source-pixel detections."""
    if DETECTOR is not None:
        return DETECTOR.predict(img, conf_thres=conf)

    results = model.predict(
        img, conf=conf, device=INFERENCE_DEVICE, verbose=False
    )
    raw_detections = []
    if not results:
        return raw_detections
    res = results[0]
    boxes = getattr(res, "boxes", None)
    masks = getattr(res, "masks", None)
    mask_xy = getattr(masks, "xy", None) if masks is not None else None
    if boxes is None or len(boxes) == 0:
        return raw_detections

    for i in range(len(boxes)):
        try:
            cls_id = int(boxes.cls[i].item())
            coords = boxes.xyxy[i].tolist()
            if len(coords) < 4:
                continue
            raw_detections.append(
                {
                    "class": _resolve_class_label(cls_id),
                    "confidence": float(boxes.conf[i].item()),
                    "bbox": [float(v) for v in coords[:4]],
                    "polygon": mask_xy[i]
                    if mask_xy is not None and i < len(mask_xy)
                    else None,
                }
            )
        except Exception:
            logger.exception(
                "Skipping malformed detection %s in prediction result", i
            )
    return raw_detections


def _process_prediction(
    raw_bytes: bytes, conf: float, live_scan: bool = False
) -> dict:
    with PREDICT_LOCK:
        return _process_prediction_unlocked(raw_bytes, conf, live_scan)


def _process_prediction_unlocked(
    raw_bytes: bytes, conf: float, live_scan: bool = False
) -> dict:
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

    with MODEL_LOCK:
        try:
            raw_detections = _detect_objects(img, conf)
        except Exception as exc:
            logger.exception("Model prediction failed")
            raise RuntimeError("Model prediction failed") from exc

    # Full requests and live requests that found something need an annotated
    # JPEG (for the response and/or report persistence). Live hot ticks with no
    # detections skip the blur copy, overlay, JPEG encode and base64 entirely.
    annotate = (not live_scan) or bool(raw_detections)
    if annotate:
        # Privacy bonus: blur faces & number plates before annotation/storage
        try:
            annotated = blur_sensitive_regions(img.copy())
        except cv2.error as exc:
            raise ImageInputError("Unable to process image privacy regions") from exc
        overlay = annotated.copy()
    else:
        annotated = None
        overlay = None

    detections = []

    for i, raw_det in enumerate(raw_detections):
        try:
            label = str(raw_det.get("class") or "damage").strip().lower() or "damage"
            score = round(float(raw_det.get("confidence") or 0.0), 4)
            coords = raw_det.get("bbox")
            if coords is None or len(coords) < 4:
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

            raw_poly = raw_det.get("polygon")
            if raw_poly is not None:
                pts = np.asarray(raw_poly, dtype=np.int32)
                if pts.ndim == 2 and len(pts) >= 3:
                    mask_pixels = float(cv2.contourArea(pts))
                    polygon_pts = [
                        [
                            round(min(max(float(p[0]) / w, 0.0), 1.0), 4),
                            round(min(max(float(p[1]) / h, 0.0), 1.0), 4),
                        ]
                        for p in pts
                    ]
                    if annotate:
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

            if annotate:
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

    if annotate:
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
    else:
        jpeg_bytes = None
        annotated_b64 = ""

    summary = frame_damage_summary(detections)
    return {
        "detections": detections,
        "jpeg_bytes": jpeg_bytes,
        "annotated_b64": annotated_b64,
        "width": w,
        "height": h,
        **summary,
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
    database_ok = await run_in_threadpool(check_database)
    return {
        "status": "ok" if database_ok else "degraded",
        "model_loaded": MODEL_READY,
        "model_backend": MODEL_BACKEND,
        "database": "connected" if database_ok else "unavailable",
        "database_engine": database_backend(),
        "storage": storage.provider_name,
        "device": INFERENCE_DEVICE,
    }


@app.get("/reports")
async def get_reports():
    reports = await run_in_threadpool(load_reports)
    return {"reports": reports}


def _clear_all_reports():
    with REPORT_LOCK:
        removed_media = clear_reports_db()
        for item in removed_media:
            if (
                item.get("storage_provider") == "supabase"
                and item.get("storage_path")
                and storage.configured
            ):
                try:
                    storage.delete(
                        item["storage_path"],
                        bucket=item.get("storage_bucket") or storage.bucket,
                    )
                except Exception as exc:
                    logger.warning(
                        "Could not remove Supabase report image %s: %s",
                        item["storage_path"],
                        exc,
                    )
        for entry in REPORTS_DIR.iterdir():
            if not entry.is_file():
                continue
            try:
                entry.unlink()
            except OSError as exc:
                logger.warning("Could not remove report image %s: %s", entry, exc)
        return removed_media


@app.delete("/reports")
async def clear_reports():
    await run_in_threadpool(_clear_all_reports)
    await manager.broadcast({"event": "reset"})
    return {"status": "cleared"}


def _media_response(payload: dict):
    """Build an HTTP response for a DB blob, external URL, or Supabase object."""
    if payload.get("data") is not None:
        return Response(
            content=payload["data"],
            media_type=payload.get("mime_type") or "application/octet-stream",
            headers={"Cache-Control": "public, max-age=31536000, immutable"},
        )
    if payload.get("external_url"):
        return RedirectResponse(payload["external_url"])

    storage_provider = payload.get("storage_provider")
    storage_path = payload.get("storage_path")
    if not storage_path:
        return None
    if storage_provider != "supabase":
        return None
    if not storage.configured:
        raise HTTPException(status_code=503, detail="Media storage is not configured")

    bucket = payload.get("storage_bucket") or storage.bucket
    try:
        signed_url = storage.signed_url(
            storage_path, expires_in=3600, bucket=bucket
        )
        return RedirectResponse(
            signed_url,
            status_code=307,
            headers={"Cache-Control": "private, max-age=300"},
        )
    except SupabaseStorageError as exc:
        logger.warning(
            "Could not create signed URL for %s (%s); falling back to stream",
            storage_path,
            exc,
        )
        try:
            content_type, chunks = storage.download_stream(storage_path, bucket=bucket)
            return StreamingResponse(
                chunks,
                media_type=content_type
                or payload.get("mime_type")
                or "application/octet-stream",
                headers={"Cache-Control": "private, max-age=300"},
            )
        except SupabaseStorageError as stream_exc:
            logger.warning(
                "Could not stream %s from Supabase: %s", storage_path, stream_exc
            )
            raise HTTPException(
                status_code=502, detail="Media storage unavailable"
            ) from stream_exc


@app.get("/static/reports/{filename}")
async def get_report_image(filename: str):
    """Serve report JPEGs from Supabase/DB, with legacy disk fallback."""
    safe_name = Path(filename).name
    if not safe_name or safe_name != filename:
        raise HTTPException(status_code=404, detail="Report image not found")

    payload = await run_in_threadpool(
        get_media_by_storage_key, f"reports/{safe_name}"
    )
    if payload:
        media_response = await run_in_threadpool(_media_response, payload)
        if media_response is not None:
            return media_response

    legacy_path = REPORTS_DIR / safe_name
    if legacy_path.is_file():
        return FileResponse(str(legacy_path), media_type="image/jpeg")
    raise HTTPException(status_code=404, detail="Report image not found")


@app.post("/media", status_code=201)
async def upload_media(
    file: UploadFile = File(...),
    kind: Optional[str] = Form(None),
    source: str = Form("upload"),
    scan_session_id: Optional[str] = Form(None),
    sequence_number: Optional[int] = Form(None),
):
    """Store a photo or video in Supabase Storage (or local DB fallback)."""
    filename = Path(file.filename).name if file.filename else None
    content_type = (file.content_type or "").split(";")[0].strip().lower()
    if not content_type or content_type == "application/octet-stream":
        guessed, _ = mimetypes.guess_type(filename or "")
        content_type = guessed or "application/octet-stream"

    normalized_source = (source or "upload").strip().lower()[:32] or "upload"
    normalized_kind = (kind or "").strip().lower() or None
    if normalized_kind is not None and normalized_kind not in (
        "image",
        "video",
        "frame",
    ):
        return JSONResponse(
            status_code=400,
            content={"error": "kind must be image, video, or frame"},
        )
    if normalized_kind is None:
        if content_type.startswith("video/"):
            normalized_kind = "video"
        elif normalized_source in ("camera", "webcam", "video_sample"):
            normalized_kind = "frame"
        else:
            normalized_kind = "image"

    is_image = content_type.startswith("image/")
    is_video = content_type.startswith("video/")
    if not (is_image or is_video):
        return JSONResponse(
            status_code=400,
            content={"error": "Only image and video uploads are supported"},
        )
    if normalized_kind == "video" and not is_video:
        return JSONResponse(
            status_code=400,
            content={"error": "kind=video requires a video upload"},
        )
    if normalized_kind in ("image", "frame") and not is_image:
        return JSONResponse(
            status_code=400,
            content={"error": f"kind={normalized_kind} requires an image upload"},
        )

    if scan_session_id:
        session_row = await run_in_threadpool(get_scan_session, scan_session_id)
        if session_row is None:
            return JSONResponse(
                status_code=404,
                content={"error": f"Scan session not found: {scan_session_id}"},
            )

    try:
        raw_bytes = await file.read(MAX_UPLOAD_BYTES + 1)
    except Exception:
        logger.exception("Could not read uploaded media file")
        return JSONResponse(
            status_code=400, content={"error": "Could not read uploaded file"}
        )
    finally:
        try:
            await file.close()
        except Exception:
            pass

    if not raw_bytes:
        return JSONResponse(status_code=400, content={"error": "Empty media file"})
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        return JSONResponse(
            status_code=413,
            content={
                "error": f"Media file too large (max {MAX_UPLOAD_BYTES // (1024 * 1024)} MB)"
            },
        )

    if storage.configured:
        extension = Path(filename).suffix.lower() if filename else ""
        if not extension or len(extension) > 12:
            extension = mimetypes.guess_extension(content_type) or ".bin"
        safe_ext = "".join(ch for ch in extension if ch.isalnum() or ch == ".")
        if not safe_ext.startswith("."):
            safe_ext = f".{safe_ext}" if safe_ext else ".bin"
        collection = (
            "frames"
            if normalized_kind == "frame"
            else ("videos" if normalized_kind == "video" else "images")
        )
        object_path = f"{collection}/{uuid.uuid4().hex}{safe_ext}"
        digest = hashlib.sha256(raw_bytes).hexdigest()
        try:
            await run_in_threadpool(
                lambda: storage.upload(
                    object_path,
                    raw_bytes,
                    content_type=content_type,
                    upsert=False,
                )
            )
        except SupabaseStorageError as exc:
            logger.warning("Supabase upload failed: %s", exc)
            return JSONResponse(
                status_code=502,
                content={"error": "Failed to upload media to cloud storage"},
            )

        try:
            media = await run_in_threadpool(
                lambda: create_media_asset(
                    data=None,
                    kind=normalized_kind,
                    source=normalized_source,
                    mime_type=content_type,
                    filename=filename,
                    scan_session_id=scan_session_id,
                    sequence_number=sequence_number,
                    storage_provider="supabase",
                    storage_bucket=storage.bucket,
                    storage_path=object_path,
                    size_bytes=len(raw_bytes),
                    sha256=digest,
                )
            )
        except LookupError as exc:
            try:
                await run_in_threadpool(lambda: storage.delete(object_path))
            except Exception as cleanup_exc:
                logger.warning(
                    "Could not remove orphaned media %s: %s", object_path, cleanup_exc
                )
            return JSONResponse(status_code=404, content={"error": str(exc)})
        except Exception:
            logger.exception("Failed to store uploaded media metadata")
            try:
                await run_in_threadpool(lambda: storage.delete(object_path))
            except Exception as cleanup_exc:
                logger.warning(
                    "Could not remove orphaned media %s: %s", object_path, cleanup_exc
                )
            return JSONResponse(
                status_code=500,
                content={"error": "Failed to store media file"},
            )
    else:
        try:
            media = await run_in_threadpool(
                lambda: create_media_asset(
                    data=raw_bytes,
                    kind=normalized_kind,
                    source=normalized_source,
                    mime_type=content_type,
                    filename=filename,
                    scan_session_id=scan_session_id,
                    sequence_number=sequence_number,
                    storage_provider="database",
                )
            )
        except LookupError as exc:
            return JSONResponse(status_code=404, content={"error": str(exc)})
        except Exception:
            logger.exception("Failed to store uploaded media in database")
            return JSONResponse(
                status_code=500,
                content={"error": "Failed to store media file"},
            )
    return JSONResponse(status_code=201, content=media)


@app.get("/media/{media_id}")
async def get_media(media_id: str):
    payload = await run_in_threadpool(get_media_payload, media_id)
    if not payload:
        raise HTTPException(status_code=404, detail="Media not found")
    media_response = await run_in_threadpool(_media_response, payload)
    if media_response is not None:
        return media_response
    raise HTTPException(status_code=404, detail="Media data not found")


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
    live_scan: bool = Form(False),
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
        processed = await run_in_threadpool(
            _process_prediction, raw_bytes, conf, live_scan
        )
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
    summary = {
        "pothole_count": processed.get("pothole_count", 0),
        "crack_count": processed.get("crack_count", 0),
        "total_damage_count": processed.get("total_damage_count", 0),
        "frame_severity": processed.get("frame_severity", "none"),
    }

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

        try:
            saved_report, duplicate_skipped, report_created = await run_in_threadpool(
                _persist_report_if_new,
                primary,
                len(detections),
                latitude,
                longitude,
                iso_time,
                jpeg_bytes,
                processed.get("width"),
                processed.get("height"),
                summary,
            )
        except Exception:
            logger.exception("Failed to persist detection report")
            return JSONResponse(
                status_code=500,
                content={"error": "Failed to save detection report"},
            )

    if report_created and saved_report:
        await manager.broadcast({"event": "new_report", "report": saved_report})

    return {
        "detections": detections,
        "count": len(detections),
        "pothole_count": processed.get("pothole_count", 0),
        "crack_count": processed.get("crack_count", 0),
        "total_damage_count": processed.get("total_damage_count", 0),
        "frame_severity": processed.get("frame_severity", "none"),
        "report_created": report_created,
        "duplicate_skipped": duplicate_skipped,
        "report": saved_report,
        "annotated_image_base64": annotated_b64,
    }


def severity_rank_value(severity: str) -> int:
    return {"minor": 1, "moderate": 2, "severe": 3}.get(severity, 0)


def frame_damage_summary(detections: list) -> dict:
    """Count potholes/cracks per frame and derive overall severity ranking.

    Returns:
        {pothole_count, crack_count, total_damage_count, frame_severity}
    """
    if not detections:
        return {
            "pothole_count": 0,
            "crack_count": 0,
            "total_damage_count": 0,
            "frame_severity": "none",
        }
    rank_map = {"minor": 1, "moderate": 2, "severe": 3}
    best = max(
        (d.get("severity") for d in detections),
        key=lambda s: rank_map.get(str(s).lower(), 0),
    )
    return {
        "pothole_count": sum(1 for d in detections if d.get("class") == "pothole"),
        "crack_count": sum(1 for d in detections if d.get("class") == "crack"),
        "total_damage_count": len(detections),
        "frame_severity": best,
    }


# Registered after explicit /static/reports/<file> so DB-backed report images win,
# while legacy static files under backend/static remain available.
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        app,
        host=os.environ.get("HOST", "0.0.0.0"),
        port=int(os.environ.get("PORT", "8000")),
    )
