"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import {
  ApiError,
  cancelGeneration,
  createConversation,
  listConversations,
  listGenerations,
  listMessages,
  sendMessage,
  streamGeneration,
} from "./api";
import { describeSendError, isTerminalEvent } from "./chat-model";
import { asked, fromTrace, isFixedReply, onEvent, replayAt, replayLength, type Pipeline } from "./pipeline";
import { getSimilarities, getTrace, type TraceView } from "./workbench-api";

export interface StoredAnswer {
  trace: TraceView;
  pipeline: Pipeline;
  conversationId: string | null;
}

const isGone = (e: unknown) => e instanceof ApiError && e.notFound;
function ifGone(e: unknown): [] {
  if (isGone(e)) return [];
  throw e;
}

/** A trace with the text and verdicts of the chat answer it belongs to. */
export async function loadAnswer(traceId: string): Promise<StoredAnswer> {
  const trace = await getTrace(traceId);
  const chat = trace.links.chat;
  // A chat can be deleted while its trace stays: then there is no text to show.
  const generations = chat ? await listGenerations(chat.message_id).catch(ifGone) : [];
  const generation = generations.find((g) => g.id === chat?.generation_id) ?? null;
  return { trace, pipeline: fromTrace(trace, generation), conversationId: chat?.conversation_id ?? null };
}

/** How many recent chats are looked at for an answer worth replaying. */
const RECENT = 5;

/** The newest finished chat answer that searched the documents, or null. */
export async function loadLatestAnswer(): Promise<StoredAnswer | null> {
  const chats = await listConversations(null, RECENT);
  for (const chat of chats.items) {
    const page = await listMessages(chat.id);
    const done = page.items.filter(
      (m) => m.generation?.status === "completed" && m.generation.trace_id && m.generation.finish_reason !== "small_talk",
    );
    const traceId = done.at(-1)?.generation?.trace_id;
    if (traceId) return loadAnswer(traceId);
  }
  return null;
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

const message = (e: unknown) =>
  e instanceof ApiError
    ? describeSendError(e.code, e.message)
    : e instanceof Error
      ? e.message
      : "Something went wrong";

/** Ask a question and follow it live. Questions about one collection share one chat. */
export function useAsk() {
  const qc = useQueryClient();
  const [live, setLive] = useState<Pipeline | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [chat, setChat] = useState<{ id: string; collectionId: string } | null>(null);
  const [traceId, setTraceId] = useState<string | null>(null);
  const generation = useRef<string | null>(null);
  const stopWanted = useRef(false);
  const abort = useRef<AbortController | null>(null);
  useEffect(() => () => abort.current?.abort(), []); // the server finishes the answer anyway

  const cancel = (id: string) =>
    cancelGeneration(id).catch((e: unknown) => {
      setStopping(false);
      setError(message(e));
    });

  const ask = async (question: string, collectionId: string): Promise<boolean> => {
    if (busy) return false;
    const before = live;
    const same = chat?.collectionId === collectionId ? chat : null;
    const ctrl = new AbortController();
    abort.current = ctrl;
    stopWanted.current = false;
    setBusy(true);
    setError(null);
    setTraceId(null);
    setLive(asked(question, same !== null));
    let accepted = false;
    try {
      const start = async () => {
        const id = (await createConversation(collectionId)).id;
        setChat({ id, collectionId });
        return sendMessage(id, question, crypto.randomUUID());
      };
      const sent = same
        ? await sendMessage(same.id, question, crypto.randomUUID()).catch((e: unknown) => {
            if (!isGone(e)) throw e;
            setLive(asked(question, false)); // the chat was removed meanwhile: start a new one
            return start();
          })
        : await start();
      accepted = true;
      generation.current = sent.generation_id;
      if (stopWanted.current) void cancel(sent.generation_id);
      await streamGeneration(
        sent.generation_id,
        (e) => {
          let payload: Record<string, unknown> = {};
          try {
            payload = JSON.parse(e.data) as Record<string, unknown>;
          } catch {
            /* a heartbeat has no body */
          }
          setLive((p) => p && onEvent(p, e.event, payload));
          return isTerminalEvent(e.event);
        },
        ctrl.signal,
      );
      // The stored answer adds the exact time of every step.
      const generations = await listGenerations(sent.assistant_message_id);
      const stored = generations.find((g) => g.id === sent.generation_id);
      if (stored?.trace_id && !ctrl.signal.aborted) {
        const answer = await loadAnswer(stored.trace_id);
        setLive((p) => p && { ...answer.pipeline, error: p.error ?? answer.pipeline.error });
        setTraceId(stored.trace_id);
      }
    } catch (e) {
      if (!ctrl.signal.aborted) {
        setError(message(e));
        if (!accepted) setLive(before);
        else setLive((p) => p && (p.outcome === "running" ? { ...p, stage: "done", outcome: "failed", error: "The connection was lost. The answer is in your chats." } : p));
      }
    } finally {
      generation.current = null;
      if (!ctrl.signal.aborted) {
        setBusy(false);
        setStopping(false);
        void qc.invalidateQueries({ queryKey: ["conversations"] });
      }
    }
    return accepted;
  };

  const stop = async () => {
    if (!busy) return;
    setStopping(true);
    stopWanted.current = true; // before the answer has an id, it is stopped as soon as it gets one
    if (generation.current) await cancel(generation.current);
  };

  return { live, busy, stopping, error, traceId, conversationId: chat?.id ?? null, ask, stop };
}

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
