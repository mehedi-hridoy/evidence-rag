"""Chunker factories: bind a configuration to the pure chunk functions."""

from dataclasses import asdict
from functools import partial

from evidencerag.core.chunking import fixed, structure
from evidencerag.core.chunking.fixed import FixedChunkerConfig, chunk_fixed
from evidencerag.core.chunking.structure import StructureChunkerConfig, chunk_structure
from evidencerag.domain.index_build import ChunkerSpec

# e5 max 512 minus the "passage: " prefix and special tokens (ADR-0026 §4), with margin.
MAX_CHUNK_TOKENS = 500


def fixed_chunker_spec(config: FixedChunkerConfig) -> ChunkerSpec:
    if config.chunk_tokens > MAX_CHUNK_TOKENS:
        raise ValueError(f"chunk_tokens must be <= {MAX_CHUNK_TOKENS} (embedder input limit)")
    return ChunkerSpec(
        name="fixed",
        version=fixed.VERSION,
        params=asdict(config),
        fn=partial(chunk_fixed, config=config),
    )


def structure_chunker_spec(config: StructureChunkerConfig) -> ChunkerSpec:
    if config.chunk_tokens > MAX_CHUNK_TOKENS:
        raise ValueError(f"chunk_tokens must be <= {MAX_CHUNK_TOKENS} (embedder input limit)")
    return ChunkerSpec(
        name="structure",
        version=structure.VERSION,
        params=asdict(config),
        fn=partial(chunk_structure, config=config),
    )


def chunker_spec(config: FixedChunkerConfig | StructureChunkerConfig) -> ChunkerSpec:
    """Pick the chunker for a config object (its type decides)."""
    if isinstance(config, StructureChunkerConfig):
        return structure_chunker_spec(config)
    return fixed_chunker_spec(config)
