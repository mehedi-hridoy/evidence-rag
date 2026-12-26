"use client";

import { Pause, Play } from "lucide-react";
import { useEffect, useState } from "react";
import { LINES, PARTS, PATHS, STEPS, type LineId, type PartId } from "@/lib/architecture";
import { useReducedMotion } from "@/lib/use-pipeline";
import { cn } from "@/lib/utils";
import { AppShell } from "@/components/app-shell";
import { Button } from "@/components/ui/button";

const STEP_MS = 3200;

const ZONES = [
  { label: "Answering a question", note: "FastAPI server", x: 186, y: 20, w: 804, h: 104 },
  { label: "Models and storage", note: "", x: 346, y: 184, w: 644, h: 106 },
  { label: "Adding a document", note: "", x: 186, y: 358, w: 324, h: 106 },
];

function Diagram({ at, moving }: { at: number; moving: boolean }) {
  const now = STEPS[at];
  const parts = new Set<PartId>(now.parts);
  return (
    <svg viewBox="0 0 1000 470" aria-hidden="true" className="w-full">
      <defs>
        {(["line", "viz"] as const).map((c) => (
          <marker key={c} id={`arrow-${c}`} viewBox="0 0 8 8" refX="6" refY="4" markerWidth="7" markerHeight="7" markerUnits="userSpaceOnUse" orient="auto">
            <path d="M0 0L8 4L0 8z" fill={`var(--${c === "line" ? "viz-rest" : "viz"})`} />
          </marker>
        ))}
      </defs>
      {ZONES.map((z) => (
        <g key={z.label}>
          <rect x={z.x} y={z.y} width={z.w} height={z.h} rx="16" className="fill-sidebar stroke-line" />
          <text x={z.x + 14} y={z.y + 19} className="fill-muted text-[12px]">{z.label}</text>
          <text x={z.x + z.w - 14} y={z.y + 19} textAnchor="end" className="fill-muted text-[12px]">{z.note}</text>
        </g>
      ))}
      {(Object.keys(LINES) as LineId[]).map((id) => {
        const on = now.lines.includes(id);
        return on ? null : (
          <path key={id} d={LINES[id]} fill="none" stroke="var(--viz-rest)" strokeOpacity="0.7" strokeWidth="1.5" markerEnd="url(#arrow-line)" />
        );
      })}
      {(Object.keys(PARTS) as PartId[]).map((id) => {
        const p = PARTS[id];
        const on = parts.has(id);
        const middle = p.x + p.w / 2;
        const y = p.y + p.h / 2;
        return (
          <g key={id} data-part={id} data-on={on || undefined}>
            <rect
              x={p.x} y={p.y} width={p.w} height={p.h} rx="12"
              className={cn("fill-composer transition-[stroke] duration-300", on ? "stroke-viz" : "stroke-line")}
              strokeWidth={on ? 2.5 : 1}
            />
            <text x={middle} y={y - 3} textAnchor="middle" className="fill-foreground text-[14.5px] font-semibold">{p.title}</text>
            <text x={middle} y={y + 16} textAnchor="middle" className="fill-muted text-[12.5px]">{p.detail}</text>
          </g>
        );
      })}
      {now.lines.map((id) => (
        <g key={`${at}-${id}`}>
          <path d={LINES[id]} fill="none" stroke="var(--viz)" strokeWidth="2.5" markerEnd="url(#arrow-viz)" />
          {moving && (
            <circle r="5.5" fill="var(--viz)">
              <animateMotion dur="1.1s" repeatCount="indefinite" path={LINES[id]} />
            </circle>
          )}
        </g>
      ))}
    </svg>
  );
}

/** The whole system in one picture, played step by step. */
export function SystemDiagram() {
  const reduced = useReducedMotion();
  const [at, setAt] = useState(0);
  const [paused, setPaused] = useState(false);
  const playing = !paused && !reduced;
  useEffect(() => {
    if (!playing) return;
    const id = setTimeout(() => setAt((at + 1) % STEPS.length), STEP_MS);
    return () => clearTimeout(id);
  }, [playing, at]);

  return (
    <AppShell title="How it works">
      <div className="@container min-w-0 flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-6xl px-4 pt-2 pb-12">
          <div className="flex items-start justify-between gap-4">
            <p className="max-w-2xl text-muted">
              Every answer comes from your documents and shows where it was found.
            </p>
            {!reduced && (
              <Button variant="outline" size="sm" onClick={() => setPaused(!paused)}>
                {paused ? <Play className="h-3.5 w-3.5" /> : <Pause className="h-3.5 w-3.5" />}
                {paused ? "Play" : "Pause"}
              </Button>
            )}
          </div>

          <div className="relative mt-4 hidden @min-[48rem]:block">
            <Diagram at={at} moving={playing} />
            <div aria-hidden="true" className="absolute top-[77%] right-0 left-[53%]">
              <p className="text-lg font-semibold">{STEPS[at].title}</p>
              <p className="mt-1 text-sm text-muted">{STEPS[at].text}</p>
            </div>
          </div>

          {PATHS.map((path, i) => {
            const first = PATHS.slice(0, i).reduce((n, p) => n + p.steps.length, 0);
            return (
              <section key={path.title} className="mt-8">
                <h2 className="text-lg font-semibold">{path.title}</h2>
                <ol className="mt-3 grid gap-2 @min-[36rem]:grid-cols-2 @min-[60rem]:grid-cols-4">
                  {path.steps.map((s, n) => {
                    const on = at === first + n;
                    return (
                      <li key={s.title}>
                        <button
                          type="button"
                          aria-current={on ? "step" : undefined}
                          onClick={() => {
                            setAt(first + n);
                            setPaused(true);
                          }}
                          className={cn(
                            "flex h-full w-full flex-col justify-start rounded-xl border-2 p-3 text-left transition-colors hover:bg-hover focus-visible:outline-2 focus-visible:outline-neutral-500",
                            on ? "border-viz" : "border-transparent",
                          )}
                        >
                          <span className="font-medium">{n + 1}. {s.title}</span>
                          <span className="mt-1 block text-sm text-muted">{s.text}</span>
                        </button>
                      </li>
                    );
                  })}
                </ol>
              </section>
            );
          })}
          <p className="mt-8 text-sm text-muted">
            To see these steps for one of your own answers, open “Trace” under it in the chat.
          </p>
        </div>
      </div>
    </AppShell>
  );
}
