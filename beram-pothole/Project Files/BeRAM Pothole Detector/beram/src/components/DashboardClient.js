"use client";

import dynamic from "next/dynamic";
import { useState } from "react";
import { Header } from "@/components/Header";
import { ReportsFeed } from "@/components/ReportsFeed";
import { UploadTester } from "@/components/UploadTester";
import { useRoadReports } from "@/hooks/useRoadReports";

const RoadMap = dynamic(() => import("@/components/RoadMap"), {
  ssr: false,
  loading: () => (
    <div className="flex h-[76vh] min-h-[420px] items-center justify-center rounded-xl border border-slate-800 bg-slate-900 text-sm text-slate-400">
      Loading map...
    </div>
  ),
});

export function DashboardClient() {
  const { reports, wsStatus, wsCloseCode, error, clearAll } = useRoadReports();
  const [selectedReportId, setSelectedReportId] = useState(null);

  return (
    <div className="min-h-screen bg-slate-950 text-slate-50 antialiased">
      <Header
        reports={reports}
        wsStatus={wsStatus}
        wsCloseCode={wsCloseCode}
        onClear={() => {
          setSelectedReportId(null);
          void clearAll();
        }}
      />

      {error && (
        <div className="mx-4 mt-3 rounded-lg border border-red-800 bg-red-950/60 px-4 py-2 text-xs text-red-200">
          {error} — confirm FastAPI is running on port 8000.
        </div>
      )}

      <main className="grid grid-cols-1 gap-4 p-4 lg:grid-cols-[2fr_1fr]">
        <RoadMap reports={reports} selectedReportId={selectedReportId} />

        <aside className="flex max-h-[76vh] flex-col gap-4 overflow-y-auto rounded-xl border border-slate-800 bg-slate-900 p-4">
          <UploadTester />
          <ReportsFeed
            reports={reports}
            selectedReportId={selectedReportId}
            onSelect={setSelectedReportId}
          />
        </aside>
      </main>
    </div>
  );
}
