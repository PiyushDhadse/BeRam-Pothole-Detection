---
title: Project Overview
type: project-overview
tags:
  - beram
  - road-damage
---

# Project Overview

## Purpose

BeRAM detects road potholes and cracks in images or sampled video, optionally attaches GPS coordinates, and presents saved reports on a live map. It consists of a Python/FastAPI inference backend and a JavaScript/Next.js web client.

## User-facing workflows

1. **Dashboard** — inspect report totals, view a map and recent GPS detections, select a report to open its map marker, and clear the report list.
2. **Photo/video scan** — upload a road image or a video; videos are sampled at 1.5-second intervals up to 25 frames.
3. **Live camera scan** — use a phone rear camera or opt into a desktop webcam; frames are sent about every 1.5 seconds while recording.
4. **Phone pairing** — open `/scan` on a phone, optionally through an HTTPS tunnel, and use the phone camera and GPS.

## Technology

| Area | Implementation |
|---|---|
| Web | Next.js 16.5.3 App Router, React 19.3.1, Tailwind CSS 4.3.3, Leaflet 1.9.4 |
| API | FastAPI 0.115.6, Uvicorn 0.34.0 |
| Vision | ONNX Runtime 1.32.0 YOLOv8-seg, OpenCV 4.11.0.86, NumPy 2.2.2 |
| Persistence | PostgreSQL or SQLite through SQLAlchemy; Supabase Storage or database blob fallback |
| Live updates | WebSocket messages broadcast by the API |

## Scope and known boundaries

- Model weights are expected at `backend/models/best.onnx`; they are loaded with ONNX Runtime when the backend module starts.
- PostgreSQL is the production report source of truth. SQLite is the local fallback.
- A detection without both GPS coordinates is returned to the caller but is not saved as a map report.
- The front end's default API endpoint is `http://localhost:8000`; a phone accessing a separate machine needs a reachable backend URL and secure browser context for camera/GPS.
- In the current worktree snapshot, `backend/dashboard/index.html` is absent. The API root route therefore returns its JSON fallback instead of that dashboard file; the Next.js app is the separate web interface.
- The user-provided reference names `Header.tsx`; the copied source contains `beram/src/components/Header.js`. No `Header.tsx` file was present in the inspected project tree.
- The root `README.md` documents local setup, API routes, and deployment entry points.
- The front-end README documents the dashboard/scanner application and environment variables.

## Related notes

See [[System Architecture]] for how capture, inference, persistence, and live updates connect. See [[Operations and Configuration]] for startup and [[Project File Index]] for exact paths.
