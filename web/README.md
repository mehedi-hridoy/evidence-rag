# EvidenceRAG web

Next.js (App Router) + TypeScript strict + Tailwind. Talks directly to the FastAPI backend
(ADR-017); SSE is a hand-written client over `fetch` + `ReadableStream` (`lib/sse.ts`).

## Run

```bash
docker compose up -d db                      # repo root
cd backend && uv run uvicorn evidencerag.interfaces.api.app:create_app --factory --reload   # :8000
cd web && npm ci && npm run dev              # http://localhost:3000
```

`NEXT_PUBLIC_API_BASE` (default `http://127.0.0.1:8000`) points at the API; the backend allows
the dev origins via `EVIDENCERAG_CORS_ORIGINS` (JSON list).

## Checks

```bash
npm run lint && npx tsc --noEmit && npm test && npm run build
```

## Layout

- `lib/sse.ts` - SSE parser and `streamSse` (Last-Event-ID resume, replay de-duplication).
- `lib/api.ts` - typed REST client (collections, index builds, conversations, messages, passages).
- `lib/chat-model.ts` - pure event reducer, REST-to-view mapping, citation text splitting.
- `lib/use-chat.ts` - conversation hook: send, stream, stop, history reload, live-generation resume.
- `lib/attach-flow.ts`, `lib/use-attachments.ts` - attaching files in the composer: create, upload,
  index, ask, resumable on retry. `lib/files.ts` - upload rules shared with the Documents page.
- `components/` - app shell (chat-history sidebar), chat panel and composer with citation chips and
  source pane, documents manager (upload, rename, delete, index build).
