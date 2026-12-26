# ADR-0058: "How It Works" Is an Architecture Diagram, and Test Collections Are Hidden

- **Status:** Accepted (2026-12-25, under the user's standing delegation)
- **Date:** 2026-12-25
- **Supersedes:** the part of ADR-0057, decision 6, that makes `/workbench` a live question view
- **Relates to:** ADR-0043, ADR-0056, ADR-0057

## Context

`/workbench` showed one question and one collection. The user wants the page to explain the whole system to anyone who opens it, without first knowing the documents or asking something. They also asked, twice, not to see the collections that exist only for tests (`exp-...`). Those hold the documents behind the test results, so they cannot be deleted.

## Options considered

- **Keep the question box above a diagram:** needs a collection picker and about 30 seconds per answer, and turns the page back into one specific case.
- **A static picture:** clear, but does not show the order in which the parts work.
- **Hide collections by name (`exp-`):** a hidden rule; anyone's folder could match it.
- **Hide every collection that has a test run:** a person who measures their own documents would see them vanish.

## Decision

1. `/workbench` shows the parts of the system and plays the two paths through them: adding a document and asking a question. Every step is also written below the diagram, so nothing has to be waited for. It loads no data. With reduced motion it does not play by itself.
2. The view of one real answer (ADR-0057, decisions 1 to 3) stays on the trace page, reached from "Trace" under each answer.
3. `collections.test_data` marks the documents of a test set. The migration sets it for collections that already have a test run; `evidencerag ingest --test-set` sets it for new ones. `GET /collections` returns the flag, and the app leaves these collections out of the picker, the default choice and the Documents page. Chats about them are left out of the chat list too; they are kept and still open by address.

## Consequences (trade-offs accepted)

- The diagram is written by hand. A change to the pipeline has to change `web/lib/architecture.ts` too.
- The added fields of `retrieval.completed` have no reader in the web app now. They stay, because they are additive and make the event stream complete.

## Revisit if

- The app gets its own way to run tests on a person's documents.
