"use client";

import Link from "next/link";
import { Smartphone, Trash2, Wifi, WifiOff } from "lucide-react";

export function Header({ reports, wsStatus, wsCloseCode, onClear }) {
  const safeReports = Array.isArray(reports) ? reports : [];
  const potholeCount = safeReports.filter(
    (r) => typeof r?.type === "string" && r.type.toLowerCase() === "pothole"
  ).length;
  const crackCount = safeReports.filter(
    (r) => typeof r?.type === "string" && r.type.toLowerCase() === "crack"
  ).length;

  const statusBadge =
    wsStatus === "connected"
      ? {
          text: "Live WS Connected",
          classes: "border-emerald-500/60 text-emerald-300 bg-emerald-950/60",
          Icon: Wifi,
        }
      : wsStatus === "connecting"
        ? {
            text: "Connecting WS...",
            classes: "border-amber-500/60 text-amber-300 bg-amber-950/60",
            Icon: Wifi,
          }
        : {
            text: `Reconnecting WS${wsCloseCode ? ` (${wsCloseCode})` : "..."}`,
            classes: "border-red-500/60 text-red-300 bg-red-950/60",
            Icon: WifiOff,
          };

  const StatusIcon = statusBadge.Icon;

  return (
    <header className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 bg-slate-900 px-5 py-3">
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-base font-bold tracking-tight text-white">
          BeRAM Road Damage Monitor
        </span>
        <span
          className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium ${statusBadge.classes}`}
        >
          <StatusIcon className="h-3.5 w-3.5" />
          {statusBadge.text}
        </span>
      </div>

      <div className="flex flex-wrap items-center gap-2 text-xs">
        <span className="rounded-full border border-slate-700 bg-slate-950 px-3 py-1.5 text-slate-300">
          Total: <strong className="text-white">{safeReports.length}</strong>
        </span>
        <span className="rounded-full border border-slate-700 bg-slate-950 px-3 py-1.5 text-slate-300">
          Potholes: <strong className="text-orange-400">{potholeCount}</strong>
        </span>
        <span className="rounded-full border border-slate-700 bg-slate-950 px-3 py-1.5 text-slate-300">
          Cracks: <strong className="text-yellow-300">{crackCount}</strong>
        </span>

        <Link
          href="/scan"
          className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-3 py-1.5 font-semibold text-white transition hover:bg-blue-500"
        >
          <Smartphone className="h-3.5 w-3.5" />
          Connect Phone
        </Link>

        <button
          type="button"
          onClick={onClear}
          className="inline-flex items-center gap-1.5 rounded-lg bg-slate-800 px-3 py-1.5 font-semibold text-slate-200 transition hover:bg-slate-700"
        >
          <Trash2 className="h-3.5 w-3.5" />
          Clear
        </button>
      </div>
    </header>
  );
}
