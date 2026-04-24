"use client";

interface Props {
  warnings: string[];
  scaleFactor?: number;
  trackUsed?: string;
}

export default function ScaleWarningBanner({ warnings, scaleFactor, trackUsed }: Props) {
  const hasScaleWarn = warnings.some(
    (w) => w.toLowerCase().includes("scale") || w.toLowerCase().includes("스케일")
  );
  const hasFallback = warnings.some(
    (w) => w.toLowerCase().includes("fallback") || w.toLowerCase().includes("sketch_track_fallback")
  );

  return (
    <div className="bg-yellow-900/40 border-b border-yellow-700/50 px-4 py-2 text-xs flex flex-wrap gap-4 items-center text-yellow-300">
      <span className="font-semibold">⚠ 경고</span>
      {hasScaleWarn && (
        <span>
          스케일 자동 감지 실패 — 기본값 사용
          {scaleFactor ? ` (${scaleFactor.toFixed(4)} px/mm)` : ""}
        </span>
      )}
      {hasFallback && (
        <span>
          손그림 트랙 미구현 → CAD 트랙으로 폴백
          {trackUsed ? ` (${trackUsed})` : ""}
        </span>
      )}
      {/* 기타 경고 */}
      {warnings
        .filter((w) => {
          const lw = w.toLowerCase();
          return (
            !lw.includes("scale") &&
            !lw.includes("스케일") &&
            !lw.includes("fallback")
          );
        })
        .map((w, i) => (
          <span key={i}>{w}</span>
        ))}
    </div>
  );
}
