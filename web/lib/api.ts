/** Thin typed client for the FastAPI backend (ADR-017: the browser calls it directly). */
import { authHeaders, notifyUnauthorized, withAuth } from "./access-key";
import type { components } from "./api-schema";
import { SseHttpError, streamSse, type SseEvent } from "./sse";

export const API_BASE = (process.env.NEXT_PUBLIC_API_BASE ?? "http://127.0.0.1:8000").replace(
  /\/$/,
  "",
);
type Schema = components["schemas"];
const V1 = `${API_BASE}/api/v1`;

export class ApiError extends Error {
  /** Seconds the server asked us to wait (`Retry-After` on a 429 or a 503). */
  retryAfter?: number;
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly retryable: boolean,
  ) {
    super(message);
  }
  get notFound(): boolean {
    return this.status === 404;
  }
}

/** A limit of the public demo: the server's message is final and asking again does not help. */
export const isFinal = (err: unknown): boolean =>
  err instanceof ApiError && (err.code === "daily_limit" || err.code === "too_long_for_demo");

export function envelopeError(status: number, body: unknown): ApiError {
  const e = (body as { error?: { code?: unknown; message?: unknown; retryable?: unknown } } | null)
    ?.error;
  if (e && typeof e.code === "string") {
    return new ApiError(status, e.code, String(e.message ?? ""), Boolean(e.retryable));
  }
  return new ApiError(status, "http_error", `Request failed (${status})`, false);
}

