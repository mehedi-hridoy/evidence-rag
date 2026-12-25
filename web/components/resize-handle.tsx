"use client";

import { useRef } from "react";
import type { PanelWidth } from "@/lib/panels";
import { cn } from "@/lib/utils";

const STEP = 16;

/**
 * The draggable edge of a side panel. `side` is where the panel sits, so dragging away from it
 * widens the panel. Arrow keys resize too, Home and End go to the limits, a double click resets.
 */
export function ResizeHandle({
  panel,
  side,
  label,
  controls,
  className,
}: {
  panel: PanelWidth;
  side: "left" | "right";
  label: string;
  controls: string;
  className?: string;
}) {
  const drag = useRef<{ x: number; width: number } | null>(null);
  const sign = side === "left" ? 1 : -1;
  const stop = () => {
    drag.current = null;
  };
  return (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label={label}
      aria-controls={controls}
      aria-valuenow={panel.width}
      aria-valuemin={panel.min}
      aria-valuemax={panel.max}
      tabIndex={0}
      title="Drag to resize, double-click to reset"
      className={cn(
        "relative z-10 -mx-1 w-2 shrink-0 cursor-col-resize touch-none select-none outline-none",
        "after:absolute after:inset-y-0 after:left-1/2 after:w-0.5 after:-translate-x-1/2 hover:after:bg-neutral-400 focus-visible:after:bg-neutral-500 active:after:bg-neutral-500",
        className,
      )}
      onPointerDown={(e) => {
        if (e.button !== 0) return;
        e.currentTarget.setPointerCapture?.(e.pointerId);
        drag.current = { x: e.clientX, width: panel.width };
      }}
      onPointerMove={(e) => {
        if (drag.current) panel.set(drag.current.width + sign * (e.clientX - drag.current.x));
      }}
      onPointerUp={stop}
      onPointerCancel={stop}
      onDoubleClick={panel.reset}
      onKeyDown={(e) => {
        const to = {
          ArrowRight: panel.width + sign * STEP,
          ArrowLeft: panel.width - sign * STEP,
          Home: panel.min,
          End: panel.max,
        }[e.key];
        if (to === undefined) return;
        e.preventDefault();
        panel.set(to);
      }}
    />
  );
}
