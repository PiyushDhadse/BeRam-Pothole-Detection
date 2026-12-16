import base64
import json
import math
import os
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

import cv2
import numpy as np
from fastapi import FastAPI, File, Form, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from ultralytics import YOLO

BASE_DIR = Path(__file__).resolve().parent
MODEL_PATH = BASE_DIR / "models" / "best.pt"
REPORTS_DIR = BASE_DIR / "static" / "reports"
REPORTS_DB = BASE_DIR / "reports.json"
DASHBOARD_HTML = BASE_DIR.parent / "dashboard" / "index.html"

REPORTS_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="BeRAM Pothole & Crack Detection API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")

# Load trained YOLOv8s-seg model
model = YOLO(str(MODEL_PATH))

# Built-in OpenCV Haar cascades for face & license plate privacy blurring
face_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
plate_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_russian_plate_number.xml")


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
        for connection in self.active_connections:
            try:
                await connection.send_json(message)
            except Exception:
                dead.append(connection)
        for conn in dead:
            self.disconnect(conn)


manager = ConnectionManager()


def load_reports() -> list:
    if REPORTS_DB.exists():
        try:
            return json.loads(REPORTS_DB.read_text(encoding="utf-8"))
        except Exception:
            return []
    return []


def save_reports(reports: list):
    REPORTS_DB.write_text(json.dumps(reports, indent=2), encoding="utf-8")


def haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def is_duplicate_report(reports: list, det_type: str, lat: float, lon: float, now_ts: float,
                        dist_thresh_m: float = 10.0, time_thresh_s: float = 30.0) -> bool:
    for rep in reversed(reports[-50:]):
        if rep.get("type") != det_type:
            continue
        rep_ts = rep.get("epoch", 0)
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
        if cascade.empty():
            continue
        boxes = cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=4, minSize=(24, 24))
        for (x, y, w, h) in boxes:
            roi = img[y:y + h, x:x + w]
            if roi.size > 0:
                img[y:y + h, x:x + w] = cv2.GaussianBlur(roi, (51, 51), 30)
    return img


@app.get("/")
async def serve_dashboard():
    if DASHBOARD_HTML.exists():
        return FileResponse(str(DASHBOARD_HTML))
    return JSONResponse({"status": "running", "message": "Dashboard HTML not created yet."})


@app.get("/health")
async def health():
    return {"status": "ok", "model_loaded": MODEL_PATH.exists()}


@app.get("/reports")
async def get_reports():
    return {"reports": load_reports()}


@app.delete("/reports")
async def clear_reports():
    save_reports([])
    await manager.broadcast({"event": "reset"})
    return {"status": "cleared"}


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)


@app.post("/predict")
async def predict(
    file: UploadFile = File(...),
    latitude: Optional[float] = Form(None),
    longitude: Optional[float] = Form(None),
    timestamp: Optional[str] = Form(None),
    conf: float = Form(0.35),
):
    raw_bytes = await file.read()
    np_arr = np.frombuffer(raw_bytes, np.uint8)
    img = cv2.imdecode(np_arr, cv2.IMREAD_COLOR)
    if img is None:
        return JSONResponse(status_code=400, content={"error": "Invalid image file"})

    h, w = img.shape[:2]
    total_pixels = float(h * w)

    # Privacy bonus: blur faces & number plates before annotation/storage
    annotated = blur_sensitive_regions(img.copy())
    overlay = annotated.copy()

    results = model.predict(img, conf=conf, verbose=False)
    detections = []
    severity_rank = {"minor": 1, "moderate": 2, "severe": 3}

    if results and len(results) > 0:
        res = results[0]
        boxes = res.boxes
        masks = res.masks

        if boxes is not None and len(boxes) > 0:
            for i in range(len(boxes)):
                cls_id = int(boxes.cls[i].item())
                label = model.names.get(cls_id, str(cls_id))
                score = round(float(boxes.conf[i].item()), 4)
                x1, y1, x2, y2 = [round(float(v), 1) for v in boxes.xyxy[i].tolist()]

                mask_pixels = 0.0
                polygon_pts = []
                if masks is not None and i < len(masks.xy):
                    pts = masks.xy[i].astype(np.int32)
                    if len(pts) >= 3:
                        mask_pixels = float(cv2.contourArea(pts))
                        polygon_pts = [[round(float(p[0]) / w, 4), round(float(p[1]) / h, 4)] for p in pts]
                        color = (0, 69, 255) if label == "pothole" else (0, 215, 255)
                        cv2.fillPoly(overlay, [pts], color)
                        cv2.polylines(annotated, [pts], isClosed=True, color=color, thickness=2)

                if mask_pixels == 0.0:
                    mask_pixels = max(1.0, (x2 - x1) * (y2 - y1) * 0.6)

                area_ratio = mask_pixels / total_pixels
                sev = classify_severity(area_ratio)

                color = (0, 69, 255) if label == "pothole" else (0, 215, 255)
                cv2.rectangle(annotated, (int(x1), int(y1)), (int(x2), int(y2)), color, 2)
                tag = f"{label} {score:.2f} [{sev}]"
                cv2.putText(annotated, tag, (int(x1), max(20, int(y1) - 8)),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.55, color, 2)

                detections.append({
                    "class": label,
                    "confidence": score,
                    "severity": sev,
                    "mask_area_pct": round(area_ratio * 100, 2),
                    "bbox": [x1, y1, x2, y2],
                    "polygon": polygon_pts,
                })

    cv2.addWeighted(overlay, 0.38, annotated, 0.62, 0, annotated)

    _, buf = cv2.imencode(".jpg", annotated, [cv2.IMWRITE_JPEG_QUALITY, 85])
    annotated_b64 = base64.b64encode(buf).decode("utf-8")

    report_created = False
    duplicate_skipped = False
    saved_report = None

    # Save and broadcast GPS report if detections exist and valid coordinates were sent
    if detections and latitude is not None and longitude is not None:
        now_epoch = time.time()
        iso_time = timestamp or datetime.now(timezone.utc).isoformat()
        reports = load_reports()

        # Pick highest-severity detection as primary report metadata
        primary = max(detections, key=lambda d: (severity_rank[d["severity"]], d["confidence"]))

        if is_duplicate_report(reports, primary["class"], latitude, longitude, now_epoch):
            duplicate_skipped = True
        else:
            report_id = str(uuid.uuid4())[:8]
            img_filename = f"{report_id}.jpg"
            (REPORTS_DIR / img_filename).write_bytes(buf.tobytes())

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
            await manager.broadcast({"event": "new_report", "report": saved_report})

    return {
        "detections": detections,
        "count": len(detections),
        "report_created": report_created,
        "duplicate_skipped": duplicate_skipped,
        "report": saved_report,
        "annotated_image_base64": annotated_b64,
    }