# ADR-0039: New Pipeline-Config Features Are Optional Blocks; Absent Means Old Behaviour

- **Status:** Accepted
- **Date:** 2026-12-12

## Context

ADR-0033 hashes the normalized config body, and its consequences accept that "adding a key to `DEFAULTS` changes every hash on purpose", because there was no production data. ADR-0035 kept flat keys and rejected nested ones. ADR-0033's own revisit trigger is "production data exists before the defaults change", and launch creates that data. Conversations pin a stored config (CHAT-1), and a stored row is normalized again when it is read. If a new key gets a default that changes behaviour, an old hash silently starts to mean new behaviour, and traces and runs that carry that hash stop describing what ran (ADR-009, ADR-010). Three launch features add config: rerank (#105, RET-4), the chunker (#106) and rewrite (#109, CHAT-2). #105 and #109 disagree on how to add one.

Note: the user waived the core-logic rule (PRD §3 rule 3) on 2026-12-12 for launch speed. Before launch the user must still be able to explain this rule (PRD §3 rule 7).

## Options considered

- **Add the feature to `DEFAULTS` (#109's approach):** every config gets the key. Each feature changes every hash, and stored rows change behaviour under their old hash.
- **Optional block, absent unless given (#105's approach):** an absent block means the behaviour before the feature, so old hashes keep their meaning. A product default that turns the feature on is written into the body that chat creates, which gives it a new hash.
- **Version the hash (`"v": 2`):** honest, but it re-hashes everything and needs a migration story for every change.

## Decision

1. **New features are optional blocks** (`rerank: {...}`, `rewrite: {...}`): validated strictly when present, with defaults filled only inside a present block, and never added to `DEFAULTS`. An absent block means the behaviour before the feature existed. This answers the revisit triggers of ADR-0033 ("config keys become nested", "production data exists") and ADR-0035 ("a reranker is added") without superseding them: their flat-key rule and normalization stand, and the `"v"` version ADR-0033 anticipated is not needed because an absent block leaves every existing body, and so its hash, unchanged. Existing flat keys keep their shape and hash. Canonical JSON (`sort_keys`, recursive) hashes nested blocks deterministically. ADR-0035's rejection of nested config was about restructuring existing keys.
2. **Product defaults go in the chat default body**, `services/config.py` (`{"model": ..., **DEFAULTS, "rewrite": {"enabled": True}}`), not in `DEFAULTS`. New conversations get the feature, under a new hash. Old conversations keep their old behaviour.
3. **`DEFAULTS` is frozen from launch on.** Changing it would now change the meaning of stored hashes. A change needs a new ADR with a migration or a hash version.
4. **Build-time settings stay out of the pipeline config.** The chunker belongs to the index build (ADR-0027), and a run names its build. A `chunker` key in the pipeline config would be a second, unenforced source of truth.

## Consequences (trade-offs accepted)

- Two conversations can behave differently with the same code, because they pinned different bodies. That is intended, and the hash shows it.
- "Absent" and "present with `enabled: false`" behave the same but hash differently. Comparisons treat them as different configs, which is conservative but correct.
- Defaults inside an empty block are not uniform: `rewrite: {}` normalizes to `{"enabled": true}`, but `rerank: {}` normalizes to `{"enabled": false, "top_n": 20}`. Write `enabled` explicitly in configs; a new block should state its own empty-block default.
- Turning a feature off by default later only needs the chat default body to change.

## Revisit if

- A feature cannot have an "off" that equals the old behaviour. Then version the hash (supersede ADR-0033).
- Configs need many blocks, so a schema version per block becomes cheaper than this rule.
