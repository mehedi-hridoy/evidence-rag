"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Hammer } from "lucide-react";
import { useEffect } from "react";
import { ApiError, listIndexBuilds, startIndexBuild } from "@/lib/api";
import { buildFailure } from "@/lib/attach-flow";
import { isTerminal, useIndexBuild } from "@/lib/use-index-build";
import { Button } from "@/components/ui/button";

export function IndexBuildControl({
  collectionId,
  indexed,
}: {
  collectionId: string;
  indexed: boolean;
}) {
  const qc = useQueryClient();
  // The list only finds the newest build id; the single-build poll tracks its progress.
  const builds = useQuery({
    queryKey: ["index-builds", collectionId],
    queryFn: () => listIndexBuilds(collectionId),
    retry: false,
  });
  const start = useMutation({
    mutationFn: () => startIndexBuild(collectionId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["index-builds", collectionId] }),
  });
  const buildId = start.data?.id ?? builds.data?.[0]?.id;
  const build = useIndexBuild(buildId);
  const status = build.data?.status ?? (start.data?.id === buildId ? start.data?.status : undefined);
  const running = start.isPending || status === "building";
  const failure = buildFailure(build.data);

  // When the poll sees the build finish, refresh the collection (active_build_id).
  const terminal = isTerminal(build.data);
  useEffect(() => {
    if (buildId && terminal) void qc.invalidateQueries({ queryKey: ["collections"] });
  }, [buildId, terminal, qc]);

  const label =
    status === "building"
      ? "Index build: building..."
      : status === "failed"
        ? "Index build: failed"
        : status === "ready"
          ? "Index build: ready"
          : indexed
            ? "Indexed"
            : "Not indexed";
  return (
    <div className="flex flex-col gap-1">
      <Button variant="outline" size="sm" disabled={running} onClick={() => start.mutate()}>
        <Hammer className="h-3.5 w-3.5" />
        {running ? "Building index..." : indexed ? "Rebuild index" : "Build index"}
      </Button>
      <p
        className={status === "failed" ? "text-xs text-red-700 dark:text-red-400" : "text-xs text-muted"}
        data-testid="index-status"
      >
        {label}
      </p>
      {failure && (
        <p role="alert" className="text-xs text-red-700 dark:text-red-400">
          {failure}
        </p>
      )}
      {start.error && (
        <p role="alert" className="text-xs text-red-700 dark:text-red-400">
          {start.error instanceof ApiError ? start.error.message : "Could not start the build"}
        </p>
      )}
    </div>
  );
}
