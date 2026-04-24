import type { Metadata } from "next";
import Link from "next/link";
import "./globals.css";

export const metadata: Metadata = {
  title: "FloorForge — 도면 → 3D 변환",
  description: "건축 평면도를 3D 메쉬로 변환합니다",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="ko">
      <body className="bg-ff-bg text-ff-text min-h-screen flex flex-col">
        <nav className="flex items-center gap-6 px-6 py-2 border-b border-ff-border bg-ff-panel text-sm">
          <span className="font-bold text-ff-accent mr-2">FloorForge</span>
          <Link href="/" className="text-gray-300 hover:text-white transition">변환</Link>
          <Link href="/jobs" className="text-gray-300 hover:text-white transition">잡 목록</Link>
          <Link href="/admin" className="text-gray-300 hover:text-white transition">관리자</Link>
        </nav>
        <div className="flex-1">{children}</div>
      </body>
    </html>
  );
}
