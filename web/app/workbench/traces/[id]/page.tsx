"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useParams } from "next/navigation";
import { ErrorNotice, Loading, Page } from "@/components/workbench/common";
import { TraceDetail } from "@/components/workbench/trace-view";
import { getTrace, promoteTrace } from "@/lib/workbench-api";

export default function TracePage() {
  const { id } = useParams<{ id: string }>();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["wb", "trace", id], queryFn: () => getTrace(id) });
  const promote = useMutation({
    mutationFn: () => promoteTrace(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["wb", "trace", id] }),
  });
  return (
    <Page current="/workbench/runs" title="Trace">
      {q.isPending && <Loading what="trace" />}
      {q.isError && <ErrorNotice error={q.error} />}
      {q.data && (
        <TraceDetail
          trace={q.data}
          onPromote={() => promote.mutate()}
          promoting={promote.isPending}
          promoted={promote.isSuccess}
          alreadyPromoted={promote.data?.created === false}
        />
      )}
      {promote.isError && <ErrorNotice error={promote.error} />}
    </Page>
  );
}
