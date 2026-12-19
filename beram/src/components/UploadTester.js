"use client";

/* eslint-disable @next/next/no-img-element */

import { useState } from "react";
import { Loader2, Upload } from "lucide-react";
import { predictImage } from "@/lib/api";

export function UploadTester() {
  const [file, setFile] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [result, setResult] = useState(null);

  const handleSubmit = async () => {
    if (!file) {
      setError("Choose a road photo first.");
      return;
    }
    if (loading) return;

    setLoading(true);
    setError(null);
    try {
      const data = await predictImage(file);
      setResult(data);
    } catch (err) {
      setResult(null);
      setError(err instanceof Error ? err.message : "Prediction failed");
    } finally {
      setLoading(false);
    }
  };

  return (
    <section className="flex flex-col gap-3 rounded-xl border border-dashed border-slate-700 bg-slate-950 p-3.5">
      <div className="flex items-center gap-2 text-sm font-semibold text-white">
        <Upload className="h-4 w-4 text-blue-400" />
        Image Upload Test
      </div>

      <input
        type="file"
        accept="image/*"
        disabled={loading}
        onChange={(e) => {
          setFile(e.target.files?.[0] ?? null);
          setResult(null);
          setError(null);
        }}
        className="block w-full text-xs text-slate-300 file:mr-3 file:rounded-md file:border-0 file:bg-slate-800 file:px-3 file:py-1.5 file:text-xs file:font-semibold file:text-white hover:file:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-60"
      />

      <button
        type="button"
        onClick={handleSubmit}
        disabled={loading}
        className="inline-flex items-center justify-center gap-2 rounded-lg bg-blue-600 px-3 py-2 text-xs font-semibold text-white transition hover:bg-blue-500 disabled:cursor-not-allowed disabled:opacity-60"
      >
        {loading ? (
          <>
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
            Running segmentation...
          </>
        ) : (
          "Run Segmentation"
        )}
      </button>

      {error && (
        <p className="rounded-md border border-red-800/70 bg-red-950/60 px-2.5 py-2 text-xs text-red-300">
          {error}
        </p>
      )}

      {result && (
        <div className="space-y-2 text-xs">
          {result.detections.length > 0 ? (
            <ul className="space-y-1 text-slate-200">
              {result.detections.map((d, idx) => {
                const confidence = Number(d?.confidence);
                const areaPct = Number(d?.mask_area_pct);
                return (
                  <li key={`${d?.class ?? "detection"}-${idx}`}>
                    • <strong>{d?.class ?? "unknown"}</strong> (
                    {Number.isFinite(confidence)
                      ? `${(confidence * 100).toFixed(1)}%`
                      : "N/A"}
                    , {d?.severity ?? "unknown"},{" "}
                    {Number.isFinite(areaPct) ? areaPct : "--"}% area)
                  </li>
                );
              })}
            </ul>
          ) : (
            <p className="text-slate-400">No potholes or cracks detected.</p>
          )}

          {result.annotated_image_base64 && (
            <img
              src={`data:image/jpeg;base64,${result.annotated_image_base64}`}
              alt="Segmented road preview"
              className="w-full rounded-lg border border-slate-800"
            />
          )}
        </div>
      )}
    </section>
  );
}
