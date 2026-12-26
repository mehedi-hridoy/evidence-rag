import { useSyncExternalStore } from "react";
import { SIDEBAR_KEY, SIDEBAR_WIDTH_KEY, SOURCE_WIDTH_KEY, useStored } from "./use-stored";

/** The chat column never gets narrower than this because of the panels beside it. */
export const CHAT_MIN = 360;
/** Below this width the source panel covers the page (Tailwind `lg`). */
const SOURCE_BESIDE = 1024;
const SIDEBAR = { min: 200, max: 480, initial: 260 };
const SOURCE = { min: 300, max: 800, initial: 416 };

const clamp = (n: number, min: number, max: number) => Math.round(Math.min(max, Math.max(min, n)));

/** What fits in a window of width `win`. The sidebar always leaves room for the source panel. */
export function sidebarMax(win: number) {
  return clamp(win - CHAT_MIN - (win >= SOURCE_BESIDE ? SOURCE.min : 0), SIDEBAR.min, SIDEBAR.max);
}
export function sourceMax(win: number, sidebar: number) {
  return clamp(win - CHAT_MIN - sidebar, SOURCE.min, SOURCE.max);
}

function subscribe(onChange: () => void) {
  window.addEventListener("resize", onChange);
  return () => window.removeEventListener("resize", onChange);
}
const useWindowWidth = () =>
  useSyncExternalStore(
    subscribe,
    () => window.innerWidth,
    () => 1280,
  );

export interface PanelWidth {
  width: number;
  min: number;
  max: number;
  set: (n: number) => void;
  reset: () => void;
}

/** The remembered width, cut to what fits now. A wider choice returns with a wider window. */
function usePanel(key: string, limits: typeof SIDEBAR, max: number): PanelWidth {
  const [stored, setStored] = useStored(key);
  const wanted = stored && Number.isFinite(Number(stored)) ? Number(stored) : limits.initial;
  return {
    width: clamp(wanted, limits.min, max),
    min: limits.min,
    max,
    set: (n) => setStored(String(clamp(n, limits.min, max))),
    reset: () => setStored(String(limits.initial)),
  };
}

export function useSidebarWidth(): PanelWidth {
  return usePanel(SIDEBAR_WIDTH_KEY, SIDEBAR, sidebarMax(useWindowWidth()));
}

export function useSourceWidth(): PanelWidth {
  const [collapsed] = useStored(SIDEBAR_KEY);
  const sidebar = useSidebarWidth().width;
  return usePanel(SOURCE_WIDTH_KEY, SOURCE, sourceMax(useWindowWidth(), collapsed === "1" ? 0 : sidebar));
}
