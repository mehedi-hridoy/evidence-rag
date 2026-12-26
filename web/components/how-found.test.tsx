// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { strip, found } from "@/lib/found";
import { getTrace, type TraceView } from "@/lib/workbench-api";

const chunk = (n: number, title: string) => ({
  document_id: "d", filename: "book.pdf", heading_path: [title, `Page ${n}`], start: n * 10, end: n * 10 + 9, token_count: 9, preview: "",
});
const trace = {
  query: "trojans", rewritten_query: "what are trojans",
  stages: {
    vector: { hits: [], ms: 40 },
    context: { chunks: ["a", "b", "x"], reasons: ["section", "word", "meaning"], places: [500, 10, 3], passages: 1000 },
    generate: { total_ms: 1200 },
    verify: { ms: 900, claims: 2 },
  },
  chunks: { a: chunk(5, "Trojans"), b: chunk(1, "Keys") },
} as unknown as TraceView;

vi.mock("@/lib/workbench-api", () => ({ getTrace: vi.fn(async () => trace) }));
import { HowFound } from "./how-found";

afterEach(cleanup);

it("tells what was read and why, and opens a passage", async () => {
  const onOpen = vi.fn();
  render(
    <QueryClientProvider client={new QueryClient()}>
      <HowFound traceId="t" cited={new Set(["c1"])} flagged={1} onOpen={onOpen} />
    </QueryClientProvider>,
  );
  const box = await screen.findByRole("region", { name: "How this answer was found" });
  expect(box.textContent).toContain("Read 2 of 1000 passages");
  expect(box.textContent).toContain("Searched for: what are trojans");
  expect(box.textContent).toContain("about “Trojans”");
  expect(box.textContent).toContain("2 statements with the quoted passages: 1 could not be confirmed.");
  fireEvent.click(screen.getByRole("button", { name: "Rare word: open passage c2" }));
  expect(onOpen.mock.calls[0][0]).toMatchObject({ marker: "c2", start_char: 10, filename: "book.pdf" });
});

it("places the passages on a strip of limited length", () => {
  const cells = strip(found(trace), 100);
  expect(cells).toHaveLength(100);
  expect(cells.flatMap((c, i) => (c ? [[i, c.source.marker]] : []))).toEqual([[1, "c2"], [50, "c1"]]);
});

it("claims no reason for a summary or an older answer", () => {
  const old = { ...trace, stages: { context: { chunks: ["a"] } } } as unknown as TraceView;
  expect(found(old).reads.map((r) => r.reason)).toEqual([null]);
  expect(strip(found(old))).toEqual([]);
});

it("a check that did not finish is not a pass", async () => {
  const failed = { ...trace, stages: { ...trace.stages, verify: { ms: 5, claims: 2, error: "parse_error" } } } as unknown as TraceView;
  vi.mocked(getTrace).mockResolvedValueOnce(failed);
  render(
    <QueryClientProvider client={new QueryClient()}>
      <HowFound traceId="u" cited={new Set()} flagged={0} onOpen={vi.fn()} />
    </QueryClientProvider>,
  );
  const box = await screen.findByRole("region");
  expect(box.textContent).toContain("could not be checked");
  expect(box.textContent).not.toContain("backed");
});

it("shortens a title that is a whole paragraph", async () => {
  const long = { ...trace, chunks: { ...trace.chunks, a: chunk(5, "word ".repeat(40)) } } as unknown as TraceView;
  vi.mocked(getTrace).mockResolvedValueOnce(long);
  render(
    <QueryClientProvider client={new QueryClient()}>
      <HowFound traceId="v" cited={new Set()} flagged={0} onOpen={vi.fn()} />
    </QueryClientProvider>,
  );
  expect((await screen.findByRole("region")).textContent).toMatch(/about “(word ){13}word...”/);
});
