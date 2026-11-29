// A malformed or non-object body is the client's mistake, so it gets a 400 instead of the 500 an uncaught req.json() gives.
export async function readJsonBody(req: Request): Promise<Record<string, unknown> | Response> {
  try {
    const body = await req.json();
    if (body && typeof body === "object" && !Array.isArray(body)) return body;
  } catch {
    // fall through to the 400
  }
  return Response.json({ success: false, message: "Request body must be a JSON object" }, { status: 400 });
}
