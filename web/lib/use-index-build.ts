import { useQuery } from "@tanstack/react-query";
import { ApiError, getIndexBuild, type IndexBuild } from "./api";

export const POLL_MS = 2000;
export const MAX_RETRIES = 8;
const MAX_BACKOFF_MS = 30_000;

export const isTerminal = (b: Pick<IndexBuild, "status"> | undefined): boolean =>
  b !== undefined && b.status !== "building";

/** Poll GET /index-builds/{id} until the build is ready or failed.

A 404 stops polling at once. Transient errors (429 under the rate limits, 5xx, network) are
retried with exponential backoff, so a brief error never leaves the UI stuck on "building". */
export function useIndexBuild(buildId: string | null | undefined, intervalMs = POLL_MS) {
  return useQuery({
    queryKey: ["index-build", buildId],
    queryFn: () => getIndexBuild(buildId as string),
    enabled: !!buildId,
    retry: (failures, err) =>
      !(err instanceof ApiError && err.status === 404) && failures < MAX_RETRIES,
    retryDelay: (attempt) => Math.min(intervalMs * 2 ** attempt, MAX_BACKOFF_MS),
    refetchInterval: (q) => (q.state.error || isTerminal(q.state.data) ? false : intervalMs),
  });
}
