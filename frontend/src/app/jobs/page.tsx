"use client";

import { useEffect, useState, useCallback } from "react";
import Link from "next/link";
import { listJobs, fetchArtifactBlob } from "@/lib/api";
import dynamic from "next/dynamic";

const Model3D = dynamic(() => import("@/components/Model3D"), { ssr: false });

type PipelineStep = {
  kind: string;
  url: string;
  label: string;
};

type LoadedStep = {
  kind: string;
  label: string;
  blobUrl: string;
};

type Run = {
  model_id: string;
  elapsed_ms: number | null;
  artifact_url: string | null;
  error: string | null;
  pipeline_steps?: PipelineStep[];
};

type JobRow = {
  id: string;
  status: string;
  created_at: string;
  runs: Run[];
};

const STATUS_COLOR: Record<string, string> = {
  done: "text-green-400",
  failed: "text-red-400",
  running: "text-yellow-400",
  queued: "text-blue-400",
};

function fmt(ms: number | null) {
  if (ms == null) return "—";
  if (ms < 1000) return `${ms}ms`;
  return `${(ms / 1000).toFixed(1)}s`;
}

function fmtDate(iso: string) {
  return new Date(iso).toLocaleString("ko-KR", { timeZone: "Asia/Seoul" });
}

function GlbModal({
  jobId,
  artifactUrl,
  pipelineStepDefs,
  onClose,
}: {
  jobId: string;
  artifactUrl: string;
  pipelineStepDefs?: PipelineStep[];
  onClose: () => void;
}) {
  const [blobUrl, setBlobUrl] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [tab, setTab] = useState<"3d" | "steps">("3d");
  const [steps, setSteps] = useState<LoadedStep[]>([]);
  const [stepIdx, setStepIdx] = useState(0);

  useEffect(() => {
    let revoke: string | null = null;
    fetchArtifactBlob(artifactUrl)
      .then((url) => { revoke = url; setBlobUrl(url); })
      .catch((e) => setLoadError(String(e)));
    return () => { if (revoke) URL.revokeObjectURL(revoke); };
  }, [artifactUrl]);

  useEffect(() => {
    if (!pipelineStepDefs || pipelineStepDefs.length === 0) return;
    const load = async () => {
      const loaded: LoadedStep[] = [];
      for (const s of pipelineStepDefs) {
        try {
          const url = await fetchArtifactBlob(s.url);
          loaded.push({ kind: s.kind, label: s.label, blobUrl: url });
        } catch { /* 개별 실패 건너뜀 */ }
      }
      if (loaded.length > 0) { setSteps(loaded); setStepIdx(0); }
    };
    load();
  }, [pipelineStepDefs]);

  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
      if (e.key === "ArrowRight" && tab === "steps") setStepIdx((i) => Math.min(steps.length - 1, i + 1));
      if (e.key === "ArrowLeft" && tab === "steps") setStepIdx((i) => Math.max(0, i - 1));
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [onClose, tab, steps.length]);

  const apiBase = process.env.NEXT_PUBLIC_API_BASE || "http://localhost:18081";

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/80"
      onClick={onClose}
    >
      <div
        className="relative w-[90vw] h-[85vh] bg-[#0d0d1a] rounded-lg border border-ff-border flex flex-col overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* 헤더 */}
        <div className="flex items-center justify-between px-4 py-2 border-b border-ff-border bg-ff-panel shrink-0">
          <span className="text-xs text-gray-400 font-mono">{jobId}</span>
          <div className="flex items-center gap-3">
            <a
              href={`${apiBase}${artifactUrl}`}
              download="floor_plan.glb"
              className="text-xs px-3 py-1 bg-ff-accent text-white rounded hover:bg-red-500 transition"
            >
              .glb 다운로드
            </a>
            <button onClick={onClose} className="text-gray-400 hover:text-white text-lg leading-none px-1">✕</button>
          </div>
        </div>

        {/* 탭 */}
        <div className="flex border-b border-ff-border shrink-0">
          <button
            onClick={() => setTab("3d")}
            className={`px-5 py-2 text-xs font-semibold uppercase tracking-wider transition ${
              tab === "3d" ? "text-white border-b-2 border-ff-accent" : "text-gray-500 hover:text-gray-300"
            }`}
          >
            3D 메쉬
          </button>
          {steps.length > 0 && (
            <button
              onClick={() => setTab("steps")}
              className={`px-5 py-2 text-xs font-semibold uppercase tracking-wider transition ${
                tab === "steps" ? "text-white border-b-2 border-ff-accent" : "text-gray-500 hover:text-gray-300"
              }`}
            >
              전처리 단계 ({steps.length})
            </button>
          )}
          {steps.length === 0 && pipelineStepDefs && pipelineStepDefs.length > 0 && (
            <span className="px-5 py-2 text-xs text-gray-600">전처리 로드 중…</span>
          )}
        </div>

        {/* 3D 탭 */}
        {tab === "3d" && (
          <div className="flex-1 relative overflow-hidden">
            {loadError && (
              <div className="absolute inset-0 flex items-center justify-center text-red-400 text-sm">{loadError}</div>
            )}
            {!blobUrl && !loadError && (
              <div className="absolute inset-0 flex items-center justify-center text-gray-500 text-sm">GLB 로드 중…</div>
            )}
            {blobUrl && <Model3D url={blobUrl} />}
          </div>
        )}

        {/* 전처리 탭 */}
        {tab === "steps" && steps.length > 0 && (
          <div className="flex-1 flex flex-col overflow-hidden">
            <div className="flex-1 relative overflow-hidden bg-black">
              <img
                key={steps[stepIdx]?.kind}
                src={steps[stepIdx]?.blobUrl}
                alt={steps[stepIdx]?.label}
                className="w-full h-full object-contain"
              />
            </div>
            <div className="shrink-0 flex items-center justify-between px-4 py-2 bg-black/50 border-t border-ff-border">
              <button
                onClick={() => setStepIdx((i) => Math.max(0, i - 1))}
                disabled={stepIdx === 0}
                className="px-3 py-1 text-sm rounded border border-ff-border hover:bg-ff-border disabled:opacity-30 disabled:cursor-not-allowed transition"
              >◀</button>
              <div className="text-center">
                <span className="text-sm font-semibold text-white">{steps[stepIdx]?.label}</span>
                <span className="ml-2 text-xs text-gray-500">{stepIdx + 1} / {steps.length}</span>
              </div>
              <button
                onClick={() => setStepIdx((i) => Math.min(steps.length - 1, i + 1))}
                disabled={stepIdx === steps.length - 1}
                className="px-3 py-1 text-sm rounded border border-ff-border hover:bg-ff-border disabled:opacity-30 disabled:cursor-not-allowed transition"
              >▶</button>
            </div>
            <div className="shrink-0 flex gap-1 px-3 py-2 overflow-x-auto bg-black/30 border-t border-ff-border">
              {steps.map((s, i) => (
                <button
                  key={s.kind}
                  onClick={() => setStepIdx(i)}
                  className={`shrink-0 flex flex-col items-center gap-1 rounded p-1 transition ${
                    i === stepIdx ? "ring-2 ring-ff-accent bg-white/10" : "opacity-60 hover:opacity-100"
                  }`}
                >
                  <img src={s.blobUrl} alt={s.label} className="w-16 h-12 object-cover rounded" />
                  <span className="text-[10px] text-gray-400 w-16 text-center leading-tight truncate">{s.label}</span>
                </button>
              ))}
            </div>
          </div>
        )}

        {/* 하단 힌트 */}
        <div className="px-4 py-1 border-t border-ff-border bg-ff-panel text-[10px] text-gray-600 shrink-0">
          {tab === "3d"
            ? "드래그: 회전 | 스크롤: 줌 | 우클릭 드래그: 이동 | ESC: 닫기"
            : "◀ ▶ 키 또는 버튼으로 이동 | ESC: 닫기"}
        </div>
      </div>
    </div>
  );
}

