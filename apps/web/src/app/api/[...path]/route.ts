/** Same-origin API proxy route; see src/server/api-proxy.ts. Runs on the Node.js runtime. */
import { proxyApiRequest, readProxyEnv } from "@/server/api-proxy";

type RouteContext = { params: Promise<{ path: string[] }> };

async function handle(request: Request, context: RouteContext): Promise<Response> {
  const { path } = await context.params;
  return proxyApiRequest(request, path, readProxyEnv(process.env));
}

export const GET = handle;
export const POST = handle;
export const DELETE = handle;
export const dynamic = "force-dynamic";
