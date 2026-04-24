"use client";

import { useCallback, useRef, useState } from "react";
import { submitJob } from "@/lib/api";
import { useJobStore } from "@/store/jobStore";

type TrackHint = "auto" | "cad" | "sketch";

export default function UploadPanel() {
  const { setJob } = useJobStore();
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [trackHint, setTrackHint] = useState<TrackHint>("auto");
  const [wallHeight, setWallHeight] = useState(2700);
  const fileRef = useRef<HTMLInputElement>(null);

  const handleFile = useCallback(
    async (file: File) => {
      if (!file) return;
      const allowed = ["image/png", "image/jpeg", "application/pdf"];
      if (!allowed.includes(file.type)) {
        setError("PNG, JPG, PDF 파일만 지원합니다.");
        return;
      }
      setError(null);
      setUploading(true);
      try {
        const { job_id } = await submitJob(file, {
          trackHint: trackHint === "auto" ? undefined : trackHint,
          wallHeightMm: wallHeight,
        });
        setJob({
          job_id,
          status: "queued",
          runs: [],
          source_url: URL.createObjectURL(file),
        });
      } catch (e: unknown) {
        setError(e instanceof Error ? e.message : "업로드 실패");
      } finally {
        setUploading(false);
      }
    },
    [trackHint, wallHeight, setJob]
  );

  const onDrop = useCallback(
    (e: React.DragEvent) => {
      e.preventDefault();
      setDragging(false);
      const file = e.dataTransfer.files[0];
      if (file) handleFile(file);
    },
    [handleFile]
  );

  return (
    <div className="w-full max-w-lg space-y-5 px-4">
      <h1 className="text-2xl font-bold text-center">도면 업로드</h1>
      <p className="text-center text-gray-400 text-sm">
        PNG · JPG · PDF 평면도를 올리면 3D .glb 파일로 변환합니다
      </p>

      {/* 드롭존 */}
      <div
        className={`border-2 border-dashed rounded-xl p-10 text-center cursor-pointer transition
          ${dragging ? "border-ff-accent bg-ff-accent/5" : "border-ff-border hover:border-ff-accent/50"}`}
        onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        onClick={() => fileRef.current?.click()}
      >
        <div className="text-4xl mb-3">📐</div>
        <p className="text-gray-300">파일을 드래그하거나 클릭하여 선택</p>
        <p className="text-xs text-gray-500 mt-1">최대 50 MB</p>
        <input
          ref={fileRef}
          type="file"
          accept=".png,.jpg,.jpeg,.pdf"
          className="hidden"
          onChange={(e) => e.target.files?.[0] && handleFile(e.target.files[0])}
        />
      </div>

      {/* 옵션 */}
      <div className="grid grid-cols-2 gap-4">
        <div>
          <label className="block text-xs text-gray-400 mb-1">도면 유형</label>
          <select
            className="w-full bg-ff-panel border border-ff-border rounded px-3 py-2 text-sm text-gray-200 focus:outline-none focus:border-ff-accent"
            value={trackHint}
            onChange={(e) => setTrackHint(e.target.value as TrackHint)}
          >
            <option value="auto">자동 감지</option>
            <option value="cad">CAD 도면</option>
            <option value="sketch">손 그림</option>
          </select>
        </div>
        <div>
          <label className="block text-xs text-gray-400 mb-1">벽 높이 (mm)</label>
          <input
            type="number"
            min={1500}
            max={5000}
            step={100}
            value={wallHeight}
            onChange={(e) => setWallHeight(Number(e.target.value))}
            className="w-full bg-ff-panel border border-ff-border rounded px-3 py-2 text-sm text-gray-200 focus:outline-none focus:border-ff-accent"
          />
        </div>
      </div>

      {/* 업로드 버튼 */}
      <button
        className="w-full bg-ff-accent text-white rounded-lg py-3 font-semibold hover:bg-red-500 transition disabled:opacity-50 disabled:cursor-not-allowed"
        disabled={uploading}
        onClick={() => fileRef.current?.click()}
      >
        {uploading ? "업로드 중…" : "변환 시작"}
      </button>

      {error && (
        <p className="text-red-400 text-sm text-center">{error}</p>
      )}
    </div>
  );
}
