"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  ApiError,
  cancelGeneration,
  createConversation,
  isFinal,
  listMessages,
  regenerateMessage,
  sendMessage,
  streamGeneration,
} from "./api";
import {
  applyEvent,
  describeSendError,
  fromApiMessage,
  isTerminalEvent,
  mergeMessages,
  type ChatMessage,
} from "./chat-model";

const MAX_RESUMES = 5;

function parse(data: string): Record<string, unknown> {
  try {
    const v: unknown = JSON.parse(data);
    return typeof v === "object" && v !== null ? (v as Record<string, unknown>) : {};
  } catch {
    return {};
  }
}

const errText = (e: unknown) => (e instanceof Error ? e.message : "Something went wrong");

export interface UseConversationOptions {
  collectionId: string;
  /** Conversation to load on mount; null starts a new one on first send. */
  initialConversationId: string | null;
  /** Called once when a new conversation is created by the first send. */
  onCreated?: (id: string, collectionId: string) => void;
}

/**
 * Chat state for one conversation. REST is the source of truth: after every terminal event
 * (or stream end) the latest page is refetched. A generation still `streaming` on load is
 * resumed by replaying its event log from the start.
 */
export function useConversation({
  collectionId,
  initialConversationId,
  onCreated,
}: UseConversationOptions) {
  const qc = useQueryClient();
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [loading, setLoading] = useState(initialConversationId !== null);
  const [sending, setSending] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [failure, setFailure] = useState<{ message: string; kind: "send" | "load"; final?: boolean } | null>(null);
  const [olderBefore, setOlderBefore] = useState<number | null>(null);

  const convId = useRef<string | null>(initialConversationId);
  const abort = useRef<AbortController | null>(null);
  const streamingGen = useRef<string | null>(null);
  const lifeRef = useRef<AbortController>(new AbortController());
  const inFlight = useRef(false);
  const pendingKey = useRef<{ content: string; key: string } | null>(null);
  const onCreatedRef = useRef(onCreated);
  useEffect(() => {
    onCreatedRef.current = onCreated;
  });

  const patchByGen = useCallback((genId: string, fn: (m: ChatMessage) => ChatMessage) => {
    setMessages((ms) => ms.map((m) => (m.generationId === genId ? fn(m) : m)));
  }, []);

  const streamGen = useCallback(
    async (
      genId: string,
      attempt: number,
      after: (attempt: number, life: AbortSignal) => Promise<void>,
      life: AbortSignal,
    ) => {
      abort.current?.abort();
      const ctrl = new AbortController();
      abort.current = ctrl;
      streamingGen.current = genId;
      // Replay starts from seq 1, so drop whatever partial state this message has.
      patchByGen(genId, (m) => ({ ...m, text: "", sources: {}, status: "streaming", error: null }));
      let terminal = false;
      try {
        await streamGeneration(
          genId,
          (e) => {
            const payload = parse(e.data);
            patchByGen(genId, (m) => applyEvent(m, e.event, payload));
            if (isTerminalEvent(e.event)) {
              terminal = true;
              return true;
            }
          },
          ctrl.signal,
        );
      } catch (err) {
        if (ctrl.signal.aborted) return;
        // 404/409: the generation is gone or no longer live; REST has the final state.
        if (!(err instanceof ApiError && (err.status === 404 || err.status === 409))) {
          setFailure({ message: errText(err), kind: "load" });
        }
      }
      if (ctrl.signal.aborted || life.aborted) return;
      streamingGen.current = null;
      setStopping(false);
      void qc.invalidateQueries({ queryKey: ["conversations"] });
      if (!terminal) await new Promise((r) => setTimeout(r, 500 * (attempt + 1)));
      if (life.aborted) return;
      await after(terminal ? MAX_RESUMES : attempt + 1, life);
    },
    [patchByGen, qc],
  );

  const reconcile = useCallback(
    async function reconcileSelf(attempt: number, life: AbortSignal): Promise<void> {
      const id = convId.current;
      if (!id) return;
      try {
        const page = await listMessages(id);
        if (life.aborted) return;
        const fetched = page.items.map(fromApiMessage);
        // The older-pages cursor is owned by the initial load and loadOlder, not by this refresh.
        setMessages((ms) => mergeMessages(ms, fetched));
        const live = fetched.find((m) => m.status === "streaming" && m.generationId);
        if (live && !streamingGen.current && attempt < MAX_RESUMES) {
          void streamGen(live.generationId as string, attempt, reconcileSelf, life);
        }
      } catch (err) {
        if (!life.aborted) setFailure({ message: errText(err), kind: "load" });
      }
    },
    [streamGen],
  );
  // Initial load (and resume of a live generation after a page reload). `life` is per effect
  // run, so stale async work from a StrictMode double-mount stops itself.
  useEffect(() => {
    const life = new AbortController();
    lifeRef.current = life;
    const id = initialConversationId;
    if (id) {
      void (async () => {
        try {
          const page = await listMessages(id);
          if (life.signal.aborted) return;
          const fetched = page.items.map(fromApiMessage);
          setMessages(fetched);
          setOlderBefore(page.next_before_seq);
          setLoading(false);
          const live = fetched.find((m) => m.status === "streaming" && m.generationId);
          if (live) void streamGen(live.generationId as string, 0, reconcile, life.signal);
        } catch (err) {
          if (life.signal.aborted) return;
          setLoading(false);
          setFailure({ message: err instanceof ApiError && err.notFound ? "Conversation not found." : errText(err), kind: "load" });
        }
      })();
    }
    return () => {
      life.abort();
      abort.current?.abort(); // closes the stream only; the server keeps generating
    };
  }, [initialConversationId, streamGen, reconcile]);

  const busy = sending || messages.some((m) => m.role === "assistant" && m.status === "streaming");

  /**
   * Resolves true when the message was accepted (so the caller can clear its input). `fresh` leaves
   * the open conversation and starts a new one in `inCollection`.
   */
  const send = useCallback(
    async (text: string, inCollection: string = collectionId, fresh = false): Promise<boolean> => {
      const content = text.trim();
      if (!content || busy || inFlight.current) return false;
      inFlight.current = true;
      setFailure(null);
      setSending(true);
      // One key per composed message: a retry after a lost response replays instead of duplicating.
      if (pendingKey.current?.content !== content) {
        pendingKey.current = { content, key: crypto.randomUUID() };
      }
      try {
        if (!convId.current || fresh) {
          const c = await createConversation(inCollection);
          if (convId.current) {
            abort.current?.abort();
            streamingGen.current = null;
            setMessages([]);
            setOlderBefore(null);
          }
          convId.current = c.id;
          onCreatedRef.current?.(c.id, inCollection);
          void qc.invalidateQueries({ queryKey: ["conversations"] });
        }
        const sent = await sendMessage(convId.current, content, pendingKey.current.key);
        pendingKey.current = null;
        const user = fromApiMessage(sent.user_message);
        const assistant: ChatMessage = {
          id: sent.assistant_message_id,
          seq: user.seq + 1,
          role: "assistant",
          text: "",
          status: "streaming",
          generationId: sent.generation_id,
          sources: {},
          error: null,
          finishReason: null,
          traceId: null,
          unsupported: [],
        };
        setMessages((ms) => mergeMessages(ms, [user, assistant]));
        void streamGen(sent.generation_id, 0, reconcile, lifeRef.current.signal);
        return true;
      } catch (err) {
        if (err instanceof ApiError) {
          setFailure({ message: describeSendError(err.code, err.message), kind: "send", final: isFinal(err) });
          if (err.code === "generation_in_progress") void reconcile(0, lifeRef.current.signal);
        } else {
          setFailure({ message: errText(err), kind: "send" });
        }
        return false;
      } finally {
        inFlight.current = false;
        setSending(false);
      }
    },
    [busy, collectionId, qc, reconcile, streamGen],
  );

  /** Re-run the last answer as a new generation; it streams into the same message. */
  const regenerate = useCallback(
    async (messageId: string): Promise<void> => {
      const target = messages.find((m) => m.id === messageId);
      if (!target || busy || inFlight.current || !convId.current) return;
      inFlight.current = true;
      setFailure(null);
      setSending(true);
      try {
        const res = await regenerateMessage(messageId, crypto.randomUUID());
        setMessages((ms) =>
          ms.map((m) =>
            m.id === messageId
              ? { ...m, generationId: res.generation_id, text: "", sources: {}, status: "streaming", error: null, unsupported: [], traceId: null, finishReason: null }
              : m,
          ),
        );
        void streamGen(res.generation_id, 0, reconcile, lifeRef.current.signal);
      } catch (err) {
        if (err instanceof ApiError) {
          setFailure({ message: describeSendError(err.code, err.message), kind: "load", final: isFinal(err) });
          if (err.code === "generation_in_progress" || err.code === "conflict") {
            void reconcile(0, lifeRef.current.signal);
          }
        } else {
          setFailure({ message: errText(err), kind: "load" });
        }
      } finally {
        inFlight.current = false;
        setSending(false);
      }
    },
    [busy, messages, reconcile, streamGen],
  );

  const stop = useCallback(async () => {
    const gen = messages.find((m) => m.status === "streaming" && m.generationId)?.generationId;
    if (!gen) return;
    setStopping(true);
    try {
      // The stream then delivers generation.cancelled with the partial text. If the generation
      // already ended, nothing more will arrive: reconcile so `stopping` cannot stick.
      const res = await cancelGeneration(gen);
      if (res.status !== "streaming") {
        setStopping(false);
        void reconcile(MAX_RESUMES, lifeRef.current.signal);
      }
    } catch (err) {
      setStopping(false);
      setFailure({ message: errText(err), kind: "load" });
    }
  }, [messages, reconcile]);

  const loadOlder = useCallback(async () => {
    const id = convId.current;
    if (!id || olderBefore == null) return;
    try {
      const page = await listMessages(id, olderBefore);
      setMessages((ms) => mergeMessages(ms, page.items.map(fromApiMessage)));
      setOlderBefore(page.next_before_seq);
    } catch (err) {
      setFailure({ message: errText(err), kind: "load" });
    }
  }, [olderBefore]);

  return { messages, loading, busy, stopping, error: failure?.message ?? null, errorKind: failure?.kind ?? null, errorFinal: failure?.final ?? false, hasOlder: olderBefore != null, send, regenerate, stop, loadOlder };
}
