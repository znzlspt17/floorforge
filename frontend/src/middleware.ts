import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";

async function computeToken(password: string): Promise<string> {
  const encoder = new TextEncoder();
  const data = encoder.encode(password + ":floorforge-admin");
  const hash = await crypto.subtle.digest("SHA-256", data);
  return Array.from(new Uint8Array(hash))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

export async function middleware(request: NextRequest) {
  const { pathname } = request.nextUrl;

  // 로그인 페이지는 통과
  if (pathname === "/admin/login") {
    return NextResponse.next();
  }

  const password = process.env.ADMIN_PASSWORD || "";

  // ADMIN_PASSWORD 미설정 시 개발 모드 (통과)
  if (!password) {
    return NextResponse.next();
  }

  const token = request.cookies.get("admin_token")?.value;
  const expected = await computeToken(password);

  if (token === expected) {
    return NextResponse.next();
  }

  return NextResponse.redirect(new URL("/admin/login", request.url));
}

export const config = {
  matcher: ["/admin/:path*"],
};
