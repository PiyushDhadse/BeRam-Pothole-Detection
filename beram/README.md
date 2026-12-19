# BeRAM Web Client

This directory contains the Next.js dashboard and road-damage scanner for BeRAM.

## Pages

- `/` — live report dashboard with totals, recent reports, Leaflet map, and report clearing
- `/scan` — photo, video, rear-camera, webcam, and phone-pairing workflows

## Development

From this directory:

```powershell
npm ci
npm run dev
```

Open `http://localhost:3000`. The default API target is `http://localhost:8000`.

## Scripts

| Command | Purpose |
|---|---|
| `npm run dev` | Start Next.js development mode |
| `npm run build` | Create a production build |
| `npm start` | Serve the production build |
| `npm run lint` | Run ESLint |

## Environment

| Variable | Default | Purpose |
|---|---|---|
| `NEXT_PUBLIC_API_URL` | `http://localhost:8000` locally | FastAPI HTTP base URL |
| `NEXT_PUBLIC_WS_URL` | Derived from API URL | Optional WebSocket URL |
| `NEXT_PUBLIC_DEFAULT_CONF` | `0.35` | Prediction confidence threshold |

Production builds can provide a Render/Railway API URL through `NEXT_PUBLIC_API_URL` and a matching `wss://` URL through `NEXT_PUBLIC_WS_URL`. Rebuild after changing `NEXT_PUBLIC_*` values.

Camera and geolocation features require HTTPS or a loopback origin. In deployed environments, open `/scan` on a phone and grant camera/GPS permissions.
