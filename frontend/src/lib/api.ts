// Typed client for the backend API. All data shown in the UI comes from these calls.
export const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type ApiErrorBody = {
  error: { code: string; message: string; correlation_id: string | null; details: unknown };
};

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code: string,
    readonly correlationId: string | null,
  ) {
    super(message);
  }
}

export async function apiGet<T>(path: string, signal?: AbortSignal): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, { signal, cache: "no-store" });
  const body = await res.json().catch(() => null);
  // /ready intentionally returns a JSON body with 503; callers inspect `status`.
  if (!res.ok && !(body && "status" in body)) {
    const err = (body as ApiErrorBody | null)?.error;
    throw new ApiError(
      err?.message ?? `Request failed (${res.status})`,
      res.status,
      err?.code ?? "unknown",
      err?.correlation_id ?? res.headers.get("x-correlation-id"),
    );
  }
  return body as T;
}

export type SystemInfo = { name: string; environment: string; llm_provider: string };
export type Readiness = { status: string; database: string };
