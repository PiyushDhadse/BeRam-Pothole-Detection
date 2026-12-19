"""Lightweight ONNX Runtime segmentation inference for BeRAM.

This replicates the Ultralytics YOLOv8-seg preprocessing and postprocessing
(box decoding, class-aware NMS, prototype-mask decoding and polygon extraction)
without importing PyTorch or Ultralytics at runtime.

Render's free web service has a 512 MB RAM limit. Importing PyTorch plus the
Ultralytics model peaked above 600-900 MB during prediction, which triggered
automatic restarts. ONNX Runtime keeps the same model inference well below
~200 MB.
"""

from __future__ import annotations

import ast
import logging
import math
import os
from pathlib import Path
from typing import Any

import cv2
import numpy as np

logger = logging.getLogger("beram.backend")

DEFAULT_CLASS_NAMES = {0: "pothole", 1: "crack"}
DEFAULT_IMGSZ = 640
DEFAULT_IOU_THRES = 0.7
DEFAULT_MAX_DET = 300
MAX_NMS_CANDIDATES = 30000
# Same per-class box offset Ultralytics uses for class-aware NMS.
CLASS_OFFSET = 7680.0
LETTERBOX_PADDING = 114


def _env_int(name: str, default: int, minimum: int = 1) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return max(minimum, int(raw))
    except ValueError:
        logger.warning("Ignoring invalid %s=%r; using %s", name, raw, default)
        return default


