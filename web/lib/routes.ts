/** Pure routing helpers for the chat and collections pages. */

export const NEW_CHAT = "new";

/** A new chat with no collection chosen yet (the composer picks one). "/" goes here. */
export const newChatPath = `/chat/${NEW_CHAT}`;
export const chatHref = (conversationId: string) => `/chat/${encodeURIComponent(conversationId)}`;
export const newChatHref = (collectionId: string) =>
  `/chat/${NEW_CHAT}?collection=${encodeURIComponent(collectionId)}`;
/** Open to everyone, also before "Try the demo" and while the server sleeps. */
export const PRIVACY_PATH = "/privacy";
export const LIVE_PATH = "/workbench";
export const RESULTS_PATH = "/workbench/results";
export const runHref = (runId: string) => `/workbench/runs/${encodeURIComponent(runId)}`;
export const traceHref = (traceId: string) => `/workbench/traces/${encodeURIComponent(traceId)}`;

export interface ChatSession {
  /** Last route param seen. */
  param: string;
  /** Route param the thread was mounted for. */
  key: string;
  /** Counts mounts: `key` alone repeats (new -> created -> new), and the thread must not. */
  mount: number;
  /** Conversation id created in this session (URL changes to it without a remount). */
  created: string | null;
}

export const initialSession = (param: string): ChatSession => ({
  param,
  key: param,
  mount: 0,
  created: null,
});

/**
 * Route param changed: remount unless it is just the URL catching up with a created chat. Leaving
 * that chat forgets it, so "New chat" starts an empty thread again.
 */
export function onParamChange(s: ChatSession, param: string): ChatSession {
  if (param === s.param) return s;
  if (param === s.created) return { ...s, param };
  return { param, key: param, mount: s.mount + 1, created: null };
}

export const onCreated = (s: ChatSession, id: string): ChatSession => ({ ...s, created: id });
