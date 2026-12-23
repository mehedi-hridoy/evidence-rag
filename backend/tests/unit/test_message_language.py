from datetime import UTC, datetime
from uuid import uuid4

from evidencerag.domain.conversation import Generation, GenerationStatus, Message
from evidencerag.interfaces.api.routers.conversations import generation_out, message_out

NOW = datetime(2026, 12, 19, tzinfo=UTC)
BN = "আপনার নথিগুলোতে এর উত্তর পাওয়া যায়নি।"


def _gen(text: str) -> Generation:
    return Generation(
        id=uuid4(),
        message_id=uuid4(),
        conversation_id=uuid4(),
        build_id=uuid4(),
        trace_id=None,
        status=GenerationStatus.COMPLETED,
        text=text,
        finish_reason="stop",
        error=None,
        last_event_seq=None,
        started_at=NOW,
        finished_at=NOW,
    )


def _msg(role: str, content: str | None, gen: Generation | None = None) -> Message:
    return Message(
        id=uuid4(),
        conversation_id=uuid4(),
        seq=1,
        role=role,  # type: ignore[arg-type]
        content=content,
        created_at=NOW,
        generation=gen,
    )


def test_user_message_language_from_content() -> None:
    assert message_out(_msg("user", BN)).language == "bn"
    assert message_out(_msg("user", "What is RRF?")).language == "en"
    assert message_out(_msg("user", "12345")).language == "other"


def test_assistant_language_from_generation_text_not_content() -> None:
    out = message_out(_msg("assistant", None, _gen(BN)))
    assert out.language == "bn"
    assert out.generation is not None and out.generation.language == "bn"
    assert message_out(_msg("assistant", None, _gen("Reciprocal rank fusion."))).language == "en"


def test_assistant_without_generation_or_text_is_other() -> None:
    assert message_out(_msg("assistant", None)).language == "other"
    assert message_out(_msg("assistant", None, _gen(""))).language == "other"


def test_generation_out_language_in_json() -> None:
    assert generation_out(_gen(BN), ()).model_dump(mode="json")["language"] == "bn"