def _env_float(name: str, default: float, minimum: float, maximum: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        logger.warning("Ignoring invalid %s=%r; using %s", name, raw, default)
        return default
    if not math.isfinite(value):
        return default
    return min(max(value, minimum), maximum)


def _letterbox_params(height: int, width: int, imgsz: int):
    """Return (new_w, new_h, top, bottom, left, right, gain_x, gain_y).

    Matches Ultralytics ``LetterBox(auto=False, center=True, stride=32)`` for a
    static square ONNX input.
    """
    ratio = min(imgsz / height, imgsz / width)
    new_w = max(round(width * ratio), 1)
    new_h = max(round(height * ratio), 1)
    dw = (imgsz - new_w) / 2.0
    dh = (imgsz - new_h) / 2.0
    top = round(dh - 0.1)
    bottom = round(dh + 0.1)
    left = round(dw - 0.1)
    right = round(dw + 0.1)
    return new_w, new_h, top, bottom, left, right, new_w / width, new_h / height


def _class_aware_nms(
    boxes: np.ndarray,
    scores: np.ndarray,
    classes: np.ndarray,
    iou_thres: float,
    max_det: int,
) -> list[int]:
    """Greedy NMS that only suppresses boxes of the same class."""
    order = np.argsort(-scores)[:MAX_NMS_CANDIDATES]
    if order.size == 0:
        return []
    offset = boxes + (classes[:, None].astype(np.float32) * CLASS_OFFSET)
    keep: list[int] = []
    while order.size > 0 and len(keep) < max_det:
        current = int(order[0])
        keep.append(current)
        if order.size == 1:
            break
        rest = order[1:]
        anchor = offset[current]
        candidates = offset[rest]
        xx1 = np.maximum(anchor[0], candidates[:, 0])
        yy1 = np.maximum(anchor[1], candidates[:, 1])
        xx2 = np.minimum(anchor[2], candidates[:, 2])
        yy2 = np.minimum(anchor[3], candidates[:, 3])
        inter = np.maximum(xx2 - xx1, 0.0) * np.maximum(yy2 - yy1, 0.0)
        area_anchor = max(0.0, float(anchor[2] - anchor[0])) * max(
            0.0, float(anchor[3] - anchor[1])
        )
        area_candidates = np.maximum(candidates[:, 2] - candidates[:, 0], 0.0) * (
            np.maximum(candidates[:, 3] - candidates[:, 1], 0.0)
        )
        iou = inter / (area_anchor + area_candidates - inter + 1e-9)
        order = rest[iou <= iou_thres]
    return keep


class OnnxSegmentationModel:
    """YOLOv8-seg ONNX model with Ultralytics-compatible preprocessing."""

    def __init__(self, model_path: Path, class_names: dict[int, str] | None = None):
        if not model_path.is_file():
            raise FileNotFoundError(f"ONNX model not found at {model_path}")

        import onnxruntime as ort

        threads = _env_int("BERAM_ORT_THREADS", 1, minimum=1)
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = 1
        options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        # Avoiding large cached activation arenas keeps RSS tight and stable.
        options.enable_cpu_mem_arena = False
        options.enable_mem_pattern = False
        # Do not busy-spin worker threads; throttled CPU containers benefit from
        # yielding, and inference is serialized per request anyway.
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        options.add_session_config_entry("session.inter_op.allow_spinning", "0")

        providers = ["CPUExecutionProvider"]
        if "CUDAExecutionProvider" in ort.get_available_providers() and os.environ.get(
            "BERAM_DEVICE", ""
        ).strip().lower().startswith("cuda"):
            providers.insert(0, "CUDAExecutionProvider")

        self.session = ort.InferenceSession(
            str(model_path), sess_options=options, providers=providers
        )
        active_providers = self.session.get_providers()
        self.device = "cuda:0" if "CUDAExecutionProvider" in active_providers else "cpu"
        self.input_name = self.session.get_inputs()[0].name
        self.output_names = [output.name for output in self.session.get_outputs()]
        metadata = self.session.get_modelmeta().custom_metadata_map or {}
        self.imgsz = self._resolve_imgsz(self.session.get_inputs()[0].shape, metadata)
        self.names = class_names or self._resolve_names(metadata)
        self.iou_thres = _env_float(
            "BERAM_NMS_IOU", DEFAULT_IOU_THRES, minimum=0.0, maximum=1.0
        )
        self.max_det = _env_int("BERAM_MAX_DET", DEFAULT_MAX_DET, minimum=1)

        logger.info(
            "Loaded ONNX segmentation model %s (input %sx%s, providers=%s, threads=%s)",
            model_path.name,
            self.imgsz,
            self.imgsz,
            active_providers,
            threads,
        )

    @staticmethod
    def _resolve_imgsz(input_shape, metadata) -> int:
        height = input_shape[2] if len(input_shape) > 3 else None
        width = input_shape[3] if len(input_shape) > 3 else None
        if isinstance(height, int) and isinstance(width, int) and height > 0 and width > 0:
            if height != width:
                logger.warning(
                    "ONNX model input is %sx%s; using %s for letterboxing",
                    width,
                    height,
                    max(height, width),
                )
            return max(height, width)
        raw = str(metadata.get("imgsz") or "").strip()
        if raw:
            try:
                parsed = ast.literal_eval(raw)
                if isinstance(parsed, (list, tuple)) and parsed:
                    return max(int(v) for v in parsed)
                return int(parsed)
            except (ValueError, SyntaxError, TypeError):
                pass
        return _env_int("BERAM_ONNX_IMGSZ", DEFAULT_IMGSZ, minimum=32)

    @staticmethod
    def _resolve_names(metadata) -> dict[int, str]:
        raw = metadata.get("names")
        if raw:
            try:
                parsed = ast.literal_eval(raw)
                if isinstance(parsed, dict):
                    return {int(k): str(v) for k, v in parsed.items()}
                if isinstance(parsed, (list, tuple)):
                    return {i: str(v) for i, v in enumerate(parsed)}
            except (ValueError, SyntaxError, TypeError):
                logger.warning("Could not parse class names from ONNX metadata")
        return dict(DEFAULT_CLASS_NAMES)

    def _class_label(self, class_id: int) -> str:
        label = self.names.get(class_id, str(class_id))
        label = str(label).strip().lower()
        return label or str(class_id)

    def predict(
        self,
        img: np.ndarray,
        conf_thres: float = 0.35,
        iou_thres: float | None = None,
        max_det: int | None = None,
    ) -> list[dict[str, Any]]:
        """Run segmentation on a BGR image and return detections in source pixels.

        Each detection has ``class``, ``class_id``, ``confidence``, ``bbox``
        (xyxy in original image pixels) and ``polygon`` (Nx2 pixel points or
        ``None`` when no mask contour survives).
        """
        height, width = img.shape[:2]
        imgsz = self.imgsz
        new_w, new_h, top, bottom, left, right, gain_x, gain_y = (
            _letterbox_params(height, width, imgsz)
        )

        rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        if rgb.shape[1] != new_w or rgb.shape[0] != new_h:
            rgb = cv2.resize(rgb, (new_w, new_h), interpolation=cv2.INTER_LINEAR)
        padded = cv2.copyMakeBorder(
            rgb,
            top,
            bottom,
            left,
            right,
            cv2.BORDER_CONSTANT,
            value=(LETTERBOX_PADDING, LETTERBOX_PADDING, LETTERBOX_PADDING),
        )
        blob = np.ascontiguousarray(padded.transpose(2, 0, 1)[None]).astype(
            np.float32, copy=False
        )
        blob /= 255.0
        del padded, rgb

        outputs = self.session.run(self.output_names, {self.input_name: blob})
        del blob

        predictions = np.asarray(outputs[0])[0].T  # (anchors, 4 + classes + mask coeffs)
        protos = np.asarray(outputs[1])[0]  # (mask_dim, proto_h, proto_w)
        mask_dim = protos.shape[0]
        num_classes = predictions.shape[1] - 4 - mask_dim
        if num_classes <= 0:
            raise RuntimeError("Unexpected ONNX segmentation output shape")

        class_scores = predictions[:, 4 : 4 + num_classes]
        classes = class_scores.argmax(axis=1)
        scores = class_scores[np.arange(class_scores.shape[0]), classes]

        mask = scores > conf_thres
        if not mask.any():
            return []

        predictions = predictions[mask]
        scores = scores[mask]
        classes = classes[mask]

        xywh = predictions[:, :4]
        boxes = np.empty_like(xywh)
        half_w = xywh[:, 2] * 0.5
        half_h = xywh[:, 3] * 0.5
        boxes[:, 0] = xywh[:, 0] - half_w
        boxes[:, 1] = xywh[:, 1] - half_h
        boxes[:, 2] = xywh[:, 0] + half_w
        boxes[:, 3] = xywh[:, 1] + half_h

        iou = self.iou_thres if iou_thres is None else iou_thres
        limit = self.max_det if max_det is None else max_det
        kept = _class_aware_nms(boxes, scores, classes, iou, limit)
        if not kept:
            return []

        proto_flat = protos.reshape(mask_dim, -1)
        proto_h, proto_w = protos.shape[1], protos.shape[2]
        detections: list[dict[str, Any]] = []

        for index in kept:
            box = boxes[index]
            coeffs = predictions[index, 4 + num_classes :]
            logits = (coeffs @ proto_flat).reshape(proto_h, proto_w)
            mask_logits = cv2.resize(
                logits.astype(np.float32, copy=False),
                (imgsz, imgsz),
                interpolation=cv2.INTER_LINEAR,
            )

            x1_model, y1_model, x2_model, y2_model = [float(v) for v in box]
            col_lo = max(0, int(math.ceil(x1_model)))
            col_hi = min(imgsz, int(math.ceil(x2_model)))
            row_lo = max(0, int(math.ceil(y1_model)))
            row_hi = min(imgsz, int(math.ceil(y2_model)))

            polygon = None
            if col_hi > col_lo and row_hi > row_lo:
                binary = np.zeros((imgsz, imgsz), dtype=np.uint8)
                binary[row_lo:row_hi, col_lo:col_hi] = (
                    mask_logits[row_lo:row_hi, col_lo:col_hi] > 0.0
                )
                contours = cv2.findContours(
                    binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
                )[0]
                if contours:
                    contour = max(contours, key=cv2.contourArea)
                    if contour.size >= 6:
                        points = contour.reshape(-1, 2).astype(np.float32)
                        points[:, 0] = (points[:, 0] - left) / gain_x
                        points[:, 1] = (points[:, 1] - top) / gain_y
                        points[:, 0] = np.clip(points[:, 0], 0.0, float(width))
                        points[:, 1] = np.clip(points[:, 1], 0.0, float(height))
                        polygon = points
            del mask_logits

            bbox = [
                min(max((x1_model - left) / gain_x, 0.0), float(width)),
                min(max((y1_model - top) / gain_y, 0.0), float(height)),
                min(max((x2_model - left) / gain_x, 0.0), float(width)),
                min(max((y2_model - top) / gain_y, 0.0), float(height)),
            ]
            class_id = int(classes[index])
            detections.append(
                {
                    "class": self._class_label(class_id),
                    "class_id": class_id,
                    "confidence": float(scores[index]),
                    "bbox": bbox,
                    "polygon": polygon,
                }
            )

        return detections
