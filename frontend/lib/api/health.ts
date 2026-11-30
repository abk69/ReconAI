import { apiRequest } from "@/lib/api/client";
import type { HealthResponse } from "@/types/api";

/** Backend liveness probe: GET /health */
export function getHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return apiRequest<HealthResponse>("/health", { signal });
}

export function getWorkerHealth(
  signal?: AbortSignal,
): Promise<{ status: string; last_poll_at: string | null }> {
  return apiRequest("/health/worker", { signal });
}
