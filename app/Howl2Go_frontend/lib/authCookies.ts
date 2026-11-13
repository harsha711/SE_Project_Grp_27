// Secure only when the browser reached us over HTTPS: browsers drop Secure cookies set over plain
// HTTP, which is how the K3s ingress serves the app today. Traefik sets X-Forwarded-Proto; a client
// spoofing it only changes the flag on its own cookie.
export function authCookieOptions(req: Request, maxAge: number) {
  // || so an empty header falls back to the URL; schemes are case-insensitive
  const proto = (req.headers.get("x-forwarded-proto")?.split(",")[0].trim() || new URL(req.url).protocol.replace(":", "")).toLowerCase();
  return { httpOnly: true, secure: proto === "https", sameSite: "lax" as const, path: "/", maxAge };
}

export const ACCESS_TOKEN_MAX_AGE = 60 * 60 * 24 * 7; // 7 days
export const REFRESH_TOKEN_MAX_AGE = 60 * 60 * 24 * 30; // 30 days
