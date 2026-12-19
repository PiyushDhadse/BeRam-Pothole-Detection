"use client";

/* eslint-disable @next/next/no-img-element */

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  Camera,
  Check,
  Circle,
  Copy,
  Film,
  MapPin,
  Smartphone,
  Square,
  Upload,
} from "lucide-react";
import { predictImage } from "@/lib/api";
import { DEFAULT_CONFIDENCE, resolveSeverityStyle } from "@/lib/config";

const LIVE_SCAN_INTERVAL_MS = 400;

function isVideoFile(file) {
  if (typeof file.type === "string" && file.type.startsWith("video/")) {
    return true;
  }
  return /\.(mp4|m4v|mov|webm|ogv|avi|mkv)$/i.test(file.name || "");
}

function severityRank(severity) {
  return { minor: 1, moderate: 2, severe: 3 }[severity] ?? 0;
}

function pickPrimaryDetection(detections) {
  if (!Array.isArray(detections) || detections.length === 0) return null;
  return detections.reduce((best, item) => {
    if (!item) return best;
    if (!best) return item;
    const rankDiff = severityRank(item.severity) - severityRank(best.severity);
    if (rankDiff !== 0) return rankDiff > 0 ? item : best;
    return (Number(item.confidence) || 0) > (Number(best.confidence) || 0)
      ? item
      : best;
  }, null);
}

function detectMobileClient() {
  if (typeof window === "undefined" || typeof navigator === "undefined") {
    return false;
  }
  const ua = navigator.userAgent || "";
  const mobileUa = /Android|iPhone|iPad|iPod|Mobile/i.test(ua);
  const touchDesktopFallback = navigator.maxTouchPoints > 1 && window.innerWidth < 900;
  return mobileUa || touchDesktopFallback;
}

function loadVideoSource(video, objectUrl) {
  return new Promise((resolve, reject) => {
    let settled = false;
    let timer = null;

    const cleanup = () => {
      if (timer) clearTimeout(timer);
      video.removeEventListener("loadeddata", onReady);
      video.removeEventListener("error", onError);
    };

    const finish = (err) => {
      if (settled) return;
      settled = true;
      cleanup();
      if (err) reject(err);
      else resolve();
    };

    const onReady = () => finish();
    const onError = () => finish(new Error("Could not read video file."));

    video.addEventListener("loadeddata", onReady, { once: true });
    video.addEventListener("error", onError, { once: true });
    timer = setTimeout(
      () => finish(new Error("Timed out while loading the video file.")),
      20000
    );
    video.src = objectUrl;
    video.load();
  });
}

function seekVideo(video, time) {
  return new Promise((resolve, reject) => {
    if (video.readyState >= 2 && Math.abs(video.currentTime - time) < 0.01) {
      resolve();
      return;
    }

    let settled = false;
    let timer = null;
    const cleanup = () => {
      if (timer) clearTimeout(timer);
      video.removeEventListener("seeked", onSeeked);
    };

    const finish = (err) => {
      if (settled) return;
      settled = true;
      cleanup();
      if (err) reject(err);
      else resolve();
    };

    const onSeeked = () => finish();
    video.addEventListener("seeked", onSeeked, { once: true });
    timer = setTimeout(
      () => finish(new Error("Timed out while seeking a video frame.")),
      10000
    );
    try {
      video.currentTime = time;
    } catch (err) {
      finish(err instanceof Error ? err : new Error("Could not seek the video file."));
    }
  });
}

