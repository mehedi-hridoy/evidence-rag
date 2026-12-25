"""Shared world for run/metrics tests: two documents, windowed chunks, golden files."""

import asyncio
import json
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

from fakes import FakeTokenizer, content_hash, fake_parser

from evidencerag.adapters.embedders.cache import CachedEmbedder
from evidencerag.adapters.embedders.fake import FakeEmbedder
from evidencerag.adapters.storage import collections as collections_repo
from evidencerag.adapters.storage import documents as documents_repo
from evidencerag.adapters.storage.db import Pool, create_pool
from evidencerag.adapters.storage.embedding_cache import PgEmbeddingCache
from evidencerag.core.embedding import Embedder
from evidencerag.domain.chunk import Chunk
from evidencerag.domain.document import Section
from evidencerag.domain.ids import ChunkId, DocumentId
from evidencerag.domain.index_build import ChunkerSpec
from evidencerag.services import index_build as build_svc

# Ten-character words: with a 10-character window every word is exactly one chunk.
DOC_A = "alpha_0001beta__0002gamma_0003delta_0004"  # chunks a0..a3
DOC_B = "zulu__0001yank__0002"  # chunks b0, b1
CHUNK_ORDER = ("a0", "a1", "a2", "a3", "b0", "b1")  # (document, ord) order


def windowed_chunker(per_chunk: int = 1) -> ChunkerSpec:
    """TEST-ONLY: 10-character windows, each reporting ``per_chunk`` tokens."""

    def fn(
        *,
        document_id: DocumentId,
        text: str,
        sections: Sequence[Section],
        tokens: Sequence[tuple[int, int]],
    ) -> list[Chunk]:
        return [
            Chunk(
                document_id=document_id,
                ord=n,
                start=s,
                end=min(s + 10, len(text)),
                token_count=per_chunk,
                heading_path=(),
                text=text[s : s + 10],
            )
            for n, s in enumerate(range(0, len(text), 10))
        ]

    return ChunkerSpec(
        name="window10", version=f"t{per_chunk}", params={"tokens": per_chunk}, fn=fn
    )


@dataclass
class World:
    build_id: UUID
    chunk: dict[str, ChunkId]  # "a0".."b1" -> chunk id


def run_async[T](url: str, scenario: Callable[[Pool], Awaitable[T]]) -> T:
    async def main() -> T:
        pool = create_pool(url)
        await pool.open()
        try:
            return await scenario(pool)
        finally:
            await pool.close()

    return asyncio.run(main())


async def make_world(
    pool: Pool, *, tokens_per_chunk: int = 1, embedder: Embedder | None = None
) -> World:
    async with pool.connection() as conn, conn.transaction():
        coll = await collections_repo.insert(conn, "c", owner=None)
        for name, text in (("a.md", DOC_A), ("b.md", DOC_B)):
            await documents_repo.insert_or_get(
                conn,
                collection_id=coll.id,
                filename=name,
                content_hash=content_hash(text),
                parsed=fake_parser(text.encode()),
                language="en",
            )
    out = await build_svc.build_index(
        pool,
        collection_id=coll.id,
        chunker=windowed_chunker(tokens_per_chunk),
        tokenizer=FakeTokenizer(),
        embedder=CachedEmbedder(embedder or FakeEmbedder(), PgEmbeddingCache(pool)),
        activate=True,
    )
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT c.id FROM chunks c JOIN documents d ON d.id = c.document_id"
            " WHERE c.build_id = %s ORDER BY d.filename, c.ord",
            (out.build.id,),
        )
        ids = [ChunkId(r[0]) for r in await cur.fetchall()]
    return World(build_id=out.build.id, chunk=dict(zip(CHUNK_ORDER, ids, strict=True)))


def write_golden(directory: Path, rows: Sequence[dict[str, Any]], dataset: str = "fa") -> Path:
    path = directory / dataset / "v1.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    return path


def question(
    qid: str,
    text: str,
    qtype: str = "direct",
    evidence: Sequence[tuple[str, str]] = (("a.md", "alpha_0001"),),
    *,
    language: str | None = None,
    register: str | None = None,
) -> dict[str, Any]:
    answerable = qtype != "unanswerable"
    extra = {k: v for k, v in (("language", language), ("register", register)) if v}
    return {
        **extra,
        "id": qid,
        "question": text,
        "type": qtype,
        "paraphrased": False,
        "answerable": answerable,
        "reference_answer": "ref" if answerable else "",
        "evidence": [{"doc": d, "text": t} for d, t in evidence] if answerable else [],
    }


# --- golden B (ADR-0040 §11): English and Bangla documents, language/register-tagged questions ---

GOLDEN_B_DOCS = {
    "en.md": "The company net income grew by twelve percent in 2024 and costs stayed flat.\n",
    "bn.md": "কোম্পানির নিট আয় ২০২৪ সালে বারো শতাংশ বেড়েছে এবং খরচ অপরিবর্তিত ছিল।\n",
    # 11 Bangla letters inside ~70 English ones: stays "en" under the 30% rule.
    "mixed.md": "The annual report is short. Costs stayed flat. রিপোর্ট সংক্ষিপ্ত। Revenue grew.\n",
}

# (id, query language, register, type, evidence quotes) -> evidence language, gold pair cell:
#  gb-1 en-en | gb-2 en-bn | gb-3 bn-en | gb-4 bn-bn | gb-5 bn-bn colloquial | gb-6 bn-bn dialect
#  gb-7 bn, unanswerable (no evidence language) | gb-8 en, letterless evidence ("other")
_GOLDEN_B: tuple[tuple[str, str, str, str, tuple[tuple[str, str], ...]], ...] = (
    ("gb-1", "en", "standard", "direct", (("en.md", "net income grew"),)),
    ("gb-2", "en", "standard", "direct", (("bn.md", "নিট আয়"),)),
    ("gb-3", "bn", "standard", "direct", (("en.md", "costs stayed flat"),)),
    ("gb-4", "bn", "standard", "direct", (("bn.md", "বারো শতাংশ"),)),
    ("gb-5", "bn", "colloquial", "direct", (("mixed.md", "রিপোর্ট সংক্ষিপ্ত"),)),
    ("gb-6", "bn", "dialect", "direct", (("bn.md", "খরচ অপরিবর্তিত"),)),
    ("gb-7", "bn", "standard", "unanswerable", ()),
    ("gb-8", "en", "standard", "direct", (("en.md", "2024"),)),
)
# gb-8's quote has letters? "2024" has none: letterless -> "other".


def golden_b_rows() -> list[dict[str, Any]]:
    return [
        question(qid, f"query {qid}", qtype, evidence, language=lang, register=reg)
        for qid, lang, reg, qtype, evidence in _GOLDEN_B
    ]
