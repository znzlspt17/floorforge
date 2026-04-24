"use client";

import SplitViewer from "@/components/SplitViewer";
import UploadPanel from "@/components/UploadPanel";
import { useJobStore } from "@/store/jobStore";

export default function HomePage() {
  const { currentJob } = useJobStore();

  return (
    <div className="flex flex-col" style={{ height: "calc(100vh - 37px)" }}>
      {/* 헤더 */}
      <header className="flex items-center justify-between px-6 py-2 border-b border-ff-border bg-ff-panel">
        <span className="text-xs text-gray-400">도면 → 3D 변환</span>
        {currentJob && (
          <span className="text-xs px-2 py-1 rounded bg-ff-border text-gray-300">
            job: {currentJob.job_id.slice(0, 8)}…
          </span>
        )}
      </header>

      {/* 본문 */}
      <main className="flex-1 overflow-hidden">
        {currentJob ? (
          <SplitViewer />
        ) : (
          <div className="flex items-center justify-center h-full">
            <UploadPanel />
          </div>
        )}
      </main>
    </div>
  );
}