export default function ScanPage() {
  const videoRef = useRef(null);
  const fileVideoRef = useRef(null);
  const canvasRef = useRef(null);
  const streamRef = useRef(null);
  const watchIdRef = useRef(null);
  const timerRef = useRef(null);
  const inFlightRef = useRef(false);
  const cameraPendingRef = useRef(false);
  const recordingRef = useRef(false);
  const coordsRef = useRef(null);

  const [isMobile, setIsMobile] = useState(false);
  const [mode, setMode] = useState("camera"); // "camera" | "media" | "pair"

  const [cameraReady, setCameraReady] = useState(false);
  const [recording, setRecording] = useState(false);
  const [processingMedia, setProcessingMedia] = useState(false);
  const [mediaProgress, setMediaProgress] = useState("");

  const [coords, setCoords] = useState(null);
  const [gpsError, setGpsError] = useState(null);
  const [camError, setCamError] = useState(null);
  const [copied, setCopied] = useState(false);
  const [scanUrl, setScanUrl] = useState("/scan");

  const [lastPreview, setLastPreview] = useState(null);
  const [lastDetections, setLastDetections] = useState([]);
  const [frameSummary, setFrameSummary] = useState({
    pothole_count: 0,
    crack_count: 0,
    total_damage_count: 0,
    frame_severity: "none",
  });
  const [statusMsg, setStatusMsg] = useState("Ready.");
  const [stats, setStats] = useState({ sent: 0, reports: 0, duplicates: 0 });

  useEffect(() => {
    const mobile = detectMobileClient();
    const timer = setTimeout(() => {
      setIsMobile(mobile);
      if (typeof window !== "undefined") {
        setScanUrl(`${window.location.origin}/scan`);
      }
    }, 0);
    return () => clearTimeout(timer);
  }, []);

  const stopCamera = useCallback(() => {
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    }
    if (videoRef.current) {
      try {
        videoRef.current.srcObject = null;
      } catch {
        // Ignore cleanup errors
      }
    }
    setCameraReady(false);
  }, []);

  const stopGps = useCallback(() => {
    if (
      watchIdRef.current !== null &&
      typeof navigator !== "undefined" &&
      navigator.geolocation
    ) {
      navigator.geolocation.clearWatch(watchIdRef.current);
      watchIdRef.current = null;
    }
  }, []);

  const stopLoop = useCallback(() => {
    recordingRef.current = false;
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  const startGps = useCallback(() => {
    setGpsError(null);
    if (typeof navigator === "undefined" || !navigator.geolocation) {
      setGpsError("Geolocation is not supported by this browser.");
      return;
    }
    if (watchIdRef.current !== null) return;

    watchIdRef.current = navigator.geolocation.watchPosition(
      (pos) => {
        if (
          !Number.isFinite(pos.coords.latitude) ||
          !Number.isFinite(pos.coords.longitude)
        ) {
          setGpsError("Received an invalid GPS fix.");
          return;
        }
        const next = {
          latitude: pos.coords.latitude,
          longitude: pos.coords.longitude,
          accuracy: Math.round(pos.coords.accuracy),
        };
        coordsRef.current = next;
        setCoords(next);
        setGpsError(null);
      },
      (err) => {
        if (err?.code === 1) {
          if (watchIdRef.current !== null) {
            try {
              navigator.geolocation.clearWatch(watchIdRef.current);
            } catch {
              // Ignore geolocation cleanup errors
            }
            watchIdRef.current = null;
          }
        }
        setGpsError(err?.message || "GPS permission unavailable.");
      },
      { enableHighAccuracy: true, maximumAge: 2000, timeout: 10000 }
    );
  }, []);

  const sendBlobFrame = useCallback(async (blob, filename) => {
    const file = new File([blob], filename, { type: "image/jpeg" });
    const activeCoords = coordsRef.current
      ? {
          latitude: coordsRef.current.latitude,
          longitude: coordsRef.current.longitude,
        }
      : undefined;

    const data = await predictImage(file, activeCoords, DEFAULT_CONFIDENCE);

    setLastPreview(
      data.annotated_image_base64
        ? `data:image/jpeg;base64,${data.annotated_image_base64}`
        : null
    );
    setLastDetections(Array.isArray(data.detections) ? data.detections : []);

    setFrameSummary({
      pothole_count: Number(data.pothole_count) || 0,
      crack_count: Number(data.crack_count) || 0,
      total_damage_count:
        Number(data.total_damage_count) || data.detections?.length || 0,
      frame_severity: data.frame_severity || "none",
    });

    setStats((prev) => ({
      sent: prev.sent + 1,
      reports: prev.reports + (data.report_created ? 1 : 0),
      duplicates: prev.duplicates + (data.duplicate_skipped ? 1 : 0),
    }));

    if (data.report_created) {
      const savedSeverity = data.report?.severity || data.detections?.[0]?.severity;
      setStatusMsg(
        `New ${savedSeverity ? `${savedSeverity} ` : ""}damage report saved & pushed to dashboard.`
      );
    } else if (data.duplicate_skipped) {
      setStatusMsg("Detection skipped (duplicate within 10m / 30s).");
    } else if ((data.detections || []).length > 0 && !activeCoords) {
      setStatusMsg("Damage detected — waiting for GPS fix before saving.");
    } else {
      setStatusMsg("Scanning...");
    }
  }, []);

  const startCamera = useCallback(async () => {
    setCamError(null);
    if (
      typeof navigator === "undefined" ||
      !navigator.mediaDevices ||
      !navigator.mediaDevices.getUserMedia
    ) {
      setCamError("Camera API unavailable. Open this page on HTTPS or localhost.");
      return false;
    }

    let stream = null;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        video: {
          facingMode: isMobile ? { ideal: "environment" } : "user",
          width: { ideal: 640 },
          height: { ideal: 480 },
        },
        audio: false,
      });

      if (streamRef.current) {
        streamRef.current.getTracks().forEach((track) => track.stop());
      }
      streamRef.current = stream;

      const video = videoRef.current;
      if (!video) {
        throw new Error("Camera preview is not available.");
      }
      video.srcObject = stream;
      await video.play();

      if (streamRef.current !== stream) {
        stream.getTracks().forEach((track) => track.stop());
        return false;
      }

      setCameraReady(true);
      return true;
    } catch (err) {
      if (stream) {
        stream.getTracks().forEach((track) => track.stop());
      }
      if (streamRef.current === stream) {
        streamRef.current = null;
      }
      if (videoRef.current) {
        try {
          videoRef.current.srcObject = null;
        } catch {
          // Ignore cleanup errors
        }
      }
      setCameraReady(false);
      setCamError(err?.message || "Could not access camera.");
      return false;
    }
  }, [isMobile]);

  const captureAndSend = useCallback(async () => {
    if (inFlightRef.current) return;
    const video = videoRef.current;
    const canvas = canvasRef.current;
    if (!video || !canvas || video.readyState < 2) return;

    inFlightRef.current = true;
    try {
      const width = video.videoWidth || 640;
      const height = video.videoHeight || 480;
      canvas.width = width;
      canvas.height = height;

      const ctx = canvas.getContext("2d");
      if (!ctx) {
        throw new Error("Could not create a canvas context.");
      }
      ctx.drawImage(video, 0, 0, width, height);

      const blob = await new Promise((resolve) =>
        canvas.toBlob((b) => resolve(b), "image/jpeg", 0.72)
      );
      if (!blob) {
        setStatusMsg("Could not capture a frame from the camera.");
        return;
      }
      await sendBlobFrame(blob, `live_${Date.now()}.jpg`);
    } catch (err) {
      setStatusMsg(err?.message || "Failed to send frame.");
    } finally {
      inFlightRef.current = false;
    }
  }, [sendBlobFrame]);

  const handleStartRecording = async () => {
    if (recording || cameraPendingRef.current) return;
    cameraPendingRef.current = true;
    try {
      const ok = await startCamera();
      if (!ok) return;
      stopLoop();
      recordingRef.current = true;
      startGps();
      setRecording(true);
      setStatusMsg(
        coordsRef.current
          ? "Live detection active — scan the road in front of you."
          : "Live detection active — acquiring GPS fix for saved reports..."
      );
      void captureAndSend();
      timerRef.current = setInterval(() => {
        void captureAndSend();
      }, LIVE_SCAN_INTERVAL_MS);
    } finally {
      cameraPendingRef.current = false;
    }
  };

  const handleStopRecording = () => {
    stopLoop();
    stopCamera();
    setRecording(false);
    setStatusMsg("Live detection stopped.");
  };

  const handleMediaFile = async (e) => {
    const input = e.target;
    const file = input.files?.[0];
    if (!file || processingMedia) {
      input.value = "";
      return;
    }
    input.value = "";

    startGps();

    if (isVideoFile(file)) {
      setProcessingMedia(true);
      setMediaProgress("Loading video clip...");
      let objectUrl = null;
      const video = fileVideoRef.current;
      try {
        const canvas = canvasRef.current;
        if (!video || !canvas) {
          throw new Error("Video preview is not available.");
        }

        objectUrl = URL.createObjectURL(file);
        await loadVideoSource(video, objectUrl);

        const duration =
          Number.isFinite(video.duration) && video.duration > 0 ? video.duration : 0;
        const stepSec = 1.5;
        const maxFrames = 25;
        const timestamps = [];
        for (let t = 0; t <= duration && timestamps.length < maxFrames; t += stepSec) {
          timestamps.push(Number(t.toFixed(2)));
        }
        if (timestamps.length === 0) timestamps.push(0);

        canvas.width = video.videoWidth || 640;
        canvas.height = video.videoHeight || 480;
        const ctx = canvas.getContext("2d");
        if (!ctx) {
          throw new Error("Could not create a canvas context.");
        }

        for (let i = 0; i < timestamps.length; i++) {
          const ts = timestamps[i];
          setMediaProgress(`Sampling frame ${i + 1} of ${timestamps.length}...`);
          await seekVideo(video, ts);
          ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
          const blob = await new Promise((resolve) =>
            canvas.toBlob((b) => resolve(b), "image/jpeg", 0.8)
          );
          if (blob) {
            await sendBlobFrame(blob, `clip_${i}_${Date.now()}.jpg`);
          }
        }

        setMediaProgress(`Done (${timestamps.length} frames sampled).`);
      } catch (err) {
        setStatusMsg(err?.message || "Video sampling failed.");
      } finally {
        if (objectUrl) URL.revokeObjectURL(objectUrl);
        if (video) {
          video.removeAttribute("src");
          video.load();
        }
        setProcessingMedia(false);
      }
      return;
    }

    setProcessingMedia(true);
    setMediaProgress("Analyzing photo...");
    try {
      await sendBlobFrame(file, file.name || `photo_${Date.now()}.jpg`);
      setMediaProgress("Photo analyzed.");
    } catch (err) {
      setStatusMsg(err?.message || "Photo upload failed.");
    } finally {
      setProcessingMedia(false);
    }
  };

  const handleCopyUrl = async () => {
    try {
      if (!navigator.clipboard?.writeText) {
        throw new Error("Clipboard unavailable");
      }
      await navigator.clipboard.writeText(scanUrl);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      setStatusMsg("Copy failed; select the URL manually.");
    }
  };

  useEffect(() => {
    return () => {
      stopLoop();
      stopCamera();
      stopGps();
    };
  }, [stopLoop, stopCamera, stopGps]);

  const switchMode = (nextMode) => {
    if (recording) handleStopRecording();
    setCamError(null);
    setMode(nextMode);
  };

  const topDetection = pickPrimaryDetection(lastDetections);
  const topDetectionStyle = topDetection
    ? resolveSeverityStyle(topDetection.severity)
    : null;

  return (
    <div className="min-h-screen bg-slate-950 text-slate-50 antialiased">
      <header className="flex items-center justify-between border-b border-slate-800 bg-slate-900 px-4 py-3">
        <Link
          href="/"
          className="inline-flex items-center gap-1.5 text-sm font-medium text-slate-300 transition hover:text-white"
        >
          <ArrowLeft className="h-4 w-4" />
          Dashboard
        </Link>
        <span className="inline-flex items-center gap-1.5 text-sm font-bold text-white">
          <Camera className="h-4 w-4 text-blue-400" />
          Live Road Scan
        </span>
        <span className="rounded-full border border-slate-700 bg-slate-950 px-2.5 py-0.5 text-[11px] font-medium text-slate-300">
          {isMobile ? "PHONE" : "DESKTOP"}
        </span>
      </header>

      <main className="mx-auto flex max-w-2xl flex-col gap-4 p-4">
        <div className="grid grid-cols-3 gap-1.5 rounded-xl border border-slate-800 bg-slate-900 p-1 text-xs font-semibold">
          <button
            type="button"
            onClick={() => switchMode("pair")}
            className={`inline-flex items-center justify-center gap-1.5 rounded-lg py-2 transition ${
              mode === "pair"
                ? "bg-blue-600 text-white"
                : "text-slate-300 hover:bg-slate-800"
            }`}
          >
            <Smartphone className="h-3.5 w-3.5" />
            Pair Phone
          </button>
          <button
            type="button"
            onClick={() => switchMode("media")}
            className={`inline-flex items-center justify-center gap-1.5 rounded-lg py-2 transition ${
              mode === "media"
                ? "bg-blue-600 text-white"
                : "text-slate-300 hover:bg-slate-800"
            }`}
          >
            <Film className="h-3.5 w-3.5" />
            Photo / Video
          </button>
          <button
            type="button"
            onClick={() => switchMode("camera")}
            className={`inline-flex items-center justify-center gap-1.5 rounded-lg py-2 transition ${
              mode === "camera"
                ? "bg-blue-600 text-white"
                : "text-slate-300 hover:bg-slate-800"
            }`}
          >
            <Camera className="h-3.5 w-3.5" />
            Live Camera
          </button>
        </div>

        {(camError || gpsError) && (
          <div className="flex items-start gap-2 rounded-lg border border-amber-700/70 bg-amber-950/60 p-3 text-xs text-amber-200">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            <div className="space-y-1">
              {camError && <p>{camError}</p>}
              {gpsError && <p>GPS: {gpsError}</p>}
            </div>
          </div>
        )}

        {mode === "pair" && (
          <section className="space-y-3 rounded-xl border border-slate-800 bg-slate-900 p-4 text-xs">
            <h2 className="text-sm font-bold text-white">
              Use Your Phone&apos;s Rear Camera Instead
            </h2>
            <p className="text-slate-300">
              Open this scanner on your phone over HTTPS (such as ngrok or Cloudflare Tunnel) so
              mobile camera and GPS permissions work, then stream live pins to this dashboard.
            </p>
            <div className="flex items-center gap-2">
              <input
                type="text"
                readOnly
                value={scanUrl}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-slate-200"
              />
              <button
                type="button"
                onClick={handleCopyUrl}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-slate-800 px-3 py-2 font-semibold text-white hover:bg-slate-700"
              >
                {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
                {copied ? "Copied" : "Copy"}
              </button>
            </div>
            <div className="flex flex-col items-center gap-2 rounded-lg border border-slate-800 bg-slate-950 p-4">
              <img
                src={`https://api.qrserver.com/v1/create-qr-code/?size=180x180&data=${encodeURIComponent(scanUrl)}`}
                alt="QR code to open mobile scanner"
                className="h-44 w-44 rounded-lg bg-white p-2"
              />
              <span className="text-[11px] text-slate-400">
                If QR shows localhost, replace it with your tunnel HTTPS URL before demoing.
              </span>
            </div>
          </section>
        )}

        {mode === "media" && (
          <section className="space-y-3 rounded-xl border border-slate-800 bg-slate-900 p-4 text-xs">
            <h2 className="text-sm font-bold text-white">
              Upload Road Photo or Dashcam Clip
            </h2>
            <p className="text-slate-300">
              Videos are sampled automatically every 1.5s (up to 25 frames per clip) and sent to{" "}
              <code className="text-slate-200">/predict</code>.
            </p>
            <label className="flex cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-slate-700 bg-slate-950 p-6 text-slate-300 hover:border-blue-500">
              <Upload className="h-6 w-6 text-blue-400" />
              <span>{processingMedia ? mediaProgress : "Choose JPG/PNG photo or MP4/MOV clip"}</span>
              <input
                type="file"
                accept="image/*,video/*"
                disabled={processingMedia}
                onChange={handleMediaFile}
                className="hidden"
              />
            </label>
          </section>
        )}

        {mode === "camera" && (
          <section className="space-y-3 rounded-xl border border-slate-800 bg-slate-900 p-4">
            <p className="text-xs text-slate-300">
              Point your camera at the road. Potholes and cracks are outlined live on screen, then
              saved with GPS location, annotated frame and severity to the database.
            </p>

            <div className="relative aspect-4/3 w-full overflow-hidden rounded-xl border border-slate-800 bg-slate-950">
              <video
                ref={videoRef}
                playsInline
                muted
                className={`absolute inset-0 h-full w-full object-cover ${
                  cameraReady ? "block" : "hidden"
                }`}
              />
              {recording && lastPreview && (
                <img
                  src={lastPreview}
                  alt="Live annotated road damage detection"
                  className="absolute inset-0 h-full w-full object-cover"
                />
              )}
              {!cameraReady && (
                <div className="flex h-full w-full flex-col items-center justify-center gap-2 text-slate-400">
                  <Camera className="h-8 w-8" />
                  <p className="text-xs">
                    {isMobile ? "Rear camera preview" : "Live camera preview"}
                  </p>
                  <p className="text-[11px] text-slate-500">
                    Press Start Live Detection to open your camera
                  </p>
                </div>
              )}
              {cameraReady && recording && (
                <>
                  <div className="absolute left-3 top-3 inline-flex items-center gap-1.5 rounded-full bg-slate-950/80 px-2.5 py-1 text-[10px] font-bold uppercase tracking-wide text-red-200 ring-1 ring-red-500/60">
                    <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-red-500" />
                    {lastPreview ? "Live AI overlay" : "Starting AI..."}
                  </div>
                  {topDetection && topDetectionStyle && (
                    <div
                      className={`absolute right-3 top-3 rounded-lg border px-2.5 py-1 text-[11px] font-bold uppercase ${topDetectionStyle.badgeClass}`}
                    >
                      {topDetection.class || "damage"} • {topDetectionStyle.label} •{" "}
                      {Math.round((Number(topDetection.confidence) || 0) * 100)}%
                    </div>
                  )}
                  <div
                    className={`absolute left-3 bottom-3 inline-flex gap-2 rounded-lg border bg-slate-950/90 px-2.5 py-1.5 text-[10px] font-bold uppercase tracking-wide ring-1 ${
                      frameSummary.frame_severity === "severe"
                        ? "text-red-300 border-red-600/70 bg-red-950/40"
                        : frameSummary.frame_severity === "moderate"
                        ? "text-amber-300 border-amber-600/70 bg-amber-950/40"
                        : "text-slate-300 border-slate-700/70"
                    }`}
                  >
                    <span className="flex items-center gap-0.5">
                      <span className="h-2 w-2 rounded-full bg-blue-400" />
                      P:{frameSummary.pothole_count}
                    </span>
                    <span className="flex items-center gap-0.5">
                      <span className="h-2 w-2 rounded-full bg-cyan-400" />
                      C:{frameSummary.crack_count}
                    </span>
                    <span>
                      F:{frameSummary.frame_severity}
                    </span>
                  </div>
                </>
              )}
            </div>

            <button
              type="button"
              onClick={recording ? handleStopRecording : handleStartRecording}
              className={`inline-flex w-full items-center justify-center gap-2 rounded-xl px-4 py-3 text-sm font-bold text-white transition ${
                recording
                  ? "bg-red-600 hover:bg-red-500"
                  : "bg-blue-600 hover:bg-blue-500"
              }`}
            >
              {recording ? (
                <>
                  <Square className="h-4 w-4 fill-current" />
                  Stop Live Detection
                </>
              ) : (
                <>
                  <Circle className="h-4 w-4 fill-current" />
                  Start Live Detection
                </>
              )}
            </button>
          </section>
        )}

        <video ref={fileVideoRef} muted playsInline preload="auto" className="hidden" />
        <canvas ref={canvasRef} className="hidden" />

        <div className="grid grid-cols-3 gap-2 text-center text-xs">
          <div className="rounded-lg border border-slate-800 bg-slate-900 p-2.5">
            <div className="text-lg font-bold text-white">{stats.sent}</div>
            <div className="text-slate-400">Frames Sent</div>
          </div>
          <div className="rounded-lg border border-slate-800 bg-slate-900 p-2.5">
            <div className="text-lg font-bold text-emerald-400">{stats.reports}</div>
            <div className="text-slate-400">Pins Logged</div>
          </div>
          <div className="rounded-lg border border-slate-800 bg-slate-900 p-2.5">
            <div className="text-lg font-bold text-amber-400">{stats.duplicates}</div>
            <div className="text-slate-400">Deduped</div>
          </div>
        </div>

        <div className="rounded-lg border border-slate-800 bg-slate-900 p-3 text-xs text-slate-300">
          <div className="flex items-center gap-1.5 font-medium text-white">
            <MapPin className="h-3.5 w-3.5 text-blue-400" />
            {coords
              ? `${coords.latitude.toFixed(5)}, ${coords.longitude.toFixed(5)} (±${coords.accuracy}m)`
              : mode === "camera"
                ? "No GPS fix yet — required to save camera detections"
                : "No GPS fix yet (optional for photo/video uploads)"}
          </div>
          <p className="mt-1 text-slate-400">{statusMsg}</p>
        </div>

        {lastPreview && (
          <div className="space-y-2 rounded-xl border border-slate-800 bg-slate-900 p-3">
            <div className="flex items-center justify-between text-xs">
              <span className="font-semibold text-white">Latest Model Output</span>
              <span className="text-slate-400">
                {lastDetections.length} detection{lastDetections.length === 1 ? "" : "s"}
              </span>
            </div>
            <img
              src={lastPreview}
              alt="Latest annotated scan frame"
              className="w-full rounded-lg border border-slate-800"
            />
          </div>
        )}
      </main>
    </div>
  );
}