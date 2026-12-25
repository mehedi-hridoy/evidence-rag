"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useParams } from "next/navigation";
import { Replay } from "@/components/pipeline/replay";
import { ErrorNotice, Loading, Page } from "@/components/workbench/common";
import { TraceDetail } from "@/components/workbench/trace-view";
import { loadAnswer } from "@/lib/use-pipeline";
import { promoteTrace } from "@/lib/workbench-api";

export default function TracePage() {
  const { id } = useParams<{ id: string }>();
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["wb", "trace", id],
    queryFn: () => loadAnswer(id),
    refetchOnWindowFocus: false, // a new object would start the replay again
  });
  const promote = useMutation({
    mutationFn: () => promoteTrace(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["wb", "trace", id] }),
  });
  return (
    <Page title="What happened to this question">
      {q.isPending && <Loading what="the recorded steps" />}
      {q.isError && <ErrorNotice error={q.error} />}
      {q.data && (
        <>
          <Replay
            key={id}
            full={q.data.pipeline}
            note="Replayed faster than it happened. The times shown are the recorded ones."
          />
          <div className="mt-10 border-t border-line pt-6">
            <TraceDetail
              trace={q.data.trace}
              onPromote={() => promote.mutate()}
              promoting={promote.isPending}
              promoted={promote.isSuccess}
              alreadyPromoted={promote.data?.created === false}
            />
          </div>
        </>
      )}
      {promote.isError && <ErrorNotice error={promote.error} />}
    </Page>
  );
}
