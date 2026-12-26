# Architecture

How EvidenceRAG is built, step by step, with links to the code and to the decision behind each part. The
[README](../README.md) has the short version.

## Parts and layers

```mermaid
flowchart BT
  domain["domain: frozen data types"]
  core["core: chunking, BM25, RRF, prompts, metrics, statistics"]
  adapters["adapters: PostgreSQL, models, file readers"]
  services["services: chat, ingest, index builds, test runs"]
  interfaces["interfaces: HTTP API and command line"]
  core --> domain
  adapters --> core
  services --> adapters
  interfaces --> services
```

An arrow means "may import". A layer may also use those further in, never those further out; import-linter checks it in
CI. `core` does no input or output, so the logic that decides quality is tested without a database or a model.

| Layer | Look here first |
|---|---|
| [domain](../backend/src/evidencerag/domain) | `chunk.py`, `trace.py`, `pipeline.py` |
| [core](../backend/src/evidencerag/core) | `chunking/fixed.py`, `lexical/bm25.py`, `retrieval/rrf.py`, `evaluation/stats.py`, `claims.py` |
| [adapters](../backend/src/evidencerag/adapters) | `storage/vector_search.py`, `llm/openai_compat.py`, `parsers/pdf.py` |
| [services](../backend/src/evidencerag/services) | `engine.py`, `conversations.py`, `index_build.py`, `runs.py`, `compare.py` |
| [interfaces](../backend/src/evidencerag/interfaces) | `api/app.py`, `api/routers/`, `cli.py` |

The pages in [web](../web) only talk to the API. Their types come from its OpenAPI description, and the stream reader is
[lib/sse.ts](../web/lib/sse.ts).

## Adding a document

1. **Read.** `.md`, `.txt` and `.pdf`. PDFs and large text files are read in a worker process with limits on time, memory,
   pages and characters ([ADR-0051](adr/0051-parse-worker-and-upload-limits.md)). PDFs are read with PDFium
   ([ADR-0071](adr/0071-pdfium-for-pdf-text.md)), pages with Bangla text with Poppler ([ADR-0054](adr/0054-poppler-for-bangla-pdfs.md)). Scanned PDFs, and Bangla in old non-Unicode fonts, are refused
   with a reason.
2. **Store.** The text is kept with its headings. The same content twice in one collection is one document
   ([ADR-0025](adr/0025-duplicate-uploads-are-idempotent.md)).
3. **Cut.** 256 tokens per passage, 32 of them shared with the next, counted with the embedding model's own tokenizer. A
   passage is stored as positions in the document, not as a copy.
4. **Embed.** Vectors are stored by the hash of the text, so the same text is not embedded again.
5. **Publish.** All passages are written in one transaction, which also makes the build ready. A build is identified by its
   documents, chunker and embedding model, and never changes ([ADR-0027](adr/0027-index-build-identity.md)). A test result
   can therefore be repeated later on the same passages.

## Answering a question

`answer_question` in [engine.py](../backend/src/evidencerag/services/engine.py) yields events. It never writes to the
database; the caller does.

```mermaid
sequenceDiagram
  participant P as Page
  participant A as API
  participant D as PostgreSQL
  participant M as Language model
  participant V as Checking model
  P->>A: POST /conversations/{id}/messages
  A->>D: store question and empty answer
  A-->>P: 202 with generation id
  P->>A: GET /generations/{id}/events
  A->>D: find the closest passages
  A-->>P: retrieval.completed
  A->>M: passages and question
  M-->>A: words
  A-->>P: message.delta, many times
  A-->>P: message.completed
  A->>V: each sentence and its passage
  A->>D: store answer, citations and trace
  A-->>P: verification.completed
```

1. **Greetings** and questions about using the app get a fixed reply; no model runs
   ([ADR-0050](adr/0050-fixed-replies-to-small-talk.md)).
2. **"Summarise this"** skips the search. Passages are taken evenly across the document or chapter
   ([ADR-0060](adr/0060-overviews-read-across-a-document.md), [ADR-0061](adr/0061-chapters-and-book-overviews.md)).
3. **Rewrite.** A follow-up such as "how long is it?" becomes a question that stands alone.
4. **Search.** pgvector compares the question with every passage and returns the 20 closest. With `retriever: hybrid`, BM25
   makes a second list and Reciprocal Rank Fusion joins them ([ADR-0035](adr/0035-hybrid-retrieval-config-and-trace-stages.md)).
5. **Is it about the files?** If the best match is weak, the model is asked. A general answer is marked, has no sources and is
   not checked ([ADR-0065](adr/0065-general-answers.md)). It needs `EVIDENCERAG_GENERAL_BELOW`; the local profile sets it.
6. **Choose passages.** A topic can be one word or a whole chapter. Room goes to the closest passage, passages that hold a
   rare word of the question, the section the question is about, then the rest by meaning, with short gaps filled in
   ([ADR-0070](adr/0070-read-as-much-as-the-topic-needs.md)). The limit is 2,000 tokens by default, 1,000 in the local
   profile, because a CPU reads slowly ([ADR-0053](adr/0053-chat-context-budget-is-a-deployment-setting.md)).
