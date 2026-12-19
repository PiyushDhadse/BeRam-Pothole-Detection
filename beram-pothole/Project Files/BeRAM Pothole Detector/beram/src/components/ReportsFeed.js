"use client";

import { MapPin } from "lucide-react";
import { resolveSeverityStyle } from "@/lib/config";

export function ReportsFeed({ reports, selectedReportId, onSelect }) {
  const ordered = [...reports].reverse();

  return (
    <section className="flex flex-col gap-2">
      <h2 className="text-sm font-semibold text-white">
        Recent GPS Detections
      </h2>

      {ordered.length === 0 ? (
        <div className="rounded-lg border border-slate-800 bg-slate-950 p-4 text-center text-xs text-slate-400">
          No GPS detections yet. Connect a phone on{" "}
          <code className="text-slate-200">/scan</code> to start streaming.
        </div>
      ) : (
        <div className="flex flex-col gap-2">
          {ordered.map((r, index) => {
            const sev = resolveSeverityStyle(r?.severity);
            const reportId = r?.id ?? `report-${index}`;
            const isSelected = r?.id === selectedReportId;
            const lat = Number(r?.latitude);
            const lon = Number(r?.longitude);
            const confidence = Number(r?.confidence);
            const hasCoords = Number.isFinite(lat) && Number.isFinite(lon);
            const typeLabel =
              typeof r?.type === "string" && r.type ? r.type : "unknown";

            return (
              <button
                key={reportId}
                type="button"
                onClick={() => onSelect(r?.id ?? null)}
                className={`w-full rounded-lg border p-3 text-left text-xs transition ${
                  isSelected
                    ? "border-blue-500 bg-slate-800/80"
                    : "border-slate-800 bg-slate-950 hover:border-slate-600"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-bold uppercase tracking-wide text-white">
                    {typeLabel}
                  </span>
                  <span
                    className={`rounded-full border px-2 py-0.5 text-[10px] font-bold uppercase ${sev.badgeClass}`}
                  >
                    {sev.label}
                  </span>
                </div>
                <div className="mt-1.5 flex items-center gap-1 text-slate-400">
                  <MapPin className="h-3 w-3 shrink-0" />
                  <span>
                    {hasCoords
                      ? `${lat.toFixed(5)}, ${lon.toFixed(5)}`
                      : "Location unavailable"}{" "}
                    •{" "}
                    {Number.isFinite(confidence)
                      ? `${(confidence * 100).toFixed(0)}%`
                      : "--"}
                  </span>
                </div>
              </button>
            );
          })}
        </div>
      )}
    </section>
  );
}
