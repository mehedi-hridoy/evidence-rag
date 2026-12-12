# EvidenceRAG: answers you can check, and a way to tell if a change helped

*Draft. Sections marked TODO need the author's input or real numbers.*

## The problem

A RAG system gives you fluent answers. What it does not give you is a reason to trust them. A
citation at the bottom of a paragraph tells you which documents were retrieved, not which sentence
rests on which passage, and not whether the passage says what the answer claims. When the answer
is wrong, you cannot tell whether retrieval missed the evidence, the model ignored it, or the
citation was decorative.

The second problem is on the builder's side. Changing a chunk size, swapping an embedder or adding
BM25 to the mix feels like progress, and with a few dozen test questions the numbers are noisy.
"Recall went from 0.61 to 0.64" is not a finding until you know how much of that is chance.

EvidenceRAG is a single-user, self-hostable project that tries to address both: a chat app whose
answers carry citations you can open, and a workbench that measures retrieval honestly.

TODO (author): one or two sentences on why you built it. Leave out if you prefer.

## The approach

**Quoted evidence.** Answers are generated from labelled context blocks, `[c1]` to `[cK]`, in
retrieval order. The model is asked to cite with those labels. A label resolves to a stored chunk,
and a chunk resolves to `(document_id, start_char, end_char)` in the original document. Clicking a
citation opens that exact passage, not a document.

**Sentence-level citations.** The answer text is split into sentences and each `[cN]` marker is
attached to the sentence it follows. The reader sees which claim rests on which passage. When
nothing relevant is retrieved the engine returns a fixed abstention phrase without calling the
model.

**Verification.** The plan is for a verifier to check that cited passages support the sentences
that cite them. This is in progress and not part of what is on `dev` today, so this write-up makes
no claim about it.

**One engine for chat and evaluation.** `answer_question` is an async generator of typed events
(retrieval prepared, text deltas, answered). Chat streams it; evaluation drains it. Both produce
the same trace, so a chat answer can be opened in the workbench and a bad one promoted into the
golden set.

**Paired statistics.** Two runs are compared on the same questions. For each question we take the
difference in a metric, count wins, losses and ties, compute a 95% percentile bootstrap interval of
the mean difference (10,000 resamples, fixed seed) and run an exact McNemar test on Hit@B. If the
interval includes zero the verdict is "no detectable difference". With 30 to 60 questions that
honesty matters more than a bigger number.

## Architecture decisions worth reading

The project keeps its decisions in `docs/adr`. A few that shaped the system:

- **Plain SQL, no ORM, no RAG framework** (PRD §3). The retrieval and evaluation logic is the
  point of the project, so chunking, BM25, RRF, metrics and statistics are written from scratch
  in plain Python and NumPy, readable end to end. Much of it was written with AI coding agents
  under review, and the maintainer must be able to explain each module (PRD §3 rule 7).
- **Immutable, idempotent index builds** (ADR-0027). A run points at a build, so a result can be
  reproduced later against the same chunks and embeddings. Embedding model and revision are
  pinned (ADR-0026).
- **BM25 in memory per build** (ADR-0034). Builds are immutable, so a lazily built index cached by
  build and tokenizer options is never stale. Tokenizing, scoring and tie-breaking are specified
  so results are deterministic. Postgres full-text search was rejected because it is not BM25.
- **Hybrid retrieval with RRF** (ADR-0035), with the stages recorded in the trace.
- **Generation lifecycle and SSE replay** (ADR-0031). A generation is a task with an event log, so
  a reconnecting client replays it and stop produces a partial but valid trace. The event log is
  in memory, so the API runs one worker; this is a stated constraint, not an accident.
- **Context selection matches the metric** (ADR-0032). Chat takes the longest rank-order prefix of
  chunks within the token budget, the same rule used to measure Hit@B, so evaluation measures what
  chat actually sees.
- **From-scratch comparison statistics with NumPy's legacy RandomState** (ADR-0036), so the same
  inputs give the same numbers on any machine and NumPy version.
- **Layered code with an enforced boundary** (`domain <- core <- adapters <- services <-
  interfaces`, checked by import-linter in CI): `core` does no I/O.

## Results

TODO. The golden set is not frozen (issue #18), so there are no numbers yet. Do not fill this in
from drafts or dev runs.

Planned structure once the set is frozen:

- Corpus A (FastAPI documentation): dataset version, split sizes (n per split). TODO
- Retrieval at equal budgets, vector vs BM25 vs hybrid: Recall@B, Hit@B, MRR@10, with paired
  intervals and McNemar p-values. TODO
- Determinism baseline: repeated run gives identical numbers (issue #51). TODO
- Chat gate (issue #77). TODO
- Answer-level results (correctness, faithfulness, citation support, abstention). TODO, depends
  on the verifier and judge being built.

## Limitations

- No results yet; the evaluation design is in place but the golden set is not frozen.
- Questions in the golden set are agent-drafted and then curated by a human (ADR-0023). That is a
  bias to be aware of, and the write-up should say how many were edited or rejected. TODO
- Only Markdown parsing is on `dev`. TXT and PDF parsers are in progress.
- Single user, single API worker, in-memory event log. No accounts.
- Run creation is CLI-only; the workbench UI reads and compares runs.
- The default stack uses a fake LLM and fake embedder so it works without keys. Real answers need
  an OpenAI-compatible endpoint; real embeddings need the e5 image build.
- Small golden sets give wide intervals. Expect many "no detectable difference" verdicts, which
  is the intended behaviour.

## What's next

In progress at the time of writing: TXT and PDF parsers, a reranker, regenerate, query rewrite,
the verifier, access keys and a TLS proxy. After those: the frozen golden set, the first published
comparisons, and a public deployment with a shared access key. Corpus B (text PDFs such as
university handbooks) is the generalization test; Bangla support is out of scope for v1.

## Try it

```bash
docker compose -p evidence-rag --profile app up -d --build
```

Open http://localhost:3000. See the README for configuring a real LLM.