async function toError(res: Response): Promise<ApiError> {
  try {
    return envelopeError(res.status, await res.json());
  } catch {
    return envelopeError(res.status, null);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${V1}${path}`, withAuth(init));
  } catch {
    throw new ApiError(0, "network_error", "Cannot reach the server. If this keeps happening, something in your text or file may be blocked on the way.", true);
  }
  if (!res.ok) {
    const error = await toError(res);
    if (res.status === 401) notifyUnauthorized(error.code, error.message);
    error.retryAfter = Number(res.headers.get("Retry-After")) || undefined;
    throw error;
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

// ---- collections and documents (implemented in the backend) ----

/** `sample`: shared by all visitors of the public demo and read only. */
export type Collection = Omit<Schema["CollectionSummaryOut"], "sample"> & { sample?: boolean };
export type DocumentSummary = Schema["DocumentOut"];
export type CollectionList = Omit<Schema["CollectionListOut"], "items"> & { items: Collection[] };
export interface UploadedDocument {
  id: string;
  filename: string;
  content_hash: string;
  parser_version: string;
  status: "created" | "duplicate";
}

// Capped at 100 collections: no pagination UI yet.
export const listCollections = () => request<CollectionList>("/collections?limit=100");
/** Every collection, newest first. For callers that must not miss one. */
export async function listAllCollections(): Promise<Collection[]> {
  const items: Collection[] = [];
  let cursor: string | null = null;
  do {
    const after: string = cursor ? `&cursor=${encodeURIComponent(cursor)}` : "";
    const page: CollectionList = await request<CollectionList>(`/collections?limit=100${after}`);
    items.push(...page.items);
    cursor = page.next_cursor;
  } while (cursor);
  return items;
}
export const listDocuments = (collectionId: string) =>
  request<{ items: DocumentSummary[] }>(`/collections/${collectionId}/documents`);
export const createCollection = (name: string) =>
  request<Omit<Collection, "document_count" | "active_build_id" | "test_data">>(
    "/collections",
    json("POST", { name }),
  );
export const renameCollection = (id: string, name: string) =>
  request<Omit<Collection, "document_count" | "active_build_id" | "test_data">>(
    `/collections/${id}`,
    json("PATCH", { name }),
  );
/** Deletes only an empty collection (409 otherwise). */
export const deleteCollection = (id: string) =>
  request<void>(`/collections/${id}`, { method: "DELETE" });
/** Removes a collection with its documents and chats from the app. */
export const removeCollection = (id: string) =>
  request<void>(`/collections/${id}?with_contents=true`, { method: "DELETE" });
export const deleteDocument = (collectionId: string, documentId: string) =>
  request<void>(`/collections/${collectionId}/documents/${documentId}`, { method: "DELETE" });
export function uploadDocuments(collectionId: string, files: File[]) {
  const form = new FormData();
  for (const f of files) form.append("files", f);
  return request<{ documents: UploadedDocument[] }>(`/collections/${collectionId}/documents`, {
    method: "POST",
    body: form,
  });
}

/** Public demo: everything of this visitor is gone at once. */
export const deleteMyData = () => request<void>("/my-data", { method: "DELETE" });

/** Public demo: optional sign-in with Google. */
export const getLogin = () => request<{ account: boolean }>("/login");
export const loginWithGoogle = (credential: string, secret: string) =>
  request<{ account: boolean }>("/login", {
    method: "POST",
    // Named here: on the welcome page the secret is not stored yet.
    headers: { "Content-Type": "application/json", "X-Visitor": secret },
    body: JSON.stringify({ credential }),
  });
export const logout = () => request<void>("/login", { method: "DELETE" });

// ---- index builds (POST -> 202, GET -> {items} newest first) ----

export type IndexBuildStatus = Schema["IndexBuildOut"]["status"];
export type IndexBuild = Schema["IndexBuildOut"];

export const startIndexBuild = (collectionId: string) =>
  request<IndexBuild>(`/collections/${collectionId}/index-builds`, { method: "POST" });
export const getIndexBuild = (id: string) => request<IndexBuild>(`/index-builds/${id}`);
export const listIndexBuilds = async (collectionId: string): Promise<IndexBuild[]> =>
  (await request<{ items: IndexBuild[] }>(`/collections/${collectionId}/index-builds`)).items;

// ---- chat (contract: PR #79 "API (/api/v1)") ----

export type GenerationStatus = "streaming" | "completed" | "cancelled" | "failed";

export type Conversation = Schema["ConversationOut"];
export type ConversationPage = Schema["ConversationListOut"];
export interface ApiCitation {
  sentence_idx: number;
  sentence_start: number;
  sentence_end: number;
  marker: string;
  chunk_id: string | null;
  document_id: string | null;
  filename: string | null;
  start_char: number | null;
  end_char: number | null;
  verdict: string | null;
  /** "Viruses, page 5"; null for a text without pages or headings. */
  location?: string | null;
}
export type ApiLanguage = "en" | "bn" | "other";
export interface ApiGeneration {
  id: string;
  status: GenerationStatus;
  text: string | null;
  finish_reason: string | null;
  error: unknown;
  trace_id: string | null;
  started_at: string;
  finished_at: string | null;
  citations: ApiCitation[];
  /** Script-based language of `text`, computed by the server. Absent on older servers. */
  language?: ApiLanguage;
}
export interface ApiMessage {
  id: string;
  seq: number;
  role: "user" | "assistant";
  content: string | null;
  created_at: string;
  generation: ApiGeneration | null;
  generation_count?: number;
  /** Script-based language of the shown text, computed by the server (not stored). */
  language?: ApiLanguage;
}
export interface MessagePage {
  items: ApiMessage[];
  next_before_seq: number | null;
}
export interface SentMessage {
  user_message: ApiMessage;
  assistant_message_id: string;
  generation_id: string;
  events_url: string;
}
export type Passage = Schema["PassageOut"];

export const createConversation = (collectionId: string) =>
  request<Conversation>("/conversations", json("POST", { collection_id: collectionId }));
export const getConversation = (id: string) => request<Conversation>(`/conversations/${id}`);
export const listConversations = (cursor?: string | null, limit = 30) => {
  const q = new URLSearchParams({ limit: String(limit) });
  if (cursor) q.set("cursor", cursor);
  return request<ConversationPage>(`/conversations?${q}`);
};
export const searchConversations = (q: string, cursor?: string | null, limit = 30) => {
  const p = new URLSearchParams({ q, limit: String(limit) });
  if (cursor) p.set("cursor", cursor);
  return request<ConversationPage>(`/conversations?${p}`);
};
export const renameConversation = (id: string, title: string) =>
  request<Conversation>(`/conversations/${id}`, json("PATCH", { title }));
export const deleteConversation = (id: string) =>
  request<void>(`/conversations/${id}`, { method: "DELETE" });
export const listMessages = (conversationId: string, beforeSeq?: number | null, limit = 50) => {
  const q = new URLSearchParams({ limit: String(limit) });
  if (beforeSeq != null) q.set("before_seq", String(beforeSeq));
  return request<MessagePage>(`/conversations/${conversationId}/messages?${q}`);
};
export const sendMessage = (conversationId: string, content: string, idempotencyKey: string) =>
  request<SentMessage>(`/conversations/${conversationId}/messages`, {
    ...json("POST", { content }),
    headers: {
      "Content-Type": "application/json",
      "Idempotency-Key": idempotencyKey,
    },
  });
export const regenerateMessage = (assistantMessageId: string, idempotencyKey: string) =>
  request<SentMessage>(`/messages/${assistantMessageId}/regenerate`, {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
  });
/** Every generation of an assistant message, newest first. */
export const listGenerations = async (messageId: string): Promise<ApiGeneration[]> =>
  (await request<{ items: ApiGeneration[] }>(`/messages/${messageId}/generations`)).items;
export const cancelGeneration = (generationId: string) =>
  request<{ generation_id: string; status: string }>(`/generations/${generationId}/cancel`, {
    method: "POST",
  });
export const getPassage = (documentId: string, start: number, end: number, context = 200) =>
  request<Passage>(`/documents/${documentId}/passages?start=${start}&end=${end}&context=${context}`);

/**
 * Stream a generation's events (named SSE events carrying JSON). Resumes with Last-Event-ID on
 * drops. Pass `lastEventId` to continue from a known seq; omit it to replay from the start.
 */
export async function streamGeneration(
  generationId: string,
  onEvent: (e: SseEvent) => boolean | void,
  signal: AbortSignal,
  lastEventId?: string | null,
  fetchImpl?: typeof fetch,
): Promise<void> {
  try {
    await streamSse(`${V1}/generations/${generationId}/events`, {
      headers: authHeaders(),
      onEvent,
      signal,
      lastEventId,
      fetchImpl,
    });
  } catch (err) {
    if (err instanceof SseHttpError) {
      const error = envelopeError(err.status, err.body);
      if (err.status === 401) notifyUnauthorized(error.code, error.message);
      throw error;
    }
    throw new ApiError(0, "network_error", "Lost connection to the API server", true);
  }
}
