const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE || "http://localhost:18081";
const API_KEY = process.env.NEXT_PUBLIC_API_KEY || "";

function headers(extra?: HeadersInit): HeadersInit {
  return {
    ...(API_KEY ? { "X-API-Key": API_KEY } : {}),
    ...extra,
  };
}

/** 도면 파일을 업로드하고 job을 제출합니다. */
export async function submitJob(
  file: File,
  opts: { trackHint?: string; wallHeightMm?: number } = {}
): Promise<{ job_id: string }> {
  const form = new FormData();
  form.append("file", file);
  form.append("adapter", "blueprint");
  if (opts.trackHint) form.append("track_hint", opts.trackHint);
  if (opts.wallHeightMm)
    form.append("wall_height_mm", String(opts.wallHeightMm));

  const res = await fetch(`${API_BASE}/api/jobs`, {
    method: "POST",
    headers: headers() as Record<string, string>,
    body: form,
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(`submitJob failed ${res.status}: ${text}`);
  }
  return res.json();
}

/** job 목록을 조회합니다. */
export async function listJobs(): Promise<Record<string, unknown>[]> {
  const res = await fetch(`${API_BASE}/api/jobs`, {
    headers: headers() as Record<string, string>,
  });
  if (!res.ok) throw new Error(`listJobs failed ${res.status}`);
  return res.json();
}

/** job 상태를 조회합니다. */
export async function getJob(jobId: string): Promise<Record<string, unknown>> {
  const res = await fetch(`${API_BASE}/api/jobs/${jobId}`, {
    headers: headers() as Record<string, string>,
  });
  if (!res.ok) throw new Error(`getJob failed ${res.status}`);
  return res.json();
}

/** 시스템 헬스 (워커 포함) */
export async function getHealth(): Promise<Record<string, unknown>> {
  const res = await fetch(`${API_BASE}/api/health`);
  if (!res.ok) throw new Error(`health failed ${res.status}`);
  return res.json();
}

/** WebSocket으로 job 실시간 구독 */
export function watchJob(
  jobId: string,
  onMessage: (data: Record<string, unknown>) => void,
  onError?: (e: Event) => void
): WebSocket {
  const wsBase = API_BASE.replace(/^http/, "ws");
  const ws = new WebSocket(`${wsBase}/api/ws/jobs/${jobId}`);
  ws.onmessage = (e) => {
    try {
      onMessage(JSON.parse(e.data));
    } catch {
      /* 무시 */
    }
  };
  if (onError) ws.onerror = onError;
  return ws;
}

/** job을 삭제합니다 (관리자 전용) */
export async function deleteJob(jobId: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/jobs/${jobId}`, {
    method: "DELETE",
    headers: headers() as Record<string, string>,
  });
  if (!res.ok && res.status !== 204) {
    const text = await res.text();
    throw new Error(`deleteJob failed ${res.status}: ${text}`);
  }
}

/** 아티팩트 Blob URL 반환 */
export async function fetchArtifactBlob(url: string): Promise<string> {
  const isExternal = url.startsWith("http");
  const fetchUrl = isExternal ? url : `${API_BASE}${url}`;
  const res = await fetch(fetchUrl, {
    headers: headers() as Record<string, string>,
  });
  if (!res.ok) throw new Error(`artifact fetch failed ${res.status}`);
  const blob = await res.blob();
  return URL.createObjectURL(blob);
}
