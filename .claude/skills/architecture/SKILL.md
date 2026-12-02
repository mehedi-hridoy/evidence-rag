---
name: architecture
description: Write or evaluate an EvidenceRAG architecture decision record (ADR) in docs/adr/. Use when a decision is needed before code (PRD working rule 2), when choosing between libraries or approaches, when a change would supersede an existing ADR, or when reviewing a design against the PRD.
argument-hint: "<decision to record or design to evaluate>"
---

# /architecture

Write or evaluate an ADR for EvidenceRAG. Every significant decision gets an ADR **before** code (PRD §3, rule 2).

## Before writing

1. Read `docs/PRD.md` §12, which holds ADR-001 to ADR-018, and every file in `docs/adr/`. Do not duplicate a decision that is already recorded.
2. If the new decision changes an accepted ADR, **do not edit that ADR**. Write a new one that supersedes it. The only change to the old ADR is its Status line, which becomes `superseded by ADR-NNNN`.
3. Number the new ADR as the highest number in `docs/adr/` plus one, with 4 digits (`0021`, `0022`, …). The file name is `docs/adr/NNNN-short-kebab-title.md`.
4. Ask the user for anything you cannot find in the PRD or the code, such as constraints or what they are leaning towards. Do not invent requirements.

## Format

Follow `docs/adr/0000-template.md` and match the style of the existing ADRs (see `0020-ids-timestamps-and-duplicates.md`):

```markdown
# ADR-NNNN: Title

- **Status:** Proposed | Accepted | Superseded by ADR-XXXX
- **Date:** YYYY-MM-DD

## Context
What forces this decision. Cite PRD requirement IDs (ING-2, RET-1, …) and related ADRs.

## Options considered
- **Option A:** what it is, its strengths, and what it costs.
- **Option B:** …
(At least two real options. "Do nothing" counts if it is viable.)

## Decision
The choice, stated plainly.

## Consequences (trade-offs accepted)
What gets easier, what gets harder, and what we now depend on.

## Revisit if
The concrete conditions that would reopen this decision.
```

A single ADR may contain several sub-decisions as numbered sections (see ADR-0020).

## Project constraints to check every option against

- Modular monolith. Layers point inward: `domain ← core ← adapters ← services ← interfaces`, and import-linter enforces it. `core` is pure, with no I/O.
- PostgreSQL + pgvector is the only datastore (ADR-003). Use plain SQL with psycopg 3 and no ORM (ADR-011).
- No RAG or agent frameworks (LangChain, LlamaIndex, Haystack, …). Use libraries only where reimplementing them teaches little (PRD §3, rule 4).
- Reproducibility of evaluation runs (ADR-009, ADR-010).
- Solo developer, about 10–12 hours a week: prefer the option they can explain and maintain.

## Evaluate mode

When asked to review a design or a proposal, check it against the constraints above and the relevant PRD sections. Report conflicts with existing ADRs explicitly, by ADR number.

## Links

Once the ADR is written, a PRD line that points at the decision should reference it, e.g. "see ADR-0019". The issue that implements the decision should link the ADR.
