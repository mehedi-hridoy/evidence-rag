"""Chat routes Bangla to the multilingual verifier, reports the verifier that ran, and persists
``language`` / ``context_languages`` in the trace (#145 review M1, M2, S2)."""

from collections.abc import Mapping, Sequence
from dataclasses import replace

import pytest
from chat_helpers import (
    new_conversation,
    read_events,
    running,
    scalar,
    seed_index,
    send,
    wait_status,
)

from evidencerag.domain.ids import ChunkId
from evidencerag.domain.verification import Claim, Verdict, VerifyOutcome

pytestmark = pytest.mark.integration

BN_DOCS = [
    "পথ প্যারামিটার ইউআরএল থেকে মান সংগ্রহ করে। এগুলো রুটের পথে ঘোষণা করা হয়।",
    "কোয়েরি প্যারামিটার প্রশ্নবোধক চিহ্নের পরে আসে। এগুলো ডিফল্টভাবে ঐচ্ছিক।",
]
BN_QUESTION = "পথ প্যারামিটার কীভাবে কাজ করে?"


class Named:
    """A verifier stub: marks every claim supported and records that it ran."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.identity: Mapping[str, object] = {"verifier": name}
        self.calls = 0

    async def verify(
        self, claims: Sequence[Claim], chunks_by_id: Mapping[ChunkId, str]
    ) -> VerifyOutcome:
        self.calls += 1
        verdicts = tuple(
            Verdict(sentence_idx=c.sentence_idx, chunk_id=cid, verdict="supported", score=1.0)
            for c in claims
            for cid in c.cited
        )
        return VerifyOutcome(verdicts=verdicts, error=None, call=None)


def _final(db_url: str, nli: Named, multilingual: Named | None) -> tuple[dict, str]:  # type: ignore[type-arg]
    coll = seed_index(db_url, docs=BN_DOCS)
    with running(db_url, verifier="fake") as srv:
        deps = srv.app.state.engine_deps
        srv.app.state.engine_deps = replace(deps, verifier=nli, multilingual_verifier=multilingual)
        client = srv.client()
        conv = new_conversation(client, coll)
        gid = str(send(client, conv, BN_QUESTION).json()["generation_id"])
        final = read_events(client, gid)[-1]
        assert final.event == "verification.completed"
        wait_status(db_url, gid, {"completed"})
        return final.data, gid


def test_bangla_answer_reports_and_traces_the_multilingual_verifier(migrated_db_url: str) -> None:
    nli, mnli = Named("nli"), Named("mnli")
    data, gid = _final(migrated_db_url, nli, mnli)
    assert data["verifier"] == "mnli"
    assert "error" not in data
    assert (mnli.calls, nli.calls) == (1, 0)
    verify = scalar(
        migrated_db_url,
        "SELECT t.stages -> 'verify' FROM generations g JOIN traces t ON t.id = g.trace_id"
        " WHERE g.id = %s",
        gid,
    )
    assert verify["verifier"] == "mnli"
    assert verify["language"] == "bn"
    assert verify["context_languages"] == ["bn"]


def test_bangla_without_multilingual_verifier_is_unsupported_language(
    migrated_db_url: str,
) -> None:
    data, _ = _final(migrated_db_url, Named("nli"), None)
    assert data["error"] == "unsupported_language"
