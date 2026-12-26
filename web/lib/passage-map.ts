/**
 * Where each passage goes on the map (ADR-0057). Pure. The distance from the centre is the real
 * similarity score; the angle only keeps the passages of one document together.
 */
import type { Candidate } from "./pipeline";
import type { Similarities } from "./workbench-api";

export interface Dot {
  id: string;
  /** Radians, clockwise from the top. */
  angle: number;
  /** 0 = as close as the best passage, 1 = the rim (the least similar one in a large collection). */
  distance: number;
  score: number;
  filename: string;
  candidate: Candidate | null;
}

export interface Layout {
  dots: Dot[];
  /** Circles at round scores, to read distances by. */
  rings: Array<{ score: number; distance: number }>;
}

/** Stable pseudo-random number in [0, 1) from an id, so that a passage keeps its place. */
function spread(id: string): number {
  let h = 2166136261;
  for (let i = 0; i < id.length; i++) h = Math.imul(h ^ id.charCodeAt(i), 16777619);
  h ^= h >>> 15;
  h = Math.imul(h, 2246822507);
  h ^= h >>> 13;
  return (h >>> 0) / 4294967296;
}

const TAU = Math.PI * 2;
/** Smallest gap between two chosen passages, as a share of the map's radius. */
const GAP = 0.13;

/** Few passages have scores close together; do not blow small differences up to the full map. */
const MIN_SPAN = 0.15;

export function layoutMap(m: Similarities, candidates: Candidate[]): Layout {
  const { scores, documents } = m;
  if (scores.length === 0) return { dots: [], rings: [] };
  const top = scores[0];
  const span = Math.max(top - scores[scores.length - 1], MIN_SPAN);
  const byId = new Map(candidates.map((c) => [c.chunkId, c]));

  // One slice of the circle per document, as wide as its share of the passages, in name order.
  const counts = documents.map(() => 0);
  for (const d of m.document_index) counts[d]++;
  const order = documents.map((_, i) => i);
  order.sort((a, b) => documents[a].filename.localeCompare(documents[b].filename) || a - b);
  const from: number[] = [];
  let used = 0;
  for (const d of order) {
    from[d] = used / scores.length;
    used += counts[d];
  }

  const dots = m.chunk_ids.map((id, i) => {
    const d = m.document_index[i];
    return {
      id,
      angle: TAU * (from[d] + (counts[d] / scores.length) * spread(id)),
      distance: (top - scores[i]) / span,
      score: scores[i],
      filename: documents[d].filename,
      candidate: byId.get(id) ?? null,
    };
  });
  separate(dots.filter((d) => d.candidate?.marker));

  const rings = [];
  for (let s = Math.floor(top * 20) / 20; s > top - span; s -= 0.05) {
    const score = Math.round(s * 100) / 100;
    rings.push({ score, distance: (top - score) / span });
  }
  return { dots, rings: rings.filter((r) => r.distance > 0.08) };
}

/** Turn chosen passages apart where they would cover each other. Their distance never changes. */
function separate(chosen: Dot[]) {
  const placed: Dot[] = [];
  for (const dot of chosen) {
    const start = dot.angle;
    for (let step = 1; step < 80 && placed.some((p) => apart(p, dot) < GAP); step++) {
      dot.angle = start + (step % 2 ? 1 : -1) * Math.ceil(step / 2) * 0.08;
    }
    placed.push(dot);
  }
}

/** Centre hole: keeps the closest passage off the question itself. */
export const HOLE = 0.16;
export const radius = (distance: number) => HOLE + (1 - HOLE) * distance;

export function place(d: Pick<Dot, "angle" | "distance">): { x: number; y: number } {
  const r = radius(d.distance);
  return { x: r * Math.sin(d.angle), y: -r * Math.cos(d.angle) };
}

const apart = (a: Dot, b: Dot) => {
  const p = place(a);
  const q = place(b);
  return Math.hypot(p.x - q.x, p.y - q.y);
};
