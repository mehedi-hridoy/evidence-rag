"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { layoutMap, place, radius, type Dot } from "@/lib/passage-map";
import type { Candidate } from "@/lib/pipeline";
import { useReducedMotion } from "@/lib/use-pipeline";
import type { Similarities } from "@/lib/workbench-api";

const FLY_MS = 1000;
/** The nearest passages leave the rim first. */
const STAGGER_MS = 500;
const HIT_PX = 16;
const MARGIN = 16;

type Point = { x: number; y: number };

function draw(
  canvas: HTMLCanvasElement,
  size: number,
  dots: Dot[],
  at: Map<string, Point>,
  rings: Array<{ score: number; distance: number }>,
  settled: number,
  highlight: string | null,
) {
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  const css = getComputedStyle(canvas);
  const color = (name: string) => css.getPropertyValue(name).trim();
  const ratio = window.devicePixelRatio || 1;
  if (canvas.width !== Math.round(size * ratio)) {
    canvas.width = Math.round(size * ratio);
    canvas.height = Math.round(size * ratio);
  }
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  ctx.clearRect(0, 0, size, size);
  const mid = size / 2;
  const R = mid - MARGIN;
  const circle = (x: number, y: number, r: number) => {
    ctx.beginPath();
    ctx.arc(x, y, r, 0, Math.PI * 2);
  };

  ctx.globalAlpha = settled;
  ctx.strokeStyle = color("--line");
  ctx.lineWidth = 1;
  for (const ring of rings) {
    circle(mid, mid, radius(ring.distance) * R);
    ctx.stroke();
  }

  const px = (p: Point) => [mid + p.x * R, mid + p.y * R] as const;
  const near: Dot[] = [];
  ctx.fillStyle = color("--muted");
  ctx.globalAlpha = 0.32;
  for (const d of dots) {
    if (d.candidate) {
      near.push(d);
      continue;
    }
    const [x, y] = px(at.get(d.id) ?? place(d));
    circle(x, y, 1.6);
    ctx.fill();
  }

  // A line to the question for every passage that was given to the model.
  ctx.strokeStyle = color("--evidence-ink");
  ctx.lineWidth = 1.5;
  for (const d of near) {
    if (!d.candidate?.marker) continue;
    ctx.globalAlpha = settled * (highlight === d.candidate.marker ? 1 : 0.35);
    const [x, y] = px(at.get(d.id) ?? place(d));
    ctx.beginPath();
    ctx.moveTo(mid, mid);
    ctx.lineTo(x, y);
    ctx.stroke();
  }
  ctx.globalAlpha = 1;
  const surface = color("--background");
  for (const d of near.filter((n) => !n.candidate?.marker)) {
    const [x, y] = px(at.get(d.id) ?? place(d));
    circle(x, y, 6);
    ctx.fillStyle = surface;
    ctx.fill();
    circle(x, y, 4);
    ctx.fillStyle = color("--viz");
    ctx.fill();
  }
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.font = `600 11px ${css.fontFamily}`;
  for (const d of near.filter((n) => n.candidate?.marker)) {
    const [x, y] = px(at.get(d.id) ?? place(d));
    const on = highlight === d.candidate?.marker;
    circle(x, y, on ? 14 : 12);
    ctx.fillStyle = surface;
    ctx.fill();
    circle(x, y, on ? 12 : 10);
    ctx.fillStyle = color(on ? "--evidence-ink" : "--evidence");
    ctx.fill();
    ctx.strokeStyle = color("--evidence-ink");
    ctx.lineWidth = 1.5;
    ctx.stroke();
    ctx.fillStyle = color(on ? "--evidence" : "--evidence-ink");
    ctx.fillText((d.candidate?.marker ?? "").slice(1), x, y + 0.5);
  }

  circle(mid, mid, 7);
  ctx.fillStyle = color("--foreground");
  ctx.fill();
  // Ring labels last, on a patch of background so that dots never run through the numbers.
  ctx.globalAlpha = settled;
  ctx.font = `11px ${css.fontFamily}`;
  for (const ring of rings) {
    const y = mid + radius(ring.distance) * R;
    ctx.fillStyle = surface;
    ctx.fillRect(mid - 14, y - 7, 28, 14);
    ctx.fillStyle = color("--muted");
    ctx.fillText(ring.score.toFixed(2), mid, y + 0.5);
  }
  ctx.globalAlpha = 1;
}

/**
 * Every passage of the collection around the question; closer is more similar. Before the search
 * they wait on the rim. The list of steps beside it says the same in words.
 */
