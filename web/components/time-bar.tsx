import { cn } from "@/lib/utils";
import { fmtMs } from "@/lib/pipeline";

export interface TimePart {
  label: string;
  ms: number | null;
}
const FILL = ["bg-viz-1", "bg-viz-2", "bg-viz-3", "bg-viz-4"];

/** One bar split by where the time went, with every part named and timed below it. */
export function TimeBar({ parts }: { parts: TimePart[] }) {
  const known = parts.map((p, i) => ({ ...p, fill: FILL[i % FILL.length] })).filter((p) => p.ms !== null) as Array<
    TimePart & { ms: number; fill: string }
  >;
  const total = known.reduce((n, p) => n + p.ms, 0);
  if (!total) return null;
  return (
    <div>
      <div aria-hidden="true" className="flex h-3 gap-0.5">
        {known.map((p) => (
          <div
            key={p.label}
            title={`${fmtMs(p.ms)} ${p.label}`}
            className={cn("min-w-0.5 rounded-sm", p.fill)}
            style={{ flexGrow: p.ms / total, flexBasis: 0 }}
          />
        ))}
      </div>
      <ul className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-sm">
        {known.map((p) => (
          <li key={p.label} className="flex items-center gap-1.5">
            <span aria-hidden="true" className={cn("h-2.5 w-2.5 rounded-sm", p.fill)} />
            <span className="font-medium tabular-nums">{fmtMs(p.ms)}</span>
            <span className="text-muted">{p.label}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
