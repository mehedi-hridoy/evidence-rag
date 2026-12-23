// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Composer } from "./composer";

afterEach(cleanup);

function setup(over: Partial<React.ComponentProps<typeof Composer>> = {}) {
  const props = {
    value: "আমার প্রশ্ন",
    onChange: vi.fn(),
    onSubmit: vi.fn(),
    onStop: vi.fn(),
    busy: false,
    stopping: false,
    ready: true,
    autoFocus: false,
    ...over,
  };
  render(<Composer {...props} />);
  return { ...props, box: screen.getByRole("textbox", { name: "Ask a question" }) };
}

describe("Composer", () => {
  it("Enter sends; Shift+Enter is left to the textarea to add a line", () => {
    const { box, onSubmit } = setup();
    // fireEvent returns false when the default (inserting a newline) was prevented.
    expect(fireEvent.keyDown(box, { key: "Enter", shiftKey: true })).toBe(true);
    expect(onSubmit).not.toHaveBeenCalled();
    expect(fireEvent.keyDown(box, { key: "Enter" })).toBe(false);
    expect(onSubmit).toHaveBeenCalledTimes(1);
  });

  it("Enter during input-method composition does not send", () => {
    const { box, onSubmit } = setup();
    expect(fireEvent.keyDown(box, { key: "Enter", isComposing: true })).toBe(true);
    expect(fireEvent.keyDown(box, { key: "Enter", keyCode: 229 })).toBe(true);
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it("does not send a blank message and tags Bangla input", () => {
    const { box, onSubmit } = setup({ value: "  \n " });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(onSubmit).not.toHaveBeenCalled();
    expect((screen.getByRole("button", { name: "Send" }) as HTMLButtonElement).disabled).toBe(true);
    cleanup();
    expect(setup().box.getAttribute("lang")).toBe("bn");
  });

  it("shows Stop instead of Send while answering, and Enter does nothing", () => {
    const { box, onSubmit, onStop } = setup({ busy: true });
    expect(screen.queryByRole("button", { name: "Send" })).toBeNull();
    fireEvent.keyDown(box, { key: "Enter" });
    expect(onSubmit).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    expect(onStop).toHaveBeenCalledTimes(1);
  });

  it("is disabled without an index", () => {
    const { box } = setup({ ready: false });
    expect((box as HTMLTextAreaElement).disabled).toBe(true);
  });
});

describe("Composer focus and hints", () => {
  const wide = (matches: boolean) => vi.stubGlobal("matchMedia", () => ({ matches }));
  afterEach(() => vi.unstubAllGlobals());

  it("takes focus on a desktop, not on a phone", () => {
    wide(false);
    expect(setup({ autoFocus: true }).box).not.toBe(document.activeElement);
    cleanup();
    wide(true);
    expect(setup({ autoFocus: true }).box).toBe(document.activeElement);
  });

  it("does not claim there is no index while that is unknown", () => {
    const { box } = setup({ ready: false, loading: true });
    expect(box.getAttribute("placeholder")).toBe("Ask a question...");
  });

  it("locks the picker while a question is being sent", () => {
    setup({ busy: true, footer: <button type="button">pick</button> });
    expect(screen.getByText("pick").matches(":disabled")).toBe(true);
  });
});

describe("Composer autofocus", () => {
  const props = {
    value: "",
    onChange: vi.fn(),
    onSubmit: vi.fn(),
    onStop: vi.fn(),
    busy: false,
    stopping: false,
    autoFocus: true,
  };
  const becomeReady = (around: React.ReactNode) => {
    vi.stubGlobal("matchMedia", () => ({ matches: true }));
    const tree = (ready: boolean) => (
      <>
        {around}
        <Composer {...props} ready={ready} />
      </>
    );
    const view = render(tree(false));
    (document.querySelector("input[data-first]") as HTMLInputElement | null)?.focus();
    view.rerender(tree(true));
    return screen.getByRole("textbox", { name: "Ask a question" });
  };
  afterEach(() => vi.unstubAllGlobals());

  it("focuses the question once ready", () => {
    const box = becomeReady(null);
    expect(document.activeElement).toBe(box);
  });

  it("leaves the focus in an open dialog", () => {
    becomeReady(
      <div role="dialog" aria-modal="true">
        <input data-first aria-label="Search chats" />
      </div>,
    );
    expect(document.activeElement?.getAttribute("aria-label")).toBe("Search chats");
  });

  it("leaves the focus in a field being edited", () => {
    becomeReady(<input data-first aria-label="Chat title" />);
    expect(document.activeElement?.getAttribute("aria-label")).toBe("Chat title");
  });
});
