import { describe, expect, it } from "vitest";
import { layoutMap, place, radius } from "./passage-map";
import type { Candidate } from "./pipeline";

const candidate = (chunkId: string, marker: string | null): Candidate => ({
  rank: 1, chunkId, filename: "a.md", heading: [], score: 0, tokens: 1, preview: "", marker,
});
const map = {
  total: 4,
  documents: [{ id: "d1", filename: "b.md" }, { id: "d2", filename: "a.md" }],
  chunk_ids: ["p", "q", "r", "s"],
  document_index: [0, 0, 1, 1],
  scores: [0.9, 0.8, 0.7, 0.5],
};

describe("layoutMap", () => {
  it("sets the distance from the score alone, on a linear scale", () => {
    const { dots } = layoutMap(map, []);
    expect(dots.map((d) => d.distance).map((v) => Math.round(v * 100) / 100)).toEqual([0, 0.25, 0.5, 1]);
    for (const d of dots) expect(Math.hypot(place(d).x, place(d).y)).toBeCloseTo(radius(d.distance));
  });
  it("puts rings at round scores where a passage with that score would be", () => {
    const { rings, dots } = layoutMap(map, []);
    expect(rings.map((r) => r.score)).toContain(0.7);
    expect(rings.find((r) => r.score === 0.7)!.distance).toBeCloseTo(dots[2].distance);
  });
  it("gives each document its own slice, in name order, and the same place every time", () => {
    const { dots } = layoutMap(map, []);
    expect(dots[2].angle).toBeLessThan(Math.PI); // a.md comes first
    expect(dots[0].angle).toBeGreaterThanOrEqual(Math.PI);
    expect(layoutMap(map, []).dots).toEqual(dots);
  });
  it("does not stretch small differences over the whole map", () => {
    const { dots } = layoutMap({ ...map, scores: [0.82, 0.81, 0.81, 0.8] }, []);
    expect(dots[3].distance).toBeLessThan(0.2);
  });
  it("turns chosen passages apart without changing their distance", () => {
    const ids = Array.from({ length: 6 }, (_, i) => `x${i}`);
    const close = { total: 6, documents: [{ id: "d", filename: "a" }], chunk_ids: ids, document_index: ids.map(() => 0), scores: ids.map(() => 0.9) };
    const { dots } = layoutMap(close, ids.map((id, i) => candidate(id, `c${i + 1}`)));
    for (const a of dots) for (const b of dots) {
      if (a !== b) expect(Math.hypot(place(a).x - place(b).x, place(a).y - place(b).y)).toBeGreaterThan(0.05);
    }
    expect(new Set(dots.map((d) => d.distance))).toEqual(new Set([0]));
  });
  it("handles an empty collection", () => {
    expect(layoutMap({ total: 0, documents: [], chunk_ids: [], document_index: [], scores: [] }, [])).toEqual({ dots: [], rings: [] });
  });
});