7. **Write.** Passages are labelled `[c1]`, `[c2]` and so on. The model must use only them, cite them, answer in the language of
   the question, and use one exact phrase when the answer is not there
   ([ADR-0032](adr/0032-answer-question-contract-and-citations.md)).
8. **Look again before refusing.** On that phrase, the next unseen passages are read once, found by meaning and keywords
   together, and if needed with the question translated into the language of the documents
   ([ADR-0062](adr/0062-a-second-look-before-refusing.md), [ADR-0063](adr/0063-search-again-in-the-language-of-the-documents.md)).
9. **Cite.** The answer is split into sentences, and each `[cN]` is tied to its sentence and passage. If the model forgot
   the last one, the passage that holds every word of the sentence is cited
   ([ADR-0073](adr/0073-a-citation-the-model-forgot.md)).
10. **Check.** An entailment model compares each sentence with its passage: supported, supported by another passage, not
    supported, or no citation ([ADR-0052](adr/0052-claim-check-scores-passage-windows.md),
    [ADR-0055](adr/0055-claim-windows-skip-headings.md)). If time runs out, the answer is shown unchecked.
11. **Keep the trace.** Every stage is stored: hits, scores, chosen passages, times, model and seed. It can be opened from the
    chat.

Steps 1, 2, 5 and 8, and the choice in step 6, are for chat only: a test run keeps the best passages in order. Test runs leave them out, so the published results describe the plain pipeline.

## Streaming, stopping and losing the connection

An answer is a task on the server. The page only watches it ([ADR-0031](adr/0031-generation-task-lifecycle-and-sse-replay.md)).

- Events are numbered. After a lost connection the page sends the last number it saw and gets the rest.
- Closing the page does not stop the answer. **Stop** does, and keeps the partial text and its trace.
- The result is committed before the last event is sent, so a late reader finds it in the database.
- After a restart, answers that were running are marked as interrupted.
- The price: live events are in memory, so the API must run as one process.

If the first model is rate-limited or down before it has sent a word, a second one can answer
([ADR-0066](adr/0066-a-backup-model-for-chat.md)).

## Data

```mermaid
erDiagram
  collections ||--o{ documents : holds
  collections ||--o{ index_builds : has
  index_builds ||--o{ chunks : contains
  documents ||--o{ chunks : "is cut into"
  embeddings ||--o{ chunks : "vector by text hash"
  collections ||--o{ conversations : "is asked in"
  conversations ||--o{ messages : has
  messages ||--o{ generations : "answered by"
  generations ||--o{ citations : cites
  chunks |o--o{ citations : "is the source of"
  generations |o--o| traces : records
  runs ||--o{ run_items : tests
  run_items |o--o| traces : records
  traces ||--o{ metric_values : "is scored by"
```

The schema is a list of numbered SQL files in
[migrations](../backend/src/evidencerag/adapters/storage/migrations). The database enforces important rules itself:
finished builds and traces cannot be changed, and a passage must belong to a document of its build. A regenerated answer is a new
generation of the same message, so the old one stays.

## Testing a pipeline

- **Test questions** are in [golden](../golden) with the quoted evidence that answers them: 60 about the FastAPI docs, 83 about
  English and Bangla Wikipedia. They are split into dev and test; the test part is kept for milestones
  ([ADR-0024](adr/0024-stratified-dev-test-split.md)).
- **A pipeline** is a YAML file in [configs](../configs) with a stable hash ([ADR-0033](adr/0033-pipeline-config-identity.md)).
- **A run** goes through the questions, stores a trace for each and can be resumed.
- **Metrics** are computed from traces afterwards, so a new metric does not need a new run.
- **Comparison** uses the same questions for both: wins and losses, a 95% bootstrap interval, and an exact McNemar test
  ([ADR-0036](adr/0036-run-comparison-statistics.md)). If the interval includes zero, the verdict is "no detectable
  difference".
- **In CI**, search on a small fixed set must give exactly the stored numbers. A better number also fails, so that it is accepted
  on purpose.

Reports: [experiments](experiments/README.md).

## Safety

- Optional access keys, rate limits and a TLS proxy ([ADR-0037](adr/0037-launch-hardening-access-key-rate-limits-tls-proxy.md)).
- Limits on file size, pages, reading time and memory.
- Errors have one shape. Logs are JSON with a request ID.
- Findings and fixes of the security review: [security-audit.md](launch/security-audit.md).

## The public demo

With `EVIDENCERAG_DEMO=true` strangers can share one instance ([ADR-0069](adr/0069-private-spaces-limits-and-login-for-the-public-demo.md)).
It is online at [evidencerag.vercel.app](https://evidencerag.vercel.app).

| Part | State |
|---|---|
| Private space for each visitor without sign-up; shared read-only samples; every route closed unless listed | done |
| Daily limits, small uploads, deletion after about a week | done, [#257](https://github.com/mehedi-hridoy/evidence-rag/pull/257) |
| Optional Google login to keep a space longer | done, [#259](https://github.com/mehedi-hridoy/evidence-rag/pull/259) |
| Free hosting: Vercel, Render, Neon and Google's Gemini | done, [deploy.md](deploy.md) |

The demo sends questions and documents to Google. With the local model, they stay on your computer.
