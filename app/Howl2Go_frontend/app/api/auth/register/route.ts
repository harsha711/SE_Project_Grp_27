import { readJsonBody } from "@/lib/readJsonBody";
import { cookies } from "next/headers";
import { authCookieOptions, ACCESS_TOKEN_MAX_AGE, REFRESH_TOKEN_MAX_AGE } from "@/lib/authCookies";

export async function POST(req: Request) {
  const body = await readJsonBody(req);
  if (body instanceof Response) return body;
  const { name, email, password } = body;

  const res = await fetch(`${process.env.BACKEND_URL}/api/users/register`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, email, password })
  });

  const data = await res.json();
  if (!res.ok) {
    return new Response(JSON.stringify(data), { status: res.status });
  }

  const { accessToken, refreshToken } = data.data;

  // Store tokens in httpOnly cookies
  const cookieStore = await cookies();
  cookieStore.set("accessToken", accessToken, authCookieOptions(req, ACCESS_TOKEN_MAX_AGE));
  cookieStore.set("refreshToken", refreshToken, authCookieOptions(req, REFRESH_TOKEN_MAX_AGE));

  return Response.json({ success: true, user: data.data.user });
}
