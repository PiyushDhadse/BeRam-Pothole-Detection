---
title: BeRAM Pothole Detection
type: project-home
tags:
  - beram
  - road-damage
  - computer-vision
---

# BeRAM Pothole & Crack Detection

> [!summary] Project
> BeRAM is a road-damage monitoring application: a Next.js client captures or uploads road imagery, a FastAPI service runs ONNX YOLOv8-seg inference, and GPS-tagged reports are persisted through PostgreSQL/SQLite and displayed on a live Leaflet dashboard.

## Knowledge graph

- [[Project Overview]] — goals, users, capabilities, and current boundaries
- [[System Architecture]] — components, runtime sequence, and data flow
- [[Backend API]] — routes, request/response shapes, persistence, and report rules
- [[Web Frontend]] — dashboard, map, scanner, and browser behavior
- [[Model and Artifacts]] — model inputs, outputs, severity, and included artifacts
- [[Operations and Configuration]] — local run, Docker, environment, and troubleshooting
- [[Project File Index]] — source tree, copied files, and file-level responsibilities
- [[Snapshot Notes]] — what was copied, what was excluded, and handling guidance

## Snapshot location

The project snapshot is under `Project Files/BeRAM Pothole Detector/`. The source files in that folder are a static copy, not a live link to the original project.

Start with [[Project Overview]]; for the end-to-end request lifecycle, see [[System Architecture]].
