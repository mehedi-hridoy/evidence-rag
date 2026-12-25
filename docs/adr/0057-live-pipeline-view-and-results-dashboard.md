# ADR-0057: A Live Pipeline View and One Results Dashboard Replace the Workbench Tabs

- **Status:** Accepted (2026-12-25, under the user's standing delegation)
- **Date:** 2026-12-25
- **Relates to:** ADR-0031 (event protocol, extended), ADR-0035, ADR-0036 (the browser computes nothing), ADR-0040

## Context

The workbench had three tabs: Runs, Compare and Configs. They listed every repeat of every run and needed knowledge of run ids, budgets and theta to say anything. The user asked for a dashboard that is readable at a glance, and for a view that shows what the system does inside while it answers. Nothing in it may be decoration: every mark has to be real data.

The event stream carries only the passages that were given to the model. The candidates that lost, the rewritten question and the scores of the rest of the collection are not sent.

## Options considered

- **Animate from the stored trace after the answer:** no API change, but it is a replay and not live, and the trace has only the top hits.
- **New event types per stage:** clear, but search takes about 30 ms, so separate events add protocol without a visible difference.
- **More fields on `retrieval.completed`, plus an endpoint for the scores:** additive; old clients ignore the fields.
- **A 2-D projection of the embeddings (PCA, UMAP) for the map:** familiar, but closeness on the screen is then only loosely related to the score that search uses.

## Decision

1. `retrieval.completed` gains `build_id`, `query` (the text searched with), `rewrite` (or null) and `candidates` (every ranked passage: rank, score, title, 160-character preview, token count, and its `marker` if it was given to the model). Existing fields do not change.
2. `POST /index-builds/{id}/similarities` with `{"query"}` returns the cosine similarity of every passage in the build to that text. It is read only. A build made with another embedder is refused (409), because its scores would mean nothing. It is a POST so that questions do not end up in URLs and access logs. Above 5,000 passages it returns the nearest 1,000 and an even sample of the rest, with the true total.
3. The live view draws each passage at a distance from the question set by that score. The angle only groups passages by document and the page says so. The same view replays any stored trace; a replay is labelled as one and shows the recorded times.
4. `GET /evaluation/summary?budget=` returns the dashboard: per test set, the newest completed run of each kind of setup, its comparison with plain vector search (ADR-0036 statistics), the graded answers, and the median time per step. Setups are grouped by retriever, reranking and chunker. Repeat runs of variance mode are left out (they cover a sample of the questions), and a run without metrics does not hide an older one that has them.
5. Answers graded by a model are labelled as such until human labels exist (EVAL-8).
6. `/workbench` is the live view and `/workbench/results` the dashboard. The Runs, Compare and Configs tabs are removed. Run detail, comparison detail and trace pages stay and are reached from the dashboard. Configs are still created through the API and the CLI.

## Consequences (trade-offs accepted)

- A question asked in the live view is a normal chat and appears in the chat list.
- The query is embedded twice, once for search and once for the map (about 25 ms on a CPU). The answer never waits for the map.
- With BM25 or hybrid retrieval the chosen passages are not always the nearest dots. That is correct and worth seeing.
- Two different configs of the same kind (for example two values of `k`) share one bar; the newest run wins. The run list below the charts still shows both.

## Revisit if

- Collections grow far beyond 5,000 passages, or two configs of one kind need to be shown side by side.
