// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { LINES, PARTS, STEPS } from "@/lib/architecture";
import { SystemDiagram } from "./system-diagram";

vi.mock("@/components/app-shell", () => ({ AppShell: ({ children }: { children: React.ReactNode }) => children }));
beforeEach(() => void vi.useFakeTimers());
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});
const current = () => document.querySelector('[aria-current="step"]')?.textContent;

it("plays every step, starts over, and stops on a chosen one", () => {
  render(<SystemDiagram />);
  for (const s of [...STEPS, STEPS[0]]) {
    expect(current()).toContain(s.title);
    act(() => void vi.advanceTimersByTime(3200));
  }
  fireEvent.click(screen.getByRole("button", { name: /Check every sentence/ }));
  act(() => void vi.advanceTimersByTime(20_000));
  expect(current()).toContain("Check every sentence");
  expect([...document.querySelectorAll("[data-on]")].map((e) => e.getAttribute("data-part"))).toEqual(["write", "check", "checker"]);
  fireEvent.click(screen.getByRole("button", { name: "Play" }));
  act(() => void vi.advanceTimersByTime(3200));
  expect(current()).toContain("Show it with its sources");
});

it("does not move with reduced motion", () => {
  vi.stubGlobal("matchMedia", () => ({ matches: true, addEventListener() {}, removeEventListener() {} }));
  render(<SystemDiagram />);
  act(() => void vi.advanceTimersByTime(20_000));
  expect(current()).toContain(STEPS[0].title);
  expect(document.querySelector("animateMotion")).toBeNull();
  expect(screen.queryByRole("button", { name: "Pause" })).toBeNull();
});

it("uses every part and every line in some step", () => {
  expect(new Set(STEPS.flatMap((s) => s.parts))).toEqual(new Set(Object.keys(PARTS)));
  expect(new Set(STEPS.flatMap((s) => s.lines))).toEqual(new Set(Object.keys(LINES)));
});
