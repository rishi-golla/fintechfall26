import type { NextRequest } from "next/server";

const reads = /^(cases(\/CASE-[A-Za-z0-9-]+)?|claims\/CLM-[A-Za-z0-9-]+(\/documents|\/remits)?|workspace\/(overview|routing\/CASE-[A-Za-z0-9-]+)|reviews\/PROP-0042|stream)$/;
const writes = /^(reviews\/PROP-0042\/decision|payer-sim\/submissions|demo\/scenarios)$/;
type Context = { params: Promise<{path:string[]}> };

async function proxy(request: NextRequest, context: Context) {
  const path = (await context.params).path.join("/");
  const isWrite = request.method === "POST";
  if (!(isWrite ? writes : reads).test(path)) {
    return Response.json({detail:"Unknown workspace endpoint"}, {status:404});
  }
  // Demo authorization applies only to a loopback deployment with an explicit operator opt-in.
  const role = request.headers.get("x-demo-role");
  const configured = process.env.CLAIMFORGE_ENABLE_DEMO_ROLES === "1";
  if ((isWrite || path.startsWith("reviews/")) && (!configured || (role !== "analyst" && role !== "manager"))) {
    return Response.json({detail:"Enable demo roles in the local workspace configuration"}, {status:403});
  }
  const token = configured && role === "analyst" ? process.env.CLAIMFORGE_DEMO_ANALYST :
                configured && role === "manager" ? process.env.CLAIMFORGE_DEMO_MANAGER : undefined;
  const base = process.env.CLAIMFORGE_API_URL ?? "http://127.0.0.1:8000";
  try {
    const upstream = await fetch(base + "/" + path + request.nextUrl.search, {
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
