"use client";

import { useEffect, useState, useCallback } from "react";
import { useRouter } from "next/navigation";
import { getHealth, listJobs, deleteJob } from "@/lib/api";

type Worker = {
  queues: string;
  state: string;
  hostname: string;
  last_heartbeat: string;
};

type HealthData = {
  status: string;
  ts: string;
  components: Record<string, string>;
  workers: Record<string, Worker>;
  gpu_used_mb: Record<string, number>;
};

type JobStats = { done: number; failed: number; running: number; queued: number; total: number };

type JobRow = {
  id: string;
  status: string;
  created_at: string;
  pinned: boolean;
};

const STATE_COLOR: Record<string, string> = {
  idle: "text-green-400",
  busy: "text-yellow-400",
  suspended: "text-gray-500",
};

const COMP_COLOR: Record<string, string> = {
  ok: "text-green-400",
  error: "text-red-400",
};

function ago(iso: string) {
  const diff = Math.round((Date.now() - new Date(iso).getTime()) / 1000);
  if (diff < 60) return `${diff}초 전`;
  if (diff < 3600) return `${Math.round(diff / 60)}분 전`;
  return `${Math.round(diff / 3600)}시간 전`;
}

export default function AdminPage() {
  const [health, setHealth] = useState<HealthData | null>(null);
  const [stats, setStats] = useState<JobStats | null>(null);
  const [jobs, setJobs] = useState<JobRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [lastUpdated, setLastUpdated] = useState<string>("");
  const [deleting, setDeleting] = useState<string | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [bulkDeleting, setBulkDeleting] = useState(false);
  const router = useRouter();

  const load = useCallback(async () => {
    try {
      const [h, jobList] = await Promise.all([getHealth(), listJobs()]);
      setHealth(h as HealthData);

      const s: JobStats = { done: 0, failed: 0, running: 0, queued: 0, total: 0 };
      const rows: JobRow[] = [];
      (jobList as { id: string; status: string; created_at: string; pinned: boolean }[]).forEach((j) => {
        s.total++;
        const k = j.status as keyof Omit<JobStats, "total">;
        if (k in s) s[k]++;
        rows.push({ id: j.id, status: j.status, created_at: j.created_at, pinned: j.pinned });
      });
      setStats(s);
      setJobs(rows);
      setLastUpdated(new Date().toLocaleTimeString("ko-KR"));
      setError(null);
    } catch (e) {
      setError(String(e));
    }
  }, []);

  useEffect(() => {
    load();
    const t = setInterval(load, 10000);
    return () => clearInterval(t);
  }, [load]);

  const handleDelete = async (jobId: string) => {
    if (!confirm(`잡 ${jobId.slice(0, 8)}…을 삭제하시겠습니까?`)) return;
    setDeleting(jobId);
    try {
      await deleteJob(jobId);
      setJobs((prev) => prev.filter((j) => j.id !== jobId));
      setSelected((prev) => { const s = new Set(prev); s.delete(jobId); return s; });
      setStats((prev) => prev ? { ...prev, total: prev.total - 1 } : prev);
    } catch (e) {
      alert(String(e));
    } finally {
      setDeleting(null);
    }
  };

  const handleBulkDelete = async () => {
    const ids = Array.from(selected);
    if (ids.length === 0) return;
    if (!confirm(`선택한 ${ids.length}개의 잡을 삭제하시겠습니까?`)) return;
    setBulkDeleting(true);
    const failed: string[] = [];
    for (const id of ids) {
      try {
        await deleteJob(id);
      } catch {
        failed.push(id);
      }
    }
    const deleted = ids.filter((id) => !failed.includes(id));
    setJobs((prev) => prev.filter((j) => !deleted.includes(j.id)));
    setSelected(new Set(failed));
    setStats((prev) => prev ? { ...prev, total: prev.total - deleted.length } : prev);
    if (failed.length > 0) alert(`${failed.length}개 삭제 실패`);
    setBulkDeleting(false);
  };

  const toggleSelectAll = () => {
    if (selected.size === jobs.length) {
      setSelected(new Set());
    } else {
      setSelected(new Set(jobs.map((j) => j.id)));
    }
  };

  const toggleSelect = (id: string) => {
    setSelected((prev) => {
      const s = new Set(prev);
      s.has(id) ? s.delete(id) : s.add(id);
      return s;
    });
  };

  const handleLogout = async () => {
    await fetch("/api/admin/logout", { method: "POST" });
    router.push("/admin/login");
  };

  const workers = Object.entries(health?.workers ?? {});

  return (
    <div className="p-6 max-w-6xl mx-auto space-y-8">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-bold">관리자 대시보드</h1>
        <div className="flex items-center gap-3">
          {lastUpdated && <span className="text-xs text-gray-500">업데이트: {lastUpdated}</span>}
          <button
            onClick={load}
            className="px-3 py-1 text-xs border border-ff-border rounded hover:bg-ff-border transition"
          >
            새로고침
          </button>
          <button
            onClick={handleLogout}
            className="px-3 py-1 text-xs border border-red-800 text-red-400 rounded hover:bg-red-900/30 transition"
          >
            로그아웃
          </button>
        </div>
      </div>

      {error && <div className="text-red-400 text-sm bg-red-900/20 p-3 rounded">{error}</div>}

      {/* 시스템 상태 */}
      <section>
        <h2 className="text-sm font-semibold text-gray-400 uppercase tracking-wider mb-3">시스템 상태</h2>
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
          {Object.entries(health?.components ?? {}).map(([name, state]) => (
            <div key={name} className="bg-ff-panel border border-ff-border rounded p-3">
              <div className="text-xs text-gray-500 uppercase">{name}</div>
              <div className={`text-lg font-bold mt-1 ${COMP_COLOR[state] ?? "text-gray-300"}`}>{state}</div>
            </div>
          ))}
          <div className="bg-ff-panel border border-ff-border rounded p-3">
            <div className="text-xs text-gray-500 uppercase">워커 수</div>
            <div className="text-lg font-bold mt-1 text-gray-200">{workers.length}</div>
          </div>
          <div className="bg-ff-panel border border-ff-border rounded p-3">
            <div className="text-xs text-gray-500 uppercase">활성 워커</div>
            <div className="text-lg font-bold mt-1 text-yellow-400">
              {workers.filter(([, w]) => w.state === "busy").length}
            </div>
          </div>
        </div>
      </section>

      {/* 잡 통계 */}
      {stats && (
        <section>
          <h2 className="text-sm font-semibold text-gray-400 uppercase tracking-wider mb-3">잡 통계</h2>
          <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
            {(["total", "done", "running", "queued", "failed"] as const).map((k) => (
              <div key={k} className="bg-ff-panel border border-ff-border rounded p-3">
                <div className="text-xs text-gray-500 uppercase">{k}</div>
                <div className={`text-2xl font-bold mt-1 ${
                  k === "done" ? "text-green-400"
                  : k === "failed" ? "text-red-400"
                  : k === "running" ? "text-yellow-400"
                  : k === "queued" ? "text-blue-400"
                  : "text-gray-200"
                }`}>{stats[k]}</div>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* 워커 목록 */}
      <section>
        <h2 className="text-sm font-semibold text-gray-400 uppercase tracking-wider mb-3">워커 목록</h2>
        <div className="overflow-x-auto">
          <table className="w-full text-sm border-collapse">
            <thead>
              <tr className="border-b border-ff-border text-gray-400 text-left">
                <th className="py-2 pr-4 font-medium">ID</th>
                <th className="py-2 pr-4 font-medium">큐</th>
                <th className="py-2 pr-4 font-medium">상태</th>
                <th className="py-2 pr-4 font-medium">호스트</th>
                <th className="py-2 font-medium">마지막 응답</th>
              </tr>
            </thead>
            <tbody>
              {workers.map(([id, w]) => (
                <tr key={id} className="border-b border-ff-border/40 hover:bg-ff-panel/50 transition">
                  <td className="py-2 pr-4 font-mono text-xs text-gray-500">{id.slice(0, 12)}…</td>
                  <td className="py-2 pr-4 text-gray-300 text-xs">{w.queues}</td>
                  <td className="py-2 pr-4">
                    <span className={`font-semibold ${STATE_COLOR[w.state] ?? "text-gray-300"}`}>
                      {w.state}
                    </span>
                  </td>
                  <td className="py-2 pr-4 text-gray-400 text-xs font-mono">{w.hostname}</td>
                  <td className="py-2 text-gray-500 text-xs">{ago(w.last_heartbeat)}</td>
                </tr>
              ))}
              {workers.length === 0 && (
                <tr>
                  <td colSpan={5} className="py-6 text-center text-gray-500">
                    워커 없음
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>

      {/* 잡 목록 */}
      <section>
        <div className="flex items-center justify-between mb-3">
          <h2 className="text-sm font-semibold text-gray-400 uppercase tracking-wider">
            잡 목록 ({jobs.length}개)
          </h2>
          {selected.size > 0 && (
            <button
              onClick={handleBulkDelete}
              disabled={bulkDeleting}
              className="px-3 py-1 text-xs border border-red-700 text-red-400 rounded hover:bg-red-900/30 disabled:opacity-40 transition"
            >
              {bulkDeleting ? `삭제 중…` : `선택 ${selected.size}개 삭제`}
            </button>
          )}
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-sm border-collapse">
            <thead>
              <tr className="border-b border-ff-border text-gray-400 text-left">
                <th className="py-2 pr-3 w-8">
                  <input
                    type="checkbox"
                    checked={jobs.length > 0 && selected.size === jobs.length}
                    ref={(el) => { if (el) el.indeterminate = selected.size > 0 && selected.size < jobs.length; }}
                    onChange={toggleSelectAll}
                    className="cursor-pointer accent-red-500"
                  />
                </th>
                <th className="py-2 pr-4 font-medium">ID</th>
                <th className="py-2 pr-4 font-medium">상태</th>
                <th className="py-2 pr-4 font-medium">생성일시</th>
                <th className="py-2 pr-4 font-medium">핀</th>
                <th className="py-2 font-medium">삭제</th>
              </tr>
            </thead>
            <tbody>
              {jobs.map((job) => (
                <tr
                  key={job.id}
                  className={`border-b border-ff-border/40 hover:bg-ff-panel/50 transition ${
                    selected.has(job.id) ? "bg-red-900/10" : ""
                  }`}
                >
                  <td className="py-2 pr-3">
                    <input
                      type="checkbox"
                      checked={selected.has(job.id)}
                      onChange={() => toggleSelect(job.id)}
                      className="cursor-pointer accent-red-500"
                    />
                  </td>
                  <td className="py-2 pr-4 font-mono text-xs text-gray-400">{job.id.slice(0, 8)}…</td>
                  <td className="py-2 pr-4">
                    <span className={`font-semibold text-xs ${
                      job.status === "done" ? "text-green-400"
                      : job.status === "failed" ? "text-red-400"
                      : job.status === "running" ? "text-yellow-400"
                      : "text-blue-400"
                    }`}>
                      {job.status}
                    </span>
                  </td>
                  <td className="py-2 pr-4 text-gray-400 text-xs">
                    {new Date(job.created_at).toLocaleString("ko-KR", { timeZone: "Asia/Seoul" })}
                  </td>
                  <td className="py-2 pr-4 text-xs">
                    {job.pinned ? <span className="text-yellow-400">📌</span> : <span className="text-gray-600">—</span>}
                  </td>
                  <td className="py-2">
                    <button
                      onClick={() => handleDelete(job.id)}
                      disabled={deleting === job.id || bulkDeleting}
                      className="px-2 py-0.5 text-xs border border-red-800 text-red-400 rounded hover:bg-red-900/30 disabled:opacity-40 transition"
                    >
                      {deleting === job.id ? "삭제 중…" : "삭제"}
                    </button>
                  </td>
                </tr>
              ))}
              {jobs.length === 0 && (
                <tr>
                  <td colSpan={6} className="py-6 text-center text-gray-500">
                    잡 없음
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
