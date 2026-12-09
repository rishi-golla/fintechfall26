import type { NextRequest } from "next/server";

const legacyReads = /^(cases(\/CASE-[A-Za-z0-9-]+)?|claims\/CLM-[A-Za-z0-9-]+(\/documents|\/remits|\/form)?|workspace\/(overview|insights|activity|agents|scoreboard|routing\/CASE-[A-Za-z0-9-]+|cases\/CASE-[A-Za-z0-9-]+\/review|reviews|learning)|reviews\/PROP-0042|stream)$/;
const writes = /^workspace\/(generate|cases\/CASE-[A-Za-z0-9-]+\/retry)$/;
type Context = { params: Promise<{path:string[]}> };

async function proxy(request: NextRequest, context: Context) {
  const path = (await context.params).path.join("/");
  const isWrite = request.method === "POST";
  if (!(isWrite ? writes.test(path) : (legacyReads.test(path) || /^(cases\/CASE-[A-Za-z0-9-]+\/(verification|audit)|workspace\/(reviews|learning))$/.test(path)))) {
    return Response.json({detail:"Unknown workspace endpoint"}, {status:404});
  }
  // Protect local generation and retries against cross-origin browser writes.
  if (isWrite && request.headers.get("origin") && request.headers.get("origin") !== request.nextUrl.origin) {
    return Response.json({detail:"Cross-origin generation is not allowed"}, {status:403});
  }
  const base = process.env.CLAIMFORGE_API_URL ?? "http://127.0.0.1:8000";
  try {
    const upstreamPath = /^(cases(\/CASE-[A-Za-z0-9-]+)?|claims\/CLM-[A-Za-z0-9-]+(\/documents|\/form)?)$/.test(path) ? "workspace/" + path : path;
    const upstream = await fetch(base + "/" + upstreamPath + request.nextUrl.search, {
      method: request.method, cache:"no-store", signal: request.signal,
      headers: {"Content-Type":"application/json"},
      body: isWrite ? await request.text() : undefined,
    });
    return new Response(upstream.body, {status:upstream.status, headers:{
      "Content-Type":upstream.headers.get("Content-Type") ?? "application/json",
      "Cache-Control":"no-cache", "X-Accel-Buffering":"no",
    }});
  } catch {
    return Response.json({detail:"The Claims API is unavailable. Start the backend."}, {status:502});
  }
}

export const GET = proxy;
export const POST = proxy;
