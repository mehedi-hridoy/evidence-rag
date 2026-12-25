import Link from "next/link";
import { chatHref } from "@/lib/routes";
import type { TraceHit, TraceView } from "@/lib/workbench-api";
import { Button } from "@/components/ui/button";
import { TABLE, TableScroll, TD, TH, fmt, metricLabel } from "./common";

export const STAGE_ORDER = ["rewrite", "vector", "bm25", "fused", "reranked", "context", "generate", "verify"];

/** Known stages in canonical order, then unknown ones in stored order. */
export function orderStages(stages: Record<string, unknown>): string[] {
  const names = Object.keys(stages);
  return [...STAGE_ORDER.filter((s) => names.includes(s)), ...names.filter((s) => !STAGE_ORDER.includes(s))];
}

function hitsOf(stage: unknown): TraceHit[] | null {
  const hits = (stage as { hits?: unknown } | null)?.hits;
  return Array.isArray(hits) ? (hits as TraceHit[]) : null;
}

function StagePanel({ name, stage, chunks }: { name: string; stage: unknown; chunks: TraceView["chunks"] }) {
  const hits = hitsOf(stage);
  return (
    <section data-testid={`stage-${name}`} className="rounded-md border border-neutral-300 p-3 dark:border-neutral-700">
      <h2 className="mb-2 font-medium">{name}</h2>
      {hits ? (
        hits.length === 0 ? (
          <p className="text-sm text-muted">No hits.</p>
        ) : (
          <TableScroll label={name}>
<table className={TABLE}>
            <thead>
              <tr>
                {["Rank", "Score", "File", "Heading", "Preview"].map((h) => (
                  <th key={h} className={TH}>
                    {metricLabel(h)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {hits.map((h) => {
                const c = chunks[h.chunk];
                return (
                  <tr key={`${h.chunk}-${h.rank}`}>
                    <td className={TD}>{h.rank}</td>
                    <td className={TD}>{fmt(h.score, 4)}</td>
                    <td className={TD}>{c?.filename ?? h.chunk}</td>
                    <td className={TD}>{c?.heading_path.join(" > ") ?? ""}</td>
                    <td className={TD}>{c?.preview ?? ""}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
</TableScroll>
        )
      ) : (
        <pre tabIndex={0} className="overflow-x-auto text-xs focus-visible:outline-2 focus-visible:outline-neutral-500">{JSON.stringify(stage, null, 2)}</pre>
      )}
    </section>
  );
}

export function TraceDetail({
  trace,
  onPromote,
  promoting,
  promoted,
  alreadyPromoted,
}: {
  trace: TraceView;
  onPromote: () => void;
  promoting?: boolean;
  promoted?: boolean;
  /** The promote call returned 200: a draft for this trace already existed. */
  alreadyPromoted?: boolean;
}) {
  const canPromote = trace.origin === "chat";
  const done = promoted || trace.draft_id != null;
  const generate = trace.stages.generate as { finish_reason?: unknown } | undefined;
  const fixedReply = generate?.finish_reason === "small_talk";
  return (
    <div className="space-y-4">
      <section className="space-y-1 text-sm">
        <p>
          <span className="text-muted">Query:</span> {trace.query}
        </p>
        {trace.rewritten_query && (
          <p>
            <span className="text-muted">Rewritten:</span> {trace.rewritten_query}
          </p>
        )}
        <p className="text-muted">
          origin {trace.origin}; config {trace.config_hash.slice(0, 8)}; schema v{trace.schema_version}
        </p>
        <p className="flex gap-3">
          {trace.links.run && (
            <Link className="underline" href={`/workbench/runs/${trace.links.run.run_id}`}>
              Run (question {trace.links.run.question_id})
            </Link>
          )}
          {trace.links.chat && (
            <Link className="underline" href={chatHref(trace.links.chat.conversation_id)}>
              Chat conversation
            </Link>
          )}
        </p>
        <div className="flex items-center gap-3">
          <Button size="sm" onClick={onPromote} disabled={!canPromote || promoting || done}>
            {done ? "Promoted to golden draft" : "Promote to golden draft"}
          </Button>
          {promoted && (
            <span role="status" className="text-xs text-muted">
              {alreadyPromoted ? "Already promoted; showing the existing draft." : "Golden draft created."}
            </span>
          )}
          {!canPromote && <span className="text-xs text-muted">Only chat traces can be promoted.</span>}
        </div>
      </section>
      {fixedReply && (
        <p className="text-sm text-muted">
          Fixed reply to a greeting or similar message. No documents were searched and no model was
          called.
        </p>
      )}
      {orderStages(trace.stages).map((name) => (
        <StagePanel key={name} name={name} stage={trace.stages[name]} chunks={trace.chunks} />
      ))}
      <section>
        <h2 className="mb-1 font-medium">LLM calls</h2>
        {trace.llm_calls.length === 0 ? (
          <p className="text-sm text-muted">None.</p>
        ) : (
          <TableScroll label="LLM calls">
<table className={TABLE}>
            <thead>
              <tr>
                {["Stage", "Model", "In", "Out", "ms", "Cost (USD)", "Cache"].map((h) => (
                  <th key={h} className={TH}>
                    {metricLabel(h)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {trace.llm_calls.map((c, i) => (
                <tr key={i}>
                  <td className={TD}>{c.stage}</td>
                  <td className={TD}>{c.model}</td>
                  <td className={TD}>{c.input_tokens}</td>
                  <td className={TD}>{c.output_tokens}</td>
                  <td className={TD}>{c.ms}</td>
                  <td className={TD}>{c.cost_usd == null ? "-" : c.cost_usd.toFixed(4)}</td>
                  <td className={TD}>{c.cache_hit ? "hit" : "miss"}</td>
                </tr>
              ))}
            </tbody>
          </table>
</TableScroll>
        )}
      </section>
    </div>
  );
}
