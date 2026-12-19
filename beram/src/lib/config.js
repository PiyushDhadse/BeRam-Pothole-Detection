const RAW_API_URL = process.env.NEXT_PUBLIC_API_URL?.trim().replace(/\/+$/, "");
const RAW_WS_URL = process.env.NEXT_PUBLIC_WS_URL?.trim();

// Used only when NEXT_PUBLIC_API_URL is missing/misconfigured in a production build.
const PRODUCTION_API_URL = "https://beram-pothole-detection-1.onrender.com";
const LOCAL_API_URL = "http://localhost:8000";
const DEFAULT_API_URL =
  process.env.NODE_ENV === "production" ? PRODUCTION_API_URL : LOCAL_API_URL;

const LOOPBACK_HOSTS = new Set([
  "localhost",
  "127.0.0.1",
  "0.0.0.0",
  "::1",
  "[::1]",
]);

function pageHostIsLoopback() {
  if (typeof window === "undefined") return true;
  return LOOPBACK_HOSTS.has(window.location.hostname);
}

function urlUsesLoopbackHost(url) {
  try {
    return LOOPBACK_HOSTS.has(new URL(url).hostname);
  } catch {
    return false;
  }
}

function resolveApiBaseUrl() {
  const configured = RAW_API_URL || DEFAULT_API_URL;
  if (
    typeof window !== "undefined" &&
    !pageHostIsLoopback() &&
    urlUsesLoopbackHost(configured)
  ) {
    // Never point a deployed site at its own origin on port 8000.
    return PRODUCTION_API_URL;
  }
  return configured;
}

export const API_BASE_URL = resolveApiBaseUrl();

function websocketUrlFromApi(path = "/ws") {
  const suffix = path.startsWith("/") ? path : `/${path}`;
  if (/^https?:\/\//i.test(API_BASE_URL)) {
    return `${API_BASE_URL.replace(/^http/i, "ws")}${suffix}`;
  }
  if (typeof window !== "undefined") {
    const wsProtocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    const normalized = API_BASE_URL.replace(/^\/+|\/+$/g, "");
    const basePath = normalized ? `/${normalized}` : "";
    return `${wsProtocol}//${window.location.host}${basePath}${suffix}`;
  }
  return `ws://localhost:8000${suffix}`;
}

function resolveWsUrl() {
  if (!RAW_WS_URL) return websocketUrlFromApi("/ws");
  if (RAW_WS_URL.startsWith("/")) return websocketUrlFromApi(RAW_WS_URL);

  try {
    const parsed = new URL(RAW_WS_URL);
    if (parsed.protocol !== "ws:" && parsed.protocol !== "wss:") {
      return websocketUrlFromApi("/ws");
    }
    if (
      typeof window !== "undefined" &&
      !pageHostIsLoopback() &&
      LOOPBACK_HOSTS.has(parsed.hostname)
    ) {
      const api = new URL(API_BASE_URL);
      const wsProtocol = api.protocol === "https:" ? "wss:" : "ws:";
      return `${wsProtocol}//${api.host}${parsed.pathname}${parsed.search}`;
    }
    return parsed.toString();
  } catch {
    return websocketUrlFromApi("/ws");
  }
}

export const WS_URL = resolveWsUrl();

function resolveDefaultConfidence() {
  const parsed = Number(process.env.NEXT_PUBLIC_DEFAULT_CONF);
  if (!Number.isFinite(parsed) || parsed <= 0 || parsed > 1) return 0.35;
  return parsed;
}

export const DEFAULT_CONFIDENCE = resolveDefaultConfidence();

export const DEFAULT_MAP_CENTER = [21.1458, 79.0882];

export const SEVERITY_STYLES = {
  minor: {
    color: "#22c55e",
    badgeClass: "bg-emerald-950 text-emerald-300 border-emerald-700/60",
    label: "Minor",
  },
  moderate: {
    color: "#eab308",
    badgeClass: "bg-amber-950 text-amber-300 border-amber-700/60",
    label: "Moderate",
  },
  severe: {
    color: "#ef4444",
    badgeClass: "bg-red-950 text-red-300 border-red-700/60",
    label: "Severe",
  },
};

export const FALLBACK_SEVERITY_STYLE = {
  color: "#38bdf8",
  badgeClass: "bg-sky-950 text-sky-300 border-sky-700/60",
  label: "Unrated",
};

export function resolveSeverityStyle(severity) {
  return SEVERITY_STYLES[severity] ?? FALLBACK_SEVERITY_STYLE;
}

export function resolveImageUrl(imageUrl) {
  if (!imageUrl || typeof imageUrl !== "string") return "";
  if (
    imageUrl.startsWith("http://") ||
    imageUrl.startsWith("https://") ||
    imageUrl.startsWith("data:") ||
    imageUrl.startsWith("blob:")
  ) {
    return imageUrl;
  }
  return `${API_BASE_URL}${imageUrl.startsWith("/") ? "" : "/"}${imageUrl}`;
}
