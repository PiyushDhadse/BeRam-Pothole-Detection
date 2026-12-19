---
title: Model and Artifacts
type: model-reference
tags:
  - beram
  - yolo
  - computer-vision
---

# Model and Artifacts

## Inference path

- Runtime weights: [backend/models/best.onnx](<Project Files/BeRAM Pothole Detector/backend/models/best.onnx>) at 640x640 input.
- Runtime: ONNX Runtime segmentation with OpenCV/NumPy letterboxing and Ultralytics-compatible postprocessing.
- The backend expects detections for road-damage classes such as potholes/cracks; actual labels and model quality depend on the supplied weights.
- The request `conf` parameter defaults to `0.35`.
- Per-detection results include class, confidence, pixel-space bounding box, normalized polygon (when a usable mask exists), mask-area percentage, and severity.

## Severity mapping

Severity is derived from segmentation mask area divided by the total image area:

| Area ratio | Severity |
|---:|---|
| `< 1.5%` | Minor |
| `1.5%` to `< 5%` | Moderate |
| `>= 5%` | Severe |

If a valid segmentation polygon is unavailable, the implementation estimates area as 60% of the bounding-box area. Severity is a project heuristic, not a calibrated engineering assessment.

## Privacy annotation

OpenCV Haar cascades attempt to locate faces and Russian-format license plates. Blur is applied to the annotated output image before report image storage. Inference itself runs on the original decoded image, so output blur should not be described as anonymizing model input or as guaranteed redaction.

## Included sample and generated artifacts

- [test_road.jpg](<Project Files/BeRAM Pothole Detector/test_road.jpg>) — root-level sample image.
- [confusion_matrix.png](<Project Files/BeRAM Pothole Detector/backend/ml_training/confusion_matrix.png>)
- [results.png](<Project Files/BeRAM Pothole Detector/backend/ml_training/results.png>)
- [val_predictions.jpg](<Project Files/BeRAM Pothole Detector/backend/ml_training/val_predictions.jpg>)
- [best.onnx](<Project Files/BeRAM Pothole Detector/backend/models/best.onnx>) — runtime segmentation model.
- [best.pt](<Project Files/BeRAM Pothole Detector/backend/models/best.pt>) — optional source/training weights.
- Runtime report records are stored in PostgreSQL or SQLite; report images are stored in Supabase, DB blobs, or legacy local files.

The repository snapshot also includes local generated caches and installed dependencies. See [[Project File Index]] and [[Snapshot Notes]].
