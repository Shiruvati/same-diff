import { NextRequest } from "next/server";

const DEFAULT_BACKEND_URL = "http://127.0.0.1:8000";
const PROXY_TIMEOUT_MS = 25_000;

function getBackendBaseUrl(): string {
  const raw = process.env.BACKEND_URL?.trim() || DEFAULT_BACKEND_URL;
  return raw.replace(/\/+$/, "");
}

interface ProxyRouteContext {
  params: Promise<{ path: string[] }>;
}

async function proxyRequest(
  request: NextRequest,
  context: ProxyRouteContext
): Promise<Response> {
  const { path } = await context.params;
  const targetPath = path.map((segment) => encodeURIComponent(segment)).join("/");
  const search = request.nextUrl.search || "";
  const targetUrl = `${getBackendBaseUrl()}/${targetPath}${search}`;
  const requestId =
    request.headers.get("x-request-id") ||
    `proxy-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;

  const forwardHeaders = new Headers();
  const contentType = request.headers.get("content-type");
  if (contentType) {
    forwardHeaders.set("content-type", contentType);
  }
  const accept = request.headers.get("accept");
  if (accept) {
    forwardHeaders.set("accept", accept);
  }
  forwardHeaders.set("x-request-id", requestId);

  const method = request.method.toUpperCase();
  const hasBody = method !== "GET" && method !== "HEAD";
  const body = hasBody ? await request.arrayBuffer() : undefined;

  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), PROXY_TIMEOUT_MS);

  try {
    const upstream = await fetch(targetUrl, {
      method,
      headers: forwardHeaders,
      body,
      cache: "no-store",
      redirect: "manual",
      signal: controller.signal,
    });

    const responseHeaders = new Headers();
    const upstreamContentType = upstream.headers.get("content-type");
    if (upstreamContentType) {
      responseHeaders.set("content-type", upstreamContentType);
    }
    const disposition = upstream.headers.get("content-disposition");
    if (disposition) {
      responseHeaders.set("content-disposition", disposition);
    }
    responseHeaders.set(
      "x-request-id",
      upstream.headers.get("x-request-id") || requestId
    );
    responseHeaders.set("cache-control", "no-store");

    const responseBuffer = await upstream.arrayBuffer();
    return new Response(responseBuffer, {
      status: upstream.status,
      headers: responseHeaders,
    });
  } catch (err: unknown) {
    const isTimeout = err instanceof Error && err.name === "AbortError";
    return Response.json(
      {
        error: {
          code: isTimeout ? "BACKEND_TIMEOUT" : "BACKEND_UNAVAILABLE",
          message: isTimeout
            ? "The local FastAPI engine did not respond in time. Retry the action."
            : "Could not reach the local FastAPI backend at " +
              getBackendBaseUrl() +
              ". Start the backend service and retry.",
          request_id: requestId,
          retryable: true,
        },
      },
      {
        status: isTimeout ? 504 : 503,
        headers: {
          "x-request-id": requestId,
          "cache-control": "no-store",
        },
      }
    );
  } finally {
    clearTimeout(timeout);
  }
}

export async function GET(request: NextRequest, context: ProxyRouteContext) {
  return proxyRequest(request, context);
}

export async function POST(request: NextRequest, context: ProxyRouteContext) {
  return proxyRequest(request, context);
}

export async function PUT(request: NextRequest, context: ProxyRouteContext) {
  return proxyRequest(request, context);
}

export async function PATCH(request: NextRequest, context: ProxyRouteContext) {
  return proxyRequest(request, context);
}

export async function DELETE(request: NextRequest, context: ProxyRouteContext) {
  return proxyRequest(request, context);
}
