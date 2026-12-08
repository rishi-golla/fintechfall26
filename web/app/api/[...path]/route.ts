import type { NextRequest } from "next/server";

const legacyReads = /^(cases(\/CASE-[A-Za-z0-9-]+)?|claims\/CLM-[A-Za-z0-9-]+(\/documents|\/remits|\/form)?|workspace\/(overview|insights|activity|agents|scoreboard|routing\/CASE-[A-Za-z0-9-]+|cases\/CASE-[A-Za-z0-9-]+\/review|reviews|learning)|reviews\/PROP-0042|stream)$/;
const writes = /^workspace\/(generate|cases\/CASE-[A-Za-z0-9-]+\/(review|retry))$/;
type Context = { params: Promise<{path:string[]}> };

async function proxy(request: NextRequest, context: Context) {
  const path = (await context.params).path.join("/");
  const isWrite = request.method === "POST";
  if (!(isWrite ? writes.test(path) : (legacyReads.test(path) || /^(cases\/CASE-[A-Za-z0-9-]+\/(verification|audit)|workspace\/(reviews|learning))$/.test(path)))) {
    return Response.json({detail:"Unknown workspace endpoint"}, {status:404});
  }
  // Protect local generation and reviewer actions against cross-origin browser writes.
  if (isWrite && request.headers.get("origin") && request.headers.get("origin") !== request.nextUrl.origin) {
    return Response.json({detail:"Cross-origin generation is not allowed"}, {status:403});
  }
  // Reviewer credentials stay on the Next.js server; generation needs no reviewer role.
  const role = request.headers.get("x-demo-role");
  const configured = process.env.CLAIMFORGE_ENABLE_DEMO_ROLES === "1";
  if ((path !== "workspace/generate" && !path.endsWith("/retry") && (isWrite || path.startsWith("reviews/"))) && (!configured || (role !== "analyst" && role !== "manager" && role !== "editor"))) {
    return Response.json({detail:"Enable demo roles in the local workspace configuration"}, {status:403});
  }
  const token = configured && role === "analyst" ? process.env.CLAIMFORGE_DEMO_ANALYST :
                configured && role === "manager" ? process.env.CLAIMFORGE_DEMO_MANAGER :
                configured && role === "editor" ? process.env.CLAIMFORGE_DEMO_EDITOR : undefined;
  const base = process.env.CLAIMFORGE_API_URL ?? "http://127.0.0.1:8000";
  try {
    const upstreamPath = /^(cases(\/CASE-[A-Za-z0-9-]+)?|claims\/CLM-[A-Za-z0-9-]+(\/documents|\/form)?)$/.test(path) ? "workspace/" + path : path;
    const upstream = await fetch(base + "/" + upstreamPath + request.nextUrl.search, {
      method: request.method, cache:"no-store", signal: request.signal,
      headers: {"Content-Type":"application/json", ...(token ? {Authorization:"Bearer "+token} : {})},
      body: isWrite ? await request.text() : undefined,
    });
    return new Response(upstream.body, {status:upstream.status, headers:{
      "Content-Type":upstream.headers.get("Content-Type") ?? "application/json",
      "Cache-Control":"no-cache", "X-Accel-Buffering":"no",
    }});
  } catch {
    return Response.json({detail:"The Claims API is unavailable. Start the local demo backend."}, {status:502});
  }
}

export const GET = proxy;
export const POST = proxy;
