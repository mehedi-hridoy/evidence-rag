// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CHAT_MIN, useSidebarWidth, useSourceWidth } from "@/lib/panels";
import { SIDEBAR_WIDTH_KEY, SOURCE_WIDTH_KEY } from "@/lib/use-stored";
import { ResizeHandle } from "./resize-handle";

beforeEach(() => {
  window.localStorage.clear();
  window.innerWidth = 1920;
  // jsdom has no real pointer to capture.
  Element.prototype.setPointerCapture = () => {};
});
afterEach(cleanup);

function resizeWindow(width: number) {
  window.innerWidth = width;
  window.dispatchEvent(new Event("resize"));
}

function Sidebar() {
  return <ResizeHandle panel={useSidebarWidth()} side="left" label="Resize" controls="x" />;
}
function Source() {
  return <ResizeHandle panel={useSourceWidth()} side="right" label="Resize" controls="x" />;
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
    render(<Sidebar />);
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
    render(<Source />);
    drag(500, 460);
    expect(now()).toBe(456);
  });

  it("resizes from the keyboard", () => {
    render(<Sidebar />);
    fireEvent.keyDown(handle(), { key: "ArrowRight" });
    expect(now()).toBe(276);
    fireEvent.keyDown(handle(), { key: "End" });
    expect(now()).toBe(480);
    fireEvent.keyDown(handle(), { key: "Home" });
    expect(now()).toBe(200);
  });

  it("remembers the width and ignores a broken stored value", () => {
    const first = render(<Sidebar />);
    drag(260, 330);
    first.unmount();
    const second = render(<Sidebar />);
    expect(now()).toBe(330);
    second.unmount();
    window.localStorage.setItem(SIDEBAR_WIDTH_KEY, "abc");
    render(<Sidebar />);
    expect(now()).toBe(260);
  });

  it("leaves room for the chat with both panels at their widest, and says the real width", () => {
    window.localStorage.setItem(SIDEBAR_WIDTH_KEY, "480");
    window.localStorage.setItem(SOURCE_WIDTH_KEY, "800");
    for (const win of [1024, 1280, 1440, 1920]) {
      resizeWindow(win);
      const a = render(<Sidebar />);
      const sidebar = now();
      a.unmount();
      const b = render(<Source />);
      expect(win - sidebar - now()).toBeGreaterThanOrEqual(CHAT_MIN);
      expect(now()).toBeLessThanOrEqual(Number(handle().getAttribute("aria-valuemax")));
      b.unmount();
    }
  });

  it("gets the chosen width back when the window grows again", () => {
    window.localStorage.setItem(SOURCE_WIDTH_KEY, "800");
    render(<Source />);
    act(() => resizeWindow(1024));
    expect(now()).toBe(404);
    act(() => resizeWindow(1920));
    expect(now()).toBe(800);
  });

  it("still resizes when localStorage is blocked", () => {
    const blocked = () => {
      throw new Error("blocked");
    };
    const get = vi.spyOn(Storage.prototype, "getItem").mockImplementation(blocked);
    const set = vi.spyOn(Storage.prototype, "setItem").mockImplementation(blocked);
    render(<Sidebar />);
    drag(260, 300);
    expect(now()).toBe(300);
    get.mockRestore();
    set.mockRestore();
  });
});
