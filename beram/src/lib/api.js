import { API_BASE_URL, DEFAULT_CONFIDENCE } from "@/lib/config";

const DEFAULT_TIMEOUT_MS = 15000;
const PREDICT_TIMEOUT_MS = 120000;

function toFriendlyError(err, timedOut = false) {
  if (timedOut) {
    return new Error(`Request to ${API_BASE_URL} timed out`);
  }
  if (err instanceof TypeError) {
    return new Error(`Cannot reach backend at ${API_BASE_URL}`);
  }
  return err instanceof Error ? err : new Error("Network request failed");
}

async function fetchWithTimeout(url, options = {}, timeoutMs = DEFAULT_TIMEOUT_MS) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(url, { ...options, signal: controller.signal });
  } catch (err) {
    if (err?.name === "AbortError") {
      throw toFriendlyError(err, true);
    }
    throw toFriendlyError(err);
  } finally {
    clearTimeout(timer);
  }
}

async function parseJsonSafely(res) {
  let text = "";
  try {
    text = await res.text();
  } catch {
    return null;
  }
  if (!text) return null;
  try {
    return JSON.parse(text);
  } catch {
    return { error: `Invalid server response (${res.status})` };
  }
}

export async function fetchReports() {
  let res;
  try {
    res = await fetchWithTimeout(`${API_BASE_URL}/reports`, { cache: "no-store" });
  } catch (err) {
    throw toFriendlyError(err);
  }
  if (!res.ok) {
    const payload = await parseJsonSafely(res);
    const message =
      typeof payload?.error === "string"
        ? payload.error
        : `Failed to fetch reports (${res.status})`;
    throw new Error(message);
  }
  const data = await parseJsonSafely(res);
  if (!data || !Array.isArray(data.reports)) {
    throw new Error("Received an invalid reports response from the backend");
  }
  return data.reports;
}

export async function clearReports() {
  let res;
  try {
    res = await fetchWithTimeout(`${API_BASE_URL}/reports`, { method: "DELETE" });
  } catch (err) {
    throw toFriendlyError(err);
  }
  if (!res.ok) {
    const payload = await parseJsonSafely(res);
    const message =
      typeof payload?.error === "string"
        ? payload.error
        : `Failed to clear reports (${res.status})`;
    throw new Error(message);
  }
}

export async function predictImage(
  file,
  coords,
  conf = DEFAULT_CONFIDENCE,
  options = {}
) {
  if (!file) {
    throw new Error("Choose an image or video frame first.");
  }

  const { liveScan = false } = options || {};
  const fd = new FormData();
  fd.append("file", file);
  fd.append("conf", String(conf));
  if (liveScan) {
    fd.append("live_scan", "true");
  }
  if (coords) {
    if (Number.isFinite(coords.latitude) && Number.isFinite(coords.longitude)) {
      fd.append("latitude", String(coords.latitude));
      fd.append("longitude", String(coords.longitude));
      fd.append("timestamp", new Date().toISOString());
    }
  }

  let res;
  try {
    res = await fetchWithTimeout(
      `${API_BASE_URL}/predict`,
      {
        method: "POST",
        body: fd,
      },
      PREDICT_TIMEOUT_MS
    );
  } catch (err) {
    throw toFriendlyError(err);
  }

  const payload = await parseJsonSafely(res);

  if (!res.ok) {
    const msg =
      typeof payload === "object" && payload && "error" in payload
        ? String(payload.error)
        : `Prediction failed (${res.status})`;
    throw new Error(msg);
  }

  if (!payload || typeof payload !== "object") {
    throw new Error("Empty response from prediction server");
  }

  return {
    detections: Array.isArray(payload.detections) ? payload.detections : [],
    count: Number(payload.count) || 0,
    pothole_count: Number(payload.pothole_count) || 0,
    crack_count: Number(payload.crack_count) || 0,
    total_damage_count: Number(payload.total_damage_count) || 0,
    frame_severity: payload.frame_severity ?? "none",
    report_created: Boolean(payload.report_created),
    duplicate_skipped: Boolean(payload.duplicate_skipped),
    report: payload.report ?? null,
    annotated_image_base64: payload.annotated_image_base64 ?? "",
  };
}
