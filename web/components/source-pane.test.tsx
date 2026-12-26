// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useCallback, useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Source } from "@/lib/chat-model";
import { getPassage } from "@/lib/api";
import { MarkdownText } from "./markdown-text";
import { SourcePane } from "./source-pane";

vi.mock("@/lib/api", () => ({ getPassage: vi.fn(() => new Promise(() => {})) }));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const source = (marker: string): Source => ({
  marker,
  chunk_id: "k",
  document_id: "d",
  filename: "f.md",
  start_char: 0,
  end_char: 1,
});
const sources = { c1: source("c1"), c2: source("c2") };

/** The real renderer and pane, wired as the chat route wires them. */
function Harness() {
  const [active, setActive] = useState<Source | null>(null);
  const close = useCallback(() => setActive(null), []);
  return (
    <QueryClientProvider client={new QueryClient()}>
      <div data-shell="">
        <button type="button">behind</button>
        <div>
          <MarkdownText
            text="One [c1]. Two [c2]."
            sources={sources}
            activeMarker={active?.marker ?? null}
            onOpenSource={setActive}
          />
        </div>
        {active && <SourcePane source={active} onClose={close} />}
      </div>
    </QueryClientProvider>
  );
}

const chip = (name: string) => screen.getByRole("button", { name });
/** A keyboard activation: the chip has focus when it is clicked. */
function use(name: string) {
  chip(name).focus();
  fireEvent.click(chip(name));
}

describe("closing the source panel", () => {
  it("returns focus to the citation that opened it, by Escape or the close button", () => {
    render(<Harness />);
    const first = chip("c1");
    use("c1");
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Close source" }));
    expect(chip("c1")).toBe(first); // not remounted
    fireEvent.keyDown(window, { key: "Escape" });
    expect(document.activeElement).toBe(first);

    use("c1");
    use("c2"); // switch while open: the later chip wins
    fireEvent.click(screen.getByRole("button", { name: "Close source" }));
    expect(document.activeElement).toBe(chip("c2"));
  });

  it("takes the page behind it out of reach on a narrow screen only", () => {
    const media = (matches: boolean) =>
      vi.stubGlobal("matchMedia", () => ({
        matches,
        addEventListener: () => {},
        removeEventListener: () => {},
      }));
    const behind = () => screen.getByText("behind") as HTMLButtonElement;

    media(true);
    render(<Harness />);
    use("c1");
    expect(behind().inert).toBe(true);
    fireEvent.keyDown(window, { key: "Escape" });
    expect(behind().inert).toBe(false);
    expect(document.activeElement).toBe(chip("c1"));

    media(false);
    use("c1");
    expect(behind().inert).toBeFalsy();
  });
});

describe("the cited passage", () => {
  const TEXT = "Staff receive 23 days of paid leave per year. Laptops must be locked.";
  async function show(claims: string[]) {
    vi.mocked(getPassage).mockResolvedValueOnce({
      document_id: "d", filename: "f.md", start: 0, end: TEXT.length, before: "Before. ", text: TEXT, after: " After.",
    } as Awaited<ReturnType<typeof getPassage>>);
    render(
      <QueryClientProvider client={new QueryClient()}>
        <SourcePane source={{ ...source("c1"), claims }} onClose={() => {}} />
      </QueryClientProvider>,
    );
    const passage = await screen.findByTestId("cited-passage");
    return { passage, marks: [...passage.querySelectorAll("mark")].map((m) => m.textContent) };
  }

  it("marks the closest sentence, keeps the whole passage visible as the source, and says it is a match", async () => {
    const { passage, marks } = await show(["Staff get 23 days of paid leave."]);
    expect(passage.textContent).toBe(TEXT);
    expect(marks).toEqual(["Staff receive 23 days of paid leave per year."]);
    expect(screen.getByText(/closest match to the answer/)).toBeTruthy();
  });

  it("marks the whole passage when no sentence is close", async () => {
    const { marks } = await show(["The canteen closes early on Friday."]);
    expect(marks).toEqual([TEXT]);
    expect(screen.queryByText(/closest match/)).toBeNull();
    expect(screen.getByText("The highlighted passage is the cited source.")).toBeTruthy();
  });
});
