/** Pure routing helpers for the chat and collections pages. */

export const NEW_CHAT = "new";

export const chatHref = (conversationId: string) => `/chat/${encodeURIComponent(conversationId)}`;
export const newChatHref = (collectionId: string) =>
  `/chat/${NEW_CHAT}?collection=${encodeURIComponent(collectionId)}`;
export const traceHref = (traceId: string) => `/workbench/traces/${encodeURIComponent(traceId)}`;

/** Where "/" should go: the latest conversation, else the collections page. */
export function landingPath(latest: { id: string } | undefined): string {
  return latest ? chatHref(latest.id) : "/collections";
}

export interface ChatSession {
  /** Last route param seen. */
  param: string;
  /** Key of the mounted conversation; changing it remounts the thread. */
  key: string;
  /** Conversation id created in this session (URL changes to it without a remount). */
  created: string | null;
}

export const initialSession = (param: string): ChatSession => ({ param, key: param, created: null });

/** Route param changed: remount unless it is just the URL catching up with a created chat. */
export function onParamChange(s: ChatSession, param: string): ChatSession {
  if (param === s.param) return s;
  return { ...s, param, key: param === s.created ? s.key : param };
}

export const onCreated = (s: ChatSession, id: string): ChatSession => ({ ...s, created: id });
