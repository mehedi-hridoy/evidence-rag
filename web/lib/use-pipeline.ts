"use client";

import { useQuery } from "@tanstack/react-query";
import { useCallback, useEffect, useState, useSyncExternalStore } from "react";
import { ApiError, listGenerations } from "./api";
import { fromTrace, isFixedReply, replayAt, replayLength, type Pipeline } from "./pipeline";
import { getSimilarities, getTrace, type TraceView } from "./workbench-api";

export interface StoredAnswer {
  trace: TraceView;
  pipeline: Pipeline;
}

function ifGone(e: unknown): [] {
  if (e instanceof ApiError && e.notFound) return [];
  throw e;
}

/** A trace with the text and verdicts of the chat answer it belongs to. */
export async function loadAnswer(traceId: string): Promise<StoredAnswer> {
  const trace = await getTrace(traceId);
  const chat = trace.links.chat;
  // A chat can be deleted while its trace stays: then there is no text to show.
  const generations = chat ? await listGenerations(chat.message_id).catch(ifGone) : [];
  const generation = generations.find((g) => g.id === chat?.generation_id) ?? null;
  return { trace, pipeline: fromTrace(trace, generation) };
}

/** The map's data. While the next question is searched, the previous passages stay on the map. */
export const useSimilarities = (p: Pipeline) =>
  useQuery({
    queryKey: ["wb", "similarities", p.buildId, p.query],
    queryFn: () => getSimilarities(p.buildId!, p.query!),
    enabled: p.buildId !== null && p.query !== null && !isFixedReply(p),
    staleTime: Infinity,
    placeholderData: (previous) => previous,
  });

const REDUCED = "(prefers-reduced-motion: reduce)";
export function useReducedMotion(): boolean {
  return useSyncExternalStore(
    (onChange) => {
      const q = window.matchMedia?.(REDUCED);
      q?.addEventListener("change", onChange);
      return () => q?.removeEventListener("change", onChange);
    },
    () => window.matchMedia?.(REDUCED).matches ?? false,
    () => false,
  );
}

const TICK_MS = 60;

/** Plays a finished answer again, once by itself as soon as `ready`. Never with reduced motion. */
export function useReplay(full: Pipeline, ready: boolean) {
  const reduced = useReducedMotion();
  const [elapsed, setElapsed] = useState(0);
  const [playing, setPlaying] = useState(true);
  const active = playing && !reduced;
  useEffect(() => {
    if (!active || !ready) return;
    const start = performance.now();
    const id = setInterval(() => {
      const t = performance.now() - start;
      setElapsed(t);
      if (t >= replayLength(full)) setPlaying(false);
    }, TICK_MS);
    return () => clearInterval(id);
  }, [active, full, ready]);
  const play = useCallback(() => {
    setElapsed(0);
    setPlaying(true);
  }, []);
  return { shown: active ? replayAt(full, elapsed) : full, playing: active, play, canPlay: !reduced };
}