export function PassageMap({
  map,
  candidates,
  searched,
  highlight,
}: {
  map: Similarities | undefined;
  candidates: Candidate[];
  /** The search is done: passages may move to their real distance. */
  searched: boolean;
  /** Marker ("c1") to point out. */
  highlight: string | null;
}) {
  const box = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const at = useRef(new Map<string, Point>());
  const shown = useRef(0);
  const [size, setSize] = useState(0);
  const [scheme, setScheme] = useState(0);
  const [hover, setHover] = useState<Dot | null>(null);
  const reduced = useReducedMotion();
  const layout = useMemo(() => (map ? layoutMap(map, candidates) : null), [map, candidates]);

  useEffect(() => {
    const el = box.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const o = new ResizeObserver(([e]) => setSize(Math.floor(e.contentRect.width)));
    o.observe(el);
    const dark = window.matchMedia?.("(prefers-color-scheme: dark)");
    const redraw = () => setScheme((n) => n + 1);
    dark?.addEventListener("change", redraw);
    return () => {
      o.disconnect();
      dark?.removeEventListener("change", redraw);
    };
  }, []);

  useEffect(() => {
    const el = canvas.current;
    if (!el || !size) return;
    const dots = layout?.dots ?? [];
    const rings = layout?.rings ?? [];
    const goal = (d: Dot) => place(searched ? d : { angle: d.angle, distance: 1 });
    const from = new Map(dots.map((d) => [d.id, at.current.get(d.id) ?? place({ angle: d.angle, distance: 1 })]));
    const fromShown = shown.current;
    const still =
      reduced ||
      dots.every((d) => {
        const a = from.get(d.id)!;
        const b = goal(d);
        return Math.abs(a.x - b.x) + Math.abs(a.y - b.y) < 1e-3;
      });
    let raf = 0;
    const start = performance.now();
    const frame = (now: number) => {
      const t = still ? Infinity : now - start;
      const next = new Map<string, Point>();
      dots.forEach((d, i) => {
        const wait = (STAGGER_MS * i) / dots.length;
        const k = Math.min(1, Math.max(0, (t - wait) / FLY_MS));
        const ease = 1 - (1 - k) ** 3;
        const a = from.get(d.id)!;
        const b = goal(d);
        next.set(d.id, { x: a.x + (b.x - a.x) * ease, y: a.y + (b.y - a.y) * ease });
      });
      at.current = next;
      const end = searched && dots.length ? 1 : 0;
      shown.current = fromShown + (end - fromShown) * Math.min(1, t / FLY_MS);
      draw(el, size, dots, next, rings, shown.current, highlight);
      if (t < FLY_MS + STAGGER_MS) raf = requestAnimationFrame(frame);
    };
    raf = requestAnimationFrame(frame);
    return () => cancelAnimationFrame(raf);
  }, [layout, searched, size, highlight, reduced, scheme]);

  const point = (e: React.PointerEvent) => {
    if (!layout || !searched) return setHover(null);
    const r = e.currentTarget.getBoundingClientRect();
    const R = size / 2 - MARGIN;
    let best: Dot | null = null;
    let bestD = HIT_PX;
    for (const d of layout.dots) {
      const p = place(d);
      const dist = Math.hypot(e.clientX - r.left - size / 2 - p.x * R, e.clientY - r.top - size / 2 - p.y * R);
      // The passages found win over the crowd they sit in.
      const weighted = d.candidate ? dist - 6 : dist;
      if (weighted < bestD) {
        best = d;
        bestD = weighted;
      }
    }
    setHover(best);
  };

  const chosen = candidates.filter((c) => c.marker).length;
  const tip = hover && { ...place(hover), dot: hover };
  const R = size / 2 - MARGIN;
  return (
    <div ref={box} className="relative aspect-square w-full" onPointerMove={point} onPointerDown={point} onPointerLeave={() => setHover(null)}>
      <canvas
        ref={canvas}
        role="img"
        aria-label={
          map && searched
            ? `Map of ${map.total.toLocaleString("en")} passages around the question. ${candidates.length} were found by the search and ${chosen} were given to the model.`
            : "Map of the passages, waiting for the search."
        }
        className="block h-full w-full font-sans"
      />
      {tip && (
        <div
          data-testid="map-tip"
          className="pointer-events-none absolute z-10 w-60 rounded-lg border border-line bg-popover p-2.5 text-xs shadow-lg"
          style={{
            left: Math.min(Math.max(0, size / 2 + tip.x * R - 120), Math.max(0, size - 240)),
            // Away from the centre, so that it never covers the passages found.
            ...(tip.y > 0
              ? { top: size / 2 + tip.y * R + 18 }
              : { bottom: size / 2 - tip.y * R + 18 }),
          }}
        >
          <p className="font-semibold tabular-nums">{tip.dot.score.toFixed(3)} similar</p>
          <p className="truncate text-muted">{tip.dot.filename}</p>
          {tip.dot.candidate && (
            <p className="mt-1 line-clamp-3 break-words">{tip.dot.candidate.preview}</p>
          )}
        </div>
      )}
    </div>
  );
}
