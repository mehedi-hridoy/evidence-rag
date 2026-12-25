# EvidenceRAG: answers you can check, and a way to tell if a change helped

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

## The approach

**Quoted evidence.** Answers are generated from labelled context blocks, `[c1]` to `[cK]`, in
retrieval order. The model is asked to cite with those labels. A label resolves to a stored chunk,
and a chunk resolves to `(document_id, start_char, end_char)` in the original document. Clicking a
citation opens that exact passage, not a document.

**Sentence-level citations.** The answer text is split into sentences and each `[cN]` marker is
attached to the sentence it follows. The reader sees which claim rests on which passage. When
nothing relevant is retrieved the engine returns a fixed abstention phrase without calling the
model.

**Verification.** After the answer finishes, a small entailment model on the CPU compares each cited
sentence with its passages, in English and Bangla, and marks the ones it could not confirm. It is a
hint, not proof. On a small claim set that was also used to tune it, it flagged 3 of 32 correct English
claims and passed 3 of 32 altered ones. For claims involving Bangla it flagged 4 of 24 and passed 1 of
24. With the local profile's 5-second limit, Bangla answers are often shown unchecked (ADR-0055).

**One engine for chat and evaluation.** `answer_question` is an async generator of typed events
(retrieval prepared, text deltas, answered). Chat streams it; evaluation drains it. Both produce
the same trace, so a chat answer can be opened in the workbench and a bad one promoted into the
golden set.

**Paired statistics.** Two runs are compared on the same questions. For each question we take the
difference in a metric, count wins, losses and ties, compute a 95% percentile bootstrap interval of
the mean difference (10,000 resamples, fixed seed) and run an exact McNemar test on Hit@B. If the
interval includes zero the verdict is "no detectable difference". With 29 and 43 questions that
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

Two corpora, dev split only; the test splits have not been run. The primary metric, Recall at a
2,000-token budget, was fixed before the first run. Differences are candidate minus the vector
baseline, with a 95% paired bootstrap interval.

| Retriever | FastAPI docs (n = 29) | Difference | Wikipedia, English and Bangla (n = 43) | Verdict on Wikipedia |
|---|---|---|---|---|
| Vector (baseline) | 0.983 | | 0.779 | |
| BM25 | 0.897 | -0.086 [-0.207, +0.017] | 0.500 | worse |
| Hybrid (RRF) | 0.966 | -0.017 [-0.103, +0.052] | 0.698 | no detectable difference |
| Vector + English reranker | 0.983 | 0.000 [0.000, 0.000] | 0.465 | worse |
| Vector on structure chunks | 0.966 | -0.017 [-0.103, +0.052] | 0.872 | better, but fragile |

What this says:

- **Nothing beat plain vector search on the FastAPI docs.** The baseline is already near the ceiling,
  so that set has little room to show an improvement.
- **An English-only reranker made the bilingual corpus much worse.** Adding a stage is not free.
- **The one apparent win does not hold up.** Structure chunks rest on 4 questions, and with 48 more
  tokens of budget the difference is no longer detectable. The default stays unchanged.
- No correction was made for running four comparisons per corpus.

Repeated and resumed runs of the FastAPI baseline stored identical traces for all 35 questions.

For chat, a bake-off of local models chose Qwen3.5 4B: 30 of 32 answerable questions graded correct
by reading the answers, and all 8 unanswerable ones refused. The prompt was tuned on these same 40
questions, so the result is optimistic. They use short prepared passages, so this is not a measure of
the whole system.

Answer quality of the local profile, dev split, one run per corpus, graded by a second local model
(Gemma) and **not yet checked by a person**:

| | FastAPI docs | Wikipedia, English and Bangla |
|---|---|---|
| Fully correct, answerable questions | 26 of 29 [0.74, 0.96] | 26 of 43 [0.46, 0.74] |
| Unanswerable questions refused | 6 of 6 | 7 of 7 |
| Answerable questions refused | 2 of 29 | 5 of 43 |

On Wikipedia, 17 answers fell short. In 9 the search had not found the answer; in 7 it had, and the
model or the grading fell short; 1 was mixed. Two of the 17 said in their own words that the documents
do not mention it, and are not counted as refusals.

Reports with setup, commands and limits: [docs/experiments](../experiments/README.md).

## Limitations

- **Both golden sets were written and curated by AI agents, and no human has reviewed them**
  (ADR-0043).
- The sets are small, so intervals are wide. Many "no detectable difference" verdicts are expected,
  and they do not show that two retrievers are equal.
- Answer grades come from an AI judge that has not been compared with human labels, so they are
  provisional. Follow-up questions are not measured.
- The sentence check misses some wrong claims and flags some correct ones. On the FastAPI run it
  accepted 21 of 35 cited claims while the judge called every answer faithful; at least one is off.
- The local chat profile uses a 1,000-token budget to keep a laptop CPU usable, which lowers recall to
  0.879 (FastAPI) and 0.616 (Wikipedia). In three test questions, one run each, the first word took
  14 to 19 seconds (ADR-0053).
- Single user, one API worker, in-memory event log. Optional shared access keys, no accounts.
- Evaluation runs start from the command line; the workbench reads and compares them.
- There is no public deployment.

## What's next

Human review of the golden sets, human labels to check the answer judge, hand-labelled claims
for the sentence check (#145), and a public deployment.

## Try it

The [README quick start](../../README.md#quick-start) runs it locally with a real embedder and a local
model, and no paid service.
