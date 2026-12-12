"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Hammer } from "lucide-react";
import { useEffect } from "react";
import { ApiError, listIndexBuilds, startIndexBuild } from "@/lib/api";
import { Button } from "@/components/ui/button";


export function IndexBuildControl({
  collectionId,
  indexed,
}: {
  collectionId: string;
  indexed: boolean;
}) {
  const qc = useQueryClient();
  const builds = useQuery({
    queryKey: ["index-builds", collectionId],
    queryFn: () => listIndexBuilds(collectionId),
    // Poll only while the newest build is still running.
    refetchInterval: (q) => {
      const latest = q.state.data?.[0];
      return latest?.status === "building" ? 2000 : false;
    },
    retry: false,
  });
  const start = useMutation({
    mutationFn: () => startIndexBuild(collectionId),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ["index-builds", collectionId] });
      await qc.invalidateQueries({ queryKey: ["collections"] });
    },
  });
  const latest = builds.data?.[0];
  const running = start.isPending || latest?.status === "building";
  const status = start.data?.status ?? latest?.status;

  // When a poll sees the build finish, refresh the collection (active_build_id).
  const latestId = latest?.id;
  const latestRunning = latest?.status === "building";
  useEffect(() => {
    if (latestId && !latestRunning) void qc.invalidateQueries({ queryKey: ["collections"] });
  }, [latestId, latestRunning, qc]);

  return (
    <div className="flex flex-col gap-1">
      <Button variant="outline" size="sm" disabled={running} onClick={() => start.mutate()}>
        <Hammer className="h-3.5 w-3.5" />
        {running ? "Building index..." : indexed ? "Rebuild index" : "Build index"}
      </Button>
      <p className="text-xs text-neutral-500" data-testid="index-status">
        {status ? `Index build: ${latest?.status ?? status}` : indexed ? "Indexed" : "Not indexed"}
      </p>
      {start.error && (
        <p role="alert" className="text-xs text-red-600">
          {start.error instanceof ApiError ? start.error.message : "Could not start the build"}
        </p>
      )}
    </div>
  );
}
