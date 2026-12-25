"use client";

import { RotateCcw } from "lucide-react";
import type { ReactNode } from "react";
import type { Pipeline } from "@/lib/pipeline";
import { isFixedReply } from "@/lib/pipeline";
import { detectLang } from "@/lib/lang";
import { useReplay, useSimilarities } from "@/lib/use-pipeline";
import { Button } from "@/components/ui/button";
import { PipelineView } from "./pipeline-view";

/** A stored answer, played once by itself and again on request. */
export function Replay({ full, note, actions }: { full: Pipeline; note: string; actions?: ReactNode }) {
  const map = useSimilarities(full);
  // Without the map (it failed, or there is nothing to search) the steps still play.
  const { shown, playing, play, canPlay } = useReplay(full, !map.isLoading);
  return (
    <section>
      <div className="mb-6 flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-xl font-semibold text-balance break-words" lang={detectLang(full.question)}>
            {full.question}
          </p>
          <p className="mt-1 text-sm text-muted">{note}</p>
        </div>
        <div className="flex gap-2">
          {actions}
          {canPlay && !isFixedReply(full) && (
            <Button variant="outline" size="sm" disabled={playing} onClick={play}>
              <RotateCcw className="h-3.5 w-3.5" /> Replay
            </Button>
          )}
        </div>
      </div>
      <PipelineView p={shown} />
    </section>
  );
}
