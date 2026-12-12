/** Thin typed client for the FastAPI backend (ADR-017: the browser calls it directly). */
import { getAccessKey, notifyUnauthorized, withAuth } from "./access-key";
import { SseHttpError, streamSse, type SseEvent } from "./sse";

export const API_BASE = (process.env.NEXT_PUBLIC_API_BASE ?? "http://127.0.0.1:8000").replace(
  /\/$/,
  "",
);
const V1 = `${API_BASE}/api/v1`;

export class ApiError extends Error {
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
    throw new ApiError(0, "network_error", "Cannot reach the API server", true);
  }
  if (res.status === 401) notifyUnauthorized();
  if (!res.ok) throw await toError(res);
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

// ---- collections and documents (implemented in the backend) ----

export interface Collection {
  id: string;
  name: string;
  created_at: string;
  document_count: number;
  active_build_id: string | null;
}
export interface DocumentSummary {
  id: string;
  filename: string;
  content_hash: string;
  created_at: string;
  char_count: number;
}
export interface CollectionList {
  items: Collection[];
  next_cursor: string | null;
}
export interface UploadedDocument {
  id: string;
  filename: string;
  content_hash: string;
  parser_version: string;
  status: "created" | "duplicate";
}

// Capped at 100 collections: no pagination UI yet.
export const listCollections = () => request<CollectionList>("/collections?limit=100");
export const listDocuments = (collectionId: string) =>
  request<{ items: DocumentSummary[] }>(`/collections/${collectionId}/documents`);
export const createCollection = (name: string) =>
  request<Omit<Collection, "document_count" | "active_build_id">>(
    "/collections",
    json("POST", { name }),
  );
export const renameCollection = (id: string, name: string) =>
  request<Omit<Collection, "document_count" | "active_build_id">>(
    `/collections/${id}`,
    json("PATCH", { name }),
  );
export const deleteCollection = (id: string) =>
  request<void>(`/collections/${id}`, { method: "DELETE" });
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

// ---- index builds (POST -> 202, GET -> {items} newest first) ----

export type IndexBuildStatus = "building" | "ready" | "failed";
export interface IndexBuild {
  id: string;
  status: IndexBuildStatus;
  active: boolean;
  created_at: string;
  finished_at: string | null;
}

export const startIndexBuild = (collectionId: string) =>
  request<IndexBuild>(`/collections/${collectionId}/index-builds`, { method: "POST" });
export const listIndexBuilds = async (collectionId: string): Promise<IndexBuild[]> =>
  (await request<{ items: IndexBuild[] }>(`/collections/${collectionId}/index-builds`)).items;

// ---- chat (contract: PR #79 "API (/api/v1)") ----

export type GenerationStatus = "streaming" | "completed" | "cancelled" | "failed";

export interface Conversation {
  id: string;
  collection_id: string;
  pipeline_config_id: string | null;
  title: string | null;
  created_at: string;
  last_activity_at: string;
}
export interface ConversationPage {
  items: Conversation[];
  next_cursor: string | null;
}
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
}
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
}
export interface ApiMessage {
  id: string;
  seq: number;
  role: "user" | "assistant";
  content: string | null;
  created_at: string;
  generation: ApiGeneration | null;
  generation_count?: number;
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
export interface Passage {
  document_id: string;
  filename: string;
  start: number;
  end: number;
  text: string;
  before: string;
  after: string;
}

export const createConversation = (collectionId: string) =>
  request<Conversation>("/conversations", json("POST", { collection_id: collectionId }));
export const getConversation = (id: string) => request<Conversation>(`/conversations/${id}`);
export const listConversations = (cursor?: string | null, limit = 30) => {
  const q = new URLSearchParams({ limit: String(limit) });
  if (cursor) q.set("cursor", cursor);
  return request<ConversationPage>(`/conversations?${q}`);
};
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
    const key = getAccessKey();
    await streamSse(`${V1}/generations/${generationId}/events`, {
      headers: key ? { Authorization: `Bearer ${key}` } : undefined,
      onEvent,
      signal,
      lastEventId,
      fetchImpl,
    });
  } catch (err) {
    if (err instanceof SseHttpError) {
      if (err.status === 401) notifyUnauthorized();
      throw envelopeError(err.status, err.body);
    }
    throw new ApiError(0, "network_error", "Lost connection to the API server", true);
  }
}
