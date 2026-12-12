# ADR-0033: Pipeline config identity and YAML loading

- Status: Accepted
- Date: 2026-12-12

## Context
ADR-0028 §1 says a run and its traces carry `pipeline_configs.config_hash`, the hash of the
config body, but not which body. Chat, runs and the new YAML files (PLT-2, #50) each had their
own idea of it, so `{}` and the same config with defaults written out hashed differently.

## Options considered
1. Hash the body as written. Simple, but equal configs get different hashes and comparisons lie.
2. Hash the normalized body (defaults filled in), one parser for chat, runs and YAML.

## Decision
Option 2. It elaborates ADR-0028 §1 and supersedes nothing.
- The stored and hashed body is `normalize_pipeline_config(body)` (`domain/pipeline.py`): flat
  keys, every default filled in, `temperature` a float, `model` only when given. `name` is a
  label and is never hashed. The hash formula is unchanged (`pipeline_config_hash`).
- `pipeline_configs.insert_or_get` is the single write point and normalizes before hashing and
  storing, so an invalid or non-normalized body cannot be stored.
- YAML files are read with a PyYAML `SafeLoader` subclass: duplicate and non-string keys are
  rejected, unknown keys fail the shared parser, and only plain decimal integers are ints (no
  octal `010`, base-60 `1:20`, `2_000`, `0x10`; those stay strings and fail the type check).
  A `name` containing `/` or ending in `.yaml`/`.yml` is refused so `--config` can tell a
  path from a stored name.

## Consequences (trade-offs accepted)
- Adding a key to `DEFAULTS` or changing a default changes every hash on purpose. Old runs
  cannot be resumed and compare as different configs; that is correct, as the config differs.
- No legacy fallback for runs stored before normalization: there is no production data.
- Retrieval-only runs do not need `model`; chat does.

## Revisit if
Config keys become nested (the flat-key rule would need a versioned `"v"` in the hash), or
production data exists before the defaults change.
