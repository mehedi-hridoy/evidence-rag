// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { ResizeHandle, usePanelWidth } from "./resize-handle";

beforeEach(() => {
  window.localStorage.clear();
  // jsdom has no real pointer to capture.
  Element.prototype.setPointerCapture = () => {};
});
afterEach(cleanup);

function Panel({ side }: { side: "left" | "right" }) {
  const panel = usePanelWidth("w", { min: 200, max: 480, initial: 260 });
  return <ResizeHandle panel={panel} side={side} label="Resize" controls="x" />;
}
const handle = () => screen.getByRole("separator", { name: "Resize" });
const now = () => Number(handle().getAttribute("aria-valuenow"));
function drag(from: number, to: number) {
  fireEvent.pointerDown(handle(), { button: 0, clientX: from });
  fireEvent.pointerMove(handle(), { clientX: to });
  fireEvent.pointerUp(handle());
}

describe("ResizeHandle", () => {
  it("drags within the limits, stops on release and resets on double click", () => {
    render(<Panel side="left" />);
    drag(260, 300);
    expect(now()).toBe(300);
    fireEvent.pointerMove(handle(), { clientX: 400 });
    expect(now()).toBe(300);
    drag(300, 2000);
    expect(now()).toBe(480);
    drag(480, 0);
    expect(now()).toBe(200);
    fireEvent.doubleClick(handle());
    expect(now()).toBe(260);
  });

  it("widens a right-hand panel when dragged left", () => {
    render(<Panel side="right" />);
    drag(500, 460);
    expect(now()).toBe(300);
  });

  it("resizes from the keyboard", () => {
    render(<Panel side="left" />);
    fireEvent.keyDown(handle(), { key: "ArrowRight" });
    expect(now()).toBe(276);
    fireEvent.keyDown(handle(), { key: "End" });
    expect(now()).toBe(480);
    fireEvent.keyDown(handle(), { key: "Home" });
    expect(now()).toBe(200);
  });

  it("remembers the width and ignores a broken stored value", () => {
    const first = render(<Panel side="left" />);
    drag(260, 330);
    first.unmount();
    const second = render(<Panel side="left" />);
    expect(now()).toBe(330);
    second.unmount();
    window.localStorage.setItem("w", "abc");
    render(<Panel side="left" />);
    expect(now()).toBe(260);
  });
});