export default function JobsPage() {
  const [jobs, setJobs] = useState<JobRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [pageError, setPageError] = useState<string | null>(null);
  const [modal, setModal] = useState<{ jobId: string; artifactUrl: string; pipelineSteps?: PipelineStep[] } | null>(null);

  const load = useCallback(async () => {
    try {
      const data = await listJobs();
      setJobs(data as JobRow[]);
      setPageError(null);
    } catch (e) {
      setPageError(String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  return (
    <div className="p-6 max-w-6xl mx-auto">
      {modal && (
        <GlbModal
          jobId={modal.jobId}
          artifactUrl={modal.artifactUrl}
          pipelineStepDefs={modal.pipelineSteps}
          onClose={() => setModal(null)}
        />
      )}

      <div className="flex items-center justify-between mb-6">
        <h1 className="text-xl font-bold">잡 목록</h1>
        <button
          onClick={load}
          className="px-3 py-1 text-xs border border-ff-border rounded hover:bg-ff-border transition"
        >
          새로고침
        </button>
      </div>

      {loading && <div className="text-gray-400 text-sm">불러오는 중…</div>}
      {pageError && <div className="text-red-400 text-sm">{pageError}</div>}

      {!loading && !pageError && (
        <div className="overflow-x-auto">
          <table className="w-full text-sm border-collapse">
            <thead>
              <tr className="border-b border-ff-border text-gray-400 text-left">
                <th className="py-2 pr-4 font-medium">Job ID</th>
                <th className="py-2 pr-4 font-medium">상태</th>
                <th className="py-2 pr-4 font-medium">모델</th>
                <th className="py-2 pr-4 font-medium">처리 시간</th>
                <th className="py-2 pr-4 font-medium">생성일</th>
                <th className="py-2 font-medium">보기</th>
              </tr>
            </thead>
            <tbody>
              {jobs.map((job) => {
                const run = job.runs?.[0];
                const canView = job.status === "done" && !!run?.artifact_url;
                return (
                  <tr
                    key={job.id}
                    className={`border-b border-ff-border/40 transition ${
                      canView
                        ? "cursor-pointer hover:bg-ff-panel/70"
                        : "hover:bg-ff-panel/30"
                    }`}
                    onClick={() => {
                      if (canView) {
                        setModal({
                          jobId: job.id,
                          artifactUrl: run!.artifact_url!,
                          pipelineSteps: run!.pipeline_steps,
                        });
                      }
                    }}
                  >
                    <td className="py-2 pr-4 font-mono text-xs text-gray-400">
                      {job.id.slice(0, 8)}…
                      <span className="block text-gray-600 text-[10px]">{job.id}</span>
                    </td>
                    <td className="py-2 pr-4">
                      <span
                        className={`font-semibold ${
                          STATUS_COLOR[job.status] ?? "text-gray-300"
                        }`}
                      >
                        {job.status}
                      </span>
                    </td>
                    <td className="py-2 pr-4 text-gray-300">{run?.model_id ?? "—"}</td>
                    <td className="py-2 pr-4 text-gray-300">
                      {fmt(run?.elapsed_ms ?? null)}
                    </td>
                    <td className="py-2 pr-4 text-gray-400 text-xs">
                      {fmtDate(job.created_at)}
                    </td>
                    <td className="py-2">
                      {canView ? (
                        <span className="text-ff-accent text-xs font-medium">🔍 3D 보기</span>
                      ) : run?.error ? (
                        <span className="text-red-400 text-xs" title={run.error}>
                          오류
                        </span>
                      ) : (
                        <span className="text-gray-600 text-xs">—</span>
                      )}
                    </td>
                  </tr>
                );
              })}
              {jobs.length === 0 && (
                <tr>
                  <td colSpan={6} className="py-8 text-center text-gray-500">
                    잡이 없습니다.{" "}
                    <Link href="/" className="text-ff-accent hover:underline">
                      도면 업로드
                    </Link>
                  </td>
                </tr>
              )}
            </tbody>
          </table>
          {jobs.some((j) => j.status === "done") && (
            <p className="mt-3 text-xs text-gray-600">
              행을 클릭하면 3D 미리보기가 열립니다.
            </p>
          )}
        </div>
      )}
    </div>
  );
}
