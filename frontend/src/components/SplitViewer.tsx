"use client";

import { useEffect, useRef, useState, useCallback } from "react";
import { useJobStore } from "@/store/jobStore";
import { watchJob, getJob, fetchArtifactBlob } from "@/lib/api";
import Model3D from "./Model3D";
import ScaleWarningBanner from "./ScaleWarningBanner";

interface LoadedStep {
  kind: string;
  label: string;
  blobUrl: string;
}

export default function SplitViewer() {
  const { currentJob, updateJob, reset } = useJobStore();
  const wsRef = useRef<WebSocket | null>(null);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const [glbUrl, setGlbUrl] = useState<string | null>(null);
  const [progress, setProgress] = useState(0);
  const [log, setLog] = useState<string[]>([]);
  const [rightTab, setRightTab] = useState<"3d" | "steps">("3d");
  const [pipelineSteps, setPipelineSteps] = useState<LoadedStep[]>([]);
  const [stepIdx, setStepIdx] = useState(0);

  const addLog = useCallback((msg: string) => {
    setLog((l) => [...l.slice(-49), msg]);
  }, []);

  // 잡 완료 처리: GET /api/jobs/{id} → artifact_url에서 GLB 로드
  const handleDone = useCallback(async (jobId: string) => {
    try {
      const data = await getJob(jobId);
      const runs = (data.runs as Record<string, unknown>[]) || [];
      const doneRun = runs.find((r) => r.artifact_url);
      if (doneRun?.artifact_url) {
        const url = doneRun.artifact_url as string;
        const blobUrl = await fetchArtifactBlob(url);
        setGlbUrl(blobUrl);
        addLog("GLB 로드 완료");
      } else {
        addLog("artifact_url 없음");
      }

      // 파이프라인 단계별 이미지 로드
      const rawSteps = (doneRun?.pipeline_steps as Array<{ kind: string; url: string; label: string }>) || [];
      if (rawSteps.length > 0) {
        const loaded: LoadedStep[] = [];
        for (const step of rawSteps) {
          try {
            const blobUrl = await fetchArtifactBlob(step.url);
            loaded.push({ kind: step.kind, label: step.label, blobUrl });
          } catch {
            /* 개별 실패는 건너뜀 */
          }
        }
        if (loaded.length > 0) {
          setPipelineSteps(loaded);
          setStepIdx(0);
          addLog(`전처리 단계 ${loaded.length}개 로드 완료`);
        }
      }

      updateJob({ status: "done" });
      setProgress(100);
    } catch (e) {
      addLog(`완료 처리 실패: ${e}`);
      updateJob({ status: "done" });
      setProgress(100);
    }
  }, [updateJob, addLog]);


  useEffect(() => {
    if (!currentJob) return;
    if (currentJob.status === "done" || currentJob.status === "failed") return;

    const jobId = currentJob.job_id;
    let finished = false;

    const finish = async (status: "done" | "failed") => {
      if (finished) return;
      finished = true;
      if (pollRef.current) clearInterval(pollRef.current);
      if (wsRef.current) wsRef.current.close();
      if (status === "done") {
        await handleDone(jobId);
      } else {
        updateJob({ status: "failed" });
      }
    };

    // 폴링 (2초마다 GET /api/jobs/{id})
    pollRef.current = setInterval(async () => {
      try {
        const data = await getJob(jobId);
        const status = data.status as string;
        if (status === "done") {
          await finish("done");
        } else if (status === "failed") {
          await finish("failed");
        } else if (status === "running" && progress < 80) {
          setProgress((p) => Math.min(p + 10, 80));
        }
      } catch { /* 폴링 실패 무시 */ }
    }, 2000);

    // WebSocket (run.started / run.done 이벤트)
    try {
      const ws = watchJob(
        jobId,
        async (data) => {
          const type = data.type as string | undefined;
          addLog(`WS: ${type ?? JSON.stringify(data).slice(0, 60)}`);
          if (type === "run.started") {
            setProgress(20);
            updateJob({ status: "running" });
          } else if (type === "run.done") {
            await finish("done");
          } else if (type === "run.failed") {
            await finish("failed");
          }
        },
        () => addLog("WS 연결 실패 — 폴링으로 대기 중")
      );
      wsRef.current = ws;
    } catch {
      addLog("WS 지원 안됨 — 폴링으로 대기 중");
    }

    return () => {
      if (pollRef.current) clearInterval(pollRef.current);
      if (wsRef.current) wsRef.current.close();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentJob?.job_id]);

  if (!currentJob) return null;

  const isDone = currentJob.status === "done";
  const isFailed = currentJob.status === "failed";
  const isRunning = !isDone && !isFailed;

  return (
    <div className="flex flex-col h-full">
      {/* 경고 배너 */}
      {currentJob.warnings && currentJob.warnings.length > 0 && (
        <ScaleWarningBanner
          warnings={currentJob.warnings}
          scaleFactor={currentJob.scale_factor}
          trackUsed={currentJob.track_used}
        />
      )}

      {/* 2분할 뷰어 */}
      <div className="flex flex-1 overflow-hidden">
        {/* 왼쪽: 원본 도면 */}
        <div className="w-1/2 border-r border-ff-border relative bg-ff-panel flex items-center justify-center overflow-auto">
          <span className="absolute top-2 left-3 text-xs text-gray-500 uppercase tracking-wider z-10">
            원본 도면
          </span>
          {currentJob.source_url ? (
            <img
              src={currentJob.source_url}
              alt="원본 도면"
              className="max-w-full max-h-full object-contain"
            />
          ) : (
            <div className="text-gray-500 text-sm">도면 미리보기 없음</div>
          )}
        </div>

        {/* 오른쪽: 3D 뷰어 + 전처리 단계 탭 */}
        <div className="w-1/2 relative bg-[#0d0d1a] flex flex-col overflow-hidden">
          {/* 탭 헤더 (완료 후에만 표시) */}
          {isDone && (
            <div className="flex border-b border-ff-border shrink-0">
              <button
                onClick={() => setRightTab("3d")}
                className={`px-4 py-2 text-xs font-semibold uppercase tracking-wider transition ${
                  rightTab === "3d"
                    ? "text-white border-b-2 border-ff-accent"
                    : "text-gray-500 hover:text-gray-300"
                }`}
              >
                3D 메쉬
              </button>
              {pipelineSteps.length > 0 && (
                <button
                  onClick={() => setRightTab("steps")}
                  className={`px-4 py-2 text-xs font-semibold uppercase tracking-wider transition ${
                    rightTab === "steps"
                      ? "text-white border-b-2 border-ff-accent"
                      : "text-gray-500 hover:text-gray-300"
                  }`}
                >
                  전처리 단계 ({pipelineSteps.length})
                </button>
              )}
            </div>
          )}

          {/* 진행 중 */}
          {!isDone && !isFailed && (
            <div className="flex-1 flex items-center justify-center">
              <div className="flex flex-col items-center gap-4 text-gray-400 text-sm">
                <div className="w-48 h-2 bg-ff-border rounded-full overflow-hidden">
                  <div
                    className="h-full bg-ff-accent progress-bar"
                    style={{ width: `${progress}%` }}
                  />
                </div>
                <span>{progress}% — 처리 중…</span>
              </div>
            </div>
          )}

          {/* 실패 */}
          {isFailed && (
            <div className="flex-1 flex items-center justify-center text-red-400 text-sm">
              변환 실패
            </div>
          )}

          {/* 완료: 3D 탭 */}
          {isDone && rightTab === "3d" && (
            <div className="flex-1 relative overflow-hidden">
              {glbUrl ? (
                <Model3D url={glbUrl} />
              ) : (
                <div className="flex items-center justify-center h-full text-gray-500 text-sm">
                  GLB 없음
                </div>
              )}
            </div>
          )}

          {/* 완료: 전처리 단계 탭 */}
          {isDone && rightTab === "steps" && pipelineSteps.length > 0 && (
            <div className="flex-1 flex flex-col overflow-hidden">
              {/* 단계 이미지 */}
              <div className="flex-1 relative overflow-hidden bg-black">
                <img
                  key={pipelineSteps[stepIdx]?.kind}
                  src={pipelineSteps[stepIdx]?.blobUrl}
                  alt={pipelineSteps[stepIdx]?.label}
                  className="w-full h-full object-contain"
                />
              </div>

              {/* 네비게이션 바 */}
              <div className="shrink-0 flex items-center justify-between px-4 py-2 bg-black/50 border-t border-ff-border">
                <button
                  onClick={() => setStepIdx((i) => Math.max(0, i - 1))}
                  disabled={stepIdx === 0}
                  className="px-3 py-1 text-sm rounded border border-ff-border hover:bg-ff-border disabled:opacity-30 disabled:cursor-not-allowed transition"
                >
                  ◀
                </button>
                <div className="text-center">
                  <span className="text-sm font-semibold text-white">
                    {pipelineSteps[stepIdx]?.label}
                  </span>
                  <span className="ml-2 text-xs text-gray-500">
                    {stepIdx + 1} / {pipelineSteps.length}
                  </span>
                </div>
                <button
                  onClick={() => setStepIdx((i) => Math.min(pipelineSteps.length - 1, i + 1))}
                  disabled={stepIdx === pipelineSteps.length - 1}
                  className="px-3 py-1 text-sm rounded border border-ff-border hover:bg-ff-border disabled:opacity-30 disabled:cursor-not-allowed transition"
                >
                  ▶
                </button>
              </div>

              {/* 썸네일 스트립 */}
              <div className="shrink-0 flex gap-1 px-3 py-2 overflow-x-auto bg-black/30 border-t border-ff-border">
                {pipelineSteps.map((step, i) => (
                  <button
                    key={step.kind}
                    onClick={() => setStepIdx(i)}
                    className={`shrink-0 flex flex-col items-center gap-1 rounded p-1 transition ${
                      i === stepIdx
                        ? "ring-2 ring-ff-accent bg-white/10"
                        : "opacity-60 hover:opacity-100"
                    }`}
                  >
                    <img
                      src={step.blobUrl}
                      alt={step.label}
                      className="w-16 h-12 object-cover rounded"
                    />
                    <span className="text-[10px] text-gray-400 w-16 text-center leading-tight truncate">
                      {step.label}
                    </span>
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* 탭이 없는 경우 레이블 */}
          {!isDone && !isFailed && (
            <span className="absolute top-2 left-3 text-xs text-gray-500 uppercase tracking-wider z-10">
              3D 메쉬
            </span>
          )}
        </div>
      </div>

      {/* 하단 툴바 */}
      <div className="flex items-center justify-between px-4 py-2 border-t border-ff-border bg-ff-panel text-xs text-gray-400">
        <div className="flex gap-4">
          <span>상태: <b className="text-gray-200">{currentJob.status}</b></span>
          {currentJob.track_used && (
            <span>트랙: <b className="text-gray-200">{currentJob.track_used}</b></span>
          )}
          {currentJob.scale_factor && (
            <span>
              스케일: <b className="text-gray-200">{currentJob.scale_factor.toFixed(4)} px/mm</b>
            </span>
          )}
        </div>
        <div className="flex gap-2">
          {isDone && glbUrl && (
            <a
              href={glbUrl}
              download="floor_plan.glb"
              className="px-3 py-1 bg-ff-accent text-white rounded hover:bg-red-500 transition"
            >
              .glb 다운로드
            </a>
          )}
          <button
            onClick={reset}
            className="px-3 py-1 border border-ff-border rounded hover:bg-ff-border transition"
          >
            새 도면
          </button>
        </div>
      </div>

      {/* 로그 (개발용, 접을 수 있음) */}
      <details className="border-t border-ff-border bg-black/40 text-xs text-gray-500 max-h-24 overflow-y-auto px-3 py-1">
        <summary className="cursor-pointer select-none text-gray-600">로그</summary>
        {log.map((l, i) => (
          <div key={i}>{l}</div>
        ))}
      </details>
    </div>
  );
}
