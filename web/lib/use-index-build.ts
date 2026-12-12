import { useQuery } from "@tanstack/react-query";
import { getIndexBuild, type IndexBuild } from "./api";

export const POLL_MS = 2000;

export const isTerminal = (b: Pick<IndexBuild, "status"> | undefined): boolean =>
  b !== undefined && b.status !== "building";

/** Poll GET /index-builds/{id} until the build is ready or failed (stops on 404 too). */
export function useIndexBuild(buildId: string | null | undefined, intervalMs = POLL_MS) {
  return useQuery({
    queryKey: ["index-build", buildId],
    queryFn: () => getIndexBuild(buildId as string),
    enabled: !!buildId,
    retry: false,
    refetchInterval: (q) => (q.state.error || isTerminal(q.state.data) ? false : intervalMs),
  });
}
