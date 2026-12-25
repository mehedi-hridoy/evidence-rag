# Architecture Decision Records

ADR-001 to ADR-018 are recorded in PRD section 12.
From ADR-019 onward, each decision gets its own file here: NNNN-short-title.md.
Accepted ADRs are never edited; a changed decision gets a new ADR that supersedes the old one.

## Index

- [ADR-0019: Project License and PDF Processing Library](0019-license-and-pdf-library.md)
- [ADR-0020: Database IDs, Timestamps, and Duplicate Detection](0020-ids-timestamps-and-duplicates.md)
- [ADR-0021: Work Tracking with GitHub Issues and Projects](0021-work-tracking-with-github-issues.md)
- [ADR-0022: Branching and Promotion with dev, qa and main](0022-branching-and-promotion.md)
- [ADR-0023: Agent-Drafted, User-Curated Golden Questions](0023-golden-set-drafting.md) (superseded in part by ADR-0043)
- [ADR-0024: Stratified Dev/Test Split by Hash Rank on Question ID](0024-stratified-dev-test-split.md)
- [ADR-0025: Duplicate Uploads Are Idempotent; Request Validation Returns 422](0025-duplicate-uploads-are-idempotent.md)
- [ADR-0026: Pinned Embedding Model, Chunk Tokenizer and CPU Determinism](0026-embedding-model-pin.md)
- [ADR-0027: Index-Build Identity, Immutability and the Active Build](0027-index-build-identity.md)
- [ADR-0028: Trace and Run Storage, Schema Versions and Determinism Comparison](0028-trace-and-run-storage.md)
- [ADR-0029: Deleting Documents and Collections Refuses Rather Than Cascades](0029-delete-refuses-rather-than-cascades.md)
- [ADR-0030: Chat Persistence Schema (Conversations, Messages, Generations, Citations, LLM Calls)](0030-chat-persistence-schema.md)
- [ADR-0031: Generation Task Lifecycle, Cancellation and SSE Replay](0031-generation-task-lifecycle-and-sse-replay.md)
- [ADR-0032: The `answer_question` Contract, Context Labels and Citation Mapping](0032-answer-question-contract-and-citations.md)
- [ADR-0033: Pipeline config identity and YAML loading](0033-pipeline-config-identity.md)
- [ADR-0034: Lexical retrieval with a hand-written BM25, in memory per index build](0034-lexical-retrieval-bm25.md)
- [ADR-0035: Hybrid retrieval with RRF: config keys and trace stages](0035-hybrid-retrieval-config-and-trace-stages.md)
- [ADR-0036: Run comparison: paired bootstrap interval and exact McNemar](0036-run-comparison-statistics.md)
- [ADR-0037: Launch Hardening: Access Key, Rate Limits and a TLS Reverse Proxy](0037-launch-hardening-access-key-rate-limits-tls-proxy.md)
- [ADR-0038: Pinned Local Models for the Reranker and the Claim Verifier](0038-pinned-reranker-and-verifier-models.md)
- [ADR-0039: New Pipeline-Config Features Are Optional Blocks; Absent Means Old Behaviour](0039-optional-config-blocks-keep-hashes-stable.md)
- [ADR-0040: Answer-Level Evaluation Runs](0040-answer-level-evaluation-runs.md)
- [ADR-0041: Local LLM Runtime and Pinned Models](0041-local-llm-runtime-and-pinned-models.md)
- [ADR-0042: Bake-off Outcome: Generator, Abstain Prompt, LLM Memory and Regenerate Seed](0042-bakeoff-outcome-generator-prompt-and-llm-memory.md)
- [ADR-0043: Golden Sets Are Agent-Curated Under User Delegation](0043-agent-curated-golden-sets.md)
- [ADR-0044: Language and Register Splits in Run Compare Are Exploratory](0044-compare-split-cells-exploratory.md)
- [ADR-0045: Multilingual NLI Model for the `mnli` Verifier](0045-multilingual-nli-model-mdeberta-xnli.md)
- [ADR-0046: Chat Traces Carry the `verify` Stage](0046-chat-traces-carry-the-verify-stage.md)
- [ADR-0047: Script-Aware Token Estimate and the Context-Window Check](0047-script-aware-token-estimate-and-context-window.md)
- [ADR-0049: Chats Are Soft-Deleted; Search Is a Plain Substring Scan](0049-chat-deletion-rename-and-search.md)
- [ADR-0050: Fixed Replies to Small Talk in Chat](0050-fixed-replies-to-small-talk.md)
- [ADR-0051: Files Are Read in Bounded Workers; Uploads up to 20 MiB](0051-parse-worker-and-upload-limits.md)
- [ADR-0052: The Claim Check Scores Passage Windows](0052-claim-check-scores-passage-windows.md)
- [ADR-0053: The Chat Context Budget Is a Deployment Setting](0053-chat-context-budget-is-a-deployment-setting.md)
- [ADR-0054: Poppler Extracts the Text of Bangla PDFs](0054-poppler-for-bangla-pdfs.md)
- [ADR-0055: Claims Are Also Checked Against Single Sentences; Windows Skip Headings](0055-claim-windows-skip-headings.md)
