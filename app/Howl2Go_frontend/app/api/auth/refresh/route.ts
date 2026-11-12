import { cookies } from "next/headers";
import { authCookieOptions, ACCESS_TOKEN_MAX_AGE } from "@/lib/authCookies";

export async function POST(req: Request) {
  const cookieStore = await cookies();
  const refreshToken = cookieStore.get("refreshToken")?.value;

  const res = await fetch(`${process.env.BACKEND_URL}/api/users/refresh-token`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refreshToken })
  });

  const data = await res.json();
  if (!res.ok) return new Response(JSON.stringify(data), { status: 401 });

  cookieStore.set("accessToken", data.data.accessToken, authCookieOptions(req, ACCESS_TOKEN_MAX_AGE));

  return Response.json({ success: true });
}
