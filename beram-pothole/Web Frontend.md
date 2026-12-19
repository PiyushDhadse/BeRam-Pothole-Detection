---
title: Web Frontend
type: frontend
tags:
  - beram
  - nextjs
  - ui
---

# Web Frontend

Implementation root: `beram/` within the snapshot. Key entry points: [dashboard page](<Project Files/BeRAM Pothole Detector/beram/src/app/page.js>), [scanner page](<Project Files/BeRAM Pothole Detector/beram/src/app/scan/page.js>), [API client](<Project Files/BeRAM Pothole Detector/beram/src/lib/api.js>), and [report hook](<Project Files/BeRAM Pothole Detector/beram/src/hooks/useRoadReports.js>).

## Pages and components

### Dashboard (`/`)

- `src/app/page.js` renders `DashboardClient`.
- `DashboardClient.js` combines the header, report list, upload tester, and a client-only Leaflet map.
- `Header.js` shows live connection status and report totals, links to `/scan`, and exposes the clear action.
- `ReportsFeed.js` displays newest GPS reports first and selects a report for map focus.
- `RoadMap.js` draws report markers and severity-colored route segments, supports street/satellite base layers, and opens an image/report popup.
- `UploadTester.js` submits a single image without attaching GPS and displays detection details plus the base64 preview.

### Scanner (`/scan`)

`src/app/scan/page.js` supports three modes:

- **Pair Phone:** displays the current `/scan` URL and a QR code. For a different device, replace localhost with a reachable HTTPS tunnel URL.
- **Photo / Video:** sends an image once; videos are sampled every 1.5 seconds up to 25 frames.
- **Rear Cam / Webcam:** captures JPEG frames every 1.5 seconds. Laptop camera use is disabled until explicitly enabled in the page.

Live predictions display pothole and crack counts, frame-level severity, the latest detections, and the annotated preview.

The scanner requests geolocation when starting camera or media processing. GPS is optional; without coordinates detections still return, but the backend does not create map reports. An in-flight guard prevents overlapping camera-frame requests.

## Data access and realtime state

- `src/lib/api.js` owns fetches for reports, clearing, and prediction. It converts network failures to a backend-reachability message and normalizes prediction response fields.
- `src/hooks/useRoadReports.js` loads initial reports, opens a WebSocket, handles `new_report`/`reset`, reconnects after close, and exposes clear/error/status state.
- `src/lib/config.js` defines API/WebSocket URLs, map center, severity styles, default confidence, and report image URL resolution.
- `src/types/detection.js` documents JSDoc typedefs for detection, report, prediction response, and WebSocket messages.

## Configuration and runtime notes

- `NEXT_PUBLIC_API_URL` sets the HTTP API origin; default `http://localhost:8000`. When the page is opened from a non-loopback host and this setting points to loopback, the client substitutes the page hostname while retaining the API port/path.
- `NEXT_PUBLIC_WS_URL` overrides the WebSocket endpoint; otherwise it is derived from the API URL. Relative WS paths are supported; loopback overrides are similarly adjusted for a non-loopback page host.
- `NEXT_PUBLIC_DEFAULT_CONF` sets the scanner confidence threshold; invalid/out-of-range values fall back to `0.35`.
- The package manifest pins Next.js to `16.5.3` and React/React DOM to `19.3.1`; its lockfile contains the complete npm dependency graph.
- Camera and geolocation APIs generally require HTTPS or localhost. Phone pairing over a public/tunnel URL must use HTTPS.
- Leaflet is dynamically imported with server-side rendering disabled.
- Video loading and seeking have timeouts and cleanup; camera stream and GPS watchers are stopped during cleanup.
- `package.json` scripts: `dev`, `build`, `start`, and `lint`; no test script is defined there.

See [[Backend API]] for the server contract and [[Operations and Configuration]] for local setup.
