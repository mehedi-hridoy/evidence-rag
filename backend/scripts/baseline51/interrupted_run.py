"""Start a run and kill its runner part way, to exercise ``run --resume`` on real data (#51).

    cd backend && uv run --extra model python scripts/baseline51/interrupted_run.py \
        --build <BUILD_ID> --config ../configs/baseline.yaml --after 10

Prints the run id. The first ``--after`` questions are stored; finish the run with
``evidencerag run --resume <RUN_ID> --golden ... --config ...``. Vector retriever only: the
kill is raised from the query embedder, like the determinism gate test does.
"""

import argparse
import asyncio
from collections.abc import Sequence
from pathlib import Path
from uuid import UUID

from evidencerag.adapters.embedders.cache import CachedEmbedder
from evidencerag.adapters.embedders.factory import make_embedder_pair
from evidencerag.adapters.git import current_commit
from evidencerag.adapters.golden import load_golden
from evidencerag.adapters.pipeline_yaml import load_pipeline_yaml
from evidencerag.adapters.storage.db import create_pool
from evidencerag.adapters.storage.embedding_cache import PgEmbeddingCache
from evidencerag.core.embedding import EmbedKind, Vector
from evidencerag.core.evaluation.split import Split
from evidencerag.services import runs
from evidencerag.settings import Settings


class Killed(BaseException):
    """Not an Exception, so per-question error isolation does not swallow it."""


class KillingEmbedder(CachedEmbedder):
    remaining = 0

    async def embed(self, kind: EmbedKind, texts: Sequence[str]) -> list[Vector]:
        if self.remaining == 0:
            raise Killed
        self.remaining -= 1
        return await super().embed(kind, texts)


async def main(build: UUID, config_path: Path, golden_path: Path, after: int, commit: str) -> None:
    settings = Settings()
    config = load_pipeline_yaml(config_path)
    golden = load_golden(golden_path)
    pool = create_pool(settings.database_url)
    await pool.open(wait=True)
    try:
        embedder = KillingEmbedder(make_embedder_pair(settings.embedder)[0], PgEmbeddingCache(pool))
        embedder.remaining = after
        run_id = await runs.start_run(
            pool,
            build_id=build,
            config_body=config.body,
            golden=golden,
            split=Split.DEV,
            git_commit=commit,
            config_name=config.name,
        )
        try:
            await runs.execute_run(
                pool,
                run_id=run_id,
                config_body=config.body,
                golden=golden,
                embedder=embedder,
                git_commit=commit,
            )
        except Killed:
            print(f"run {run_id} killed after {after} questions")
        else:
            raise SystemExit(f"run {run_id} finished before the kill; lower --after")
    finally:
        await pool.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", type=UUID, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--golden", type=Path, default=Path("../golden/fastapi/v1.jsonl"))
    parser.add_argument("--after", type=int, default=10)
    args = parser.parse_args()
    asyncio.run(main(args.build, args.config, args.golden, args.after, current_commit()))
