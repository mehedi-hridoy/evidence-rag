"""Project helpers the bake-off needs, plus the single-phrase prompt variant (#137)."""

from evidencerag.core.language import text_language
from evidencerag.core.llm import Message
from evidencerag.domain.answer import ABSTAIN_PHRASES, is_abstention

__all__ = ["ABSTAIN_PHRASES", "apply_prompt_variant", "is_abstention", "text_language"]


def single_phrase_prompt(question: str) -> str:
    """Experiment (#137): name only the abstain phrase for the question's language."""
    phrase = ABSTAIN_PHRASES["bn"] if text_language(question) == "bn" else ABSTAIN_PHRASES["en"]
    return (
        "You answer questions using only the numbered context blocks provided by the user. "
        "After every sentence that relies on a block, cite it with its label in square brackets, "
        "for example [c1], placed after the sentence's final punctuation. "
        "Do not use knowledge from outside the context. "
        "Answer in the language of the question. "
        "If the context does not contain the answer, your whole reply must be exactly: "
        f'"{phrase}" Do not explain, apologise or add any other sentence.'
    )


def apply_prompt_variant(messages: tuple[Message, ...], variant: str) -> tuple[Message, ...]:
    if variant != "single-phrase":
        return messages
    question = messages[-1].content.rsplit("Question: ", 1)[-1]
    return (Message(role="system", content=single_phrase_prompt(question)), *messages[1:])
