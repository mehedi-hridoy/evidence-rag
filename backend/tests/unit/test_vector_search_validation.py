"""Input validation of search_build; it fails before touching the connection."""

import asyncio
from datetime import UTC, datetime
from typing import Any, cast
from uuid import uuid4

import numpy as np
import pytest

from evidencerag.adapters.storage.vector_search import search_build
from evidencerag.domain.ids import CollectionId, IndexBuildId
from evidencerag.domain.index_build import BuildStatus, IndexBuild


def make_build(status: BuildStatus = BuildStatus.READY) -> IndexBuild:
    return IndexBuild(
        id=IndexBuildId(uuid4()),
        collection_id=CollectionId(uuid4()),
        doc_set_hash="d",
        config_hash="c",
        chunker_config={},
        embed_model="m",
        embed_revision="r",
        status=status,
        environment={},
        created_at=datetime.now(UTC),
        finished_at=None,
    )


def good_query() -> np.ndarray[Any, np.dtype[np.float32]]:
    q = np.zeros(384, dtype=np.float32)
    q[0] = 1.0
    return q


def call(build: IndexBuild, query: Any, k: int) -> None:
    asyncio.run(search_build(cast(Any, None), build=build, query=query, k=k))


def test_building_build_rejected() -> None:
    with pytest.raises(ValueError, match="ready"):
        call(make_build(BuildStatus.BUILDING), good_query(), 5)


def test_failed_build_rejected() -> None:
    with pytest.raises(ValueError, match="ready"):
        call(make_build(BuildStatus.FAILED), good_query(), 5)


def test_two_dimensional_query_rejected() -> None:
    with pytest.raises(ValueError, match="1-D"):
        call(make_build(), np.ones((1, 384), dtype=np.float32), 5)


def test_wrong_dimension_rejected() -> None:
    with pytest.raises(ValueError, match="384"):
        call(make_build(), np.ones(383, dtype=np.float32), 5)


def test_float64_query_rejected() -> None:
    with pytest.raises(ValueError, match="float32"):
        call(make_build(), np.ones(384, dtype=np.float64), 5)


@pytest.mark.parametrize("bad", [np.nan, np.inf, -np.inf])
def test_non_finite_query_rejected(bad: float) -> None:
    q = good_query()
    q[3] = bad
    with pytest.raises(ValueError, match="finite"):
        call(make_build(), q, 5)


def test_zero_query_rejected() -> None:
    with pytest.raises(ValueError, match="non-zero"):
        call(make_build(), np.zeros(384, dtype=np.float32), 5)


@pytest.mark.parametrize("k", [0, -1])
def test_k_below_one_rejected(k: int) -> None:
    with pytest.raises(ValueError, match="k must"):
        call(make_build(), good_query(), k)
