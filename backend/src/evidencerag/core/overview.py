"""Requests about a whole document ("summarise this pdf"), and which passages to read for one
(ADR-0060). Pure. Agent-written core (waiver).

Search by meaning cannot serve these: "summarise this pdf" is not close to any passage. A message
counts only if every word of it is listed, so "summarise the refund policy" is still searched.
"""

import re
import unicodedata
from collections.abc import Iterator, Sequence
from itertools import accumulate

_WORDS = (
    # what to do
    "summarize summarise summary summaries summarized summarised overview gist tldr tl dr outline"
    " explain describe tell give show write make create get"
    # what about
    " document documents doc docs pdf pdfs file files text report paper resume cv book article"
    " contents content story collection collections"
    " main key important points point ideas idea takeaways topics topic"
    " bullet"
    # glue
    " a an the this that these those my our your its it all whole entire full uploaded attached"
    " here"
    " in on of for from with to into as is are was does do say says contain contains about inside"
    " what whats which can could would will you u me us i we want need please pls plz just now"
    " short brief quick quickly briefly simple detailed long few lines words hi hello hey ok and"
    # Bangla in Latin letters
    " ei ta ti tar er e ki ache ase dao den daw koro koren kore bolo bolun amake niye shongkhepe"
    # Bangla
    " সারাংশ সারমর্ম সারসংক্ষেপ সামারি সংক্ষেপে এই এ এটি এটা এটির এটার এর টি টা"
    " কালেকশন কালেকশনটি কালেকশনে কালেকশনের ফাইলগুলো ফাইলগুলোতে ফাইলগুলোর নথিগুলো নথিগুলোতে"
    " ফাইল ফাইলটি ফাইলটা ফাইলটির ফাইলটার ফাইলে ফাইলের নথি নথিটি নথিটির নথির নথিতে নথিটিতে"
    " ডকুমেন্ট ডকুমেন্টটি ডকুমেন্টটির ডকুমেন্টের ডকুমেন্টে পিডিএফ পিডিএফটি পিডিএফটির পিডিএফের পিডিএফে"
    " একটি একটা আমাকে মূল প্রধান বিষয় বিষয়গুলো কথা কথাগুলো কী কি নিয়ে আছে লেখা এখানে পুরো সব"
    " দাও দিন দেন করো করুন করে লেখো লিখুন বলো বলুন চাই"
)
_SUMMARY = re.compile(
    r"\b(?:summar\w*|overview|gist|tldr|tl dr|outline)\b"
    r"|(?:^| )(?:সারাংশ|সারমর্ম|সারসংক্ষেপ|সামারি|সংক্ষেপে|shongkhepe)(?: |$)"
)
_DOCUMENT = (
    r"(?:documents?|docs?|pdfs?|files?|text|report|paper|resume|cv|book|article|contents?"
    r"|collections?)"
)
_ABOUT = re.compile(
    rf"\b(?:explain|describe) .*{_DOCUMENT}\b"
    rf"|\bwhat(?:s| is| are| does| do)?\b.*\b{_DOCUMENT}\b.*\b(?:about|say|says|contain|contains)\b"
    rf"|\bwhat(?:s| is| are)? (?:in|inside|on) .*{_DOCUMENT}\b"
    r"|\bwhat(?:s| is)? (?:this|here|in here|inside|this about)$"
    rf"|\btell (?:me|us) about (?:\w+ )?{_DOCUMENT}\b"
    r"|\bwhat(?:s| is) the (?:whole |main )?story\b"
    r"|\b(?:main|key|important) (?:points?|ideas?|topics?|takeaways)\b"
    r"|\bki (?:ache|ase|niye)\b"
    r"|মূল (?:বিষয়|বিষয়গুলো|কথা|কথাগুলো)|প্রধান (?:বিষয়|বিষয়গুলো)"
    r"|(?:ফাইলে|ফাইলটি|ফাইলগুলো|ফাইলগুলোতে|কালেকশন|কালেকশনটি|কালেকশনে|নথিগুলো|নথিগুলোতে"
    r"|নথিতে|নথিটিতে|নথিটি|ডকুমেন্টে|পিডিএফে|এখানে|এটি|এটা) (?:কী|কি) (?:আছে|নিয়ে|লেখা)"
)
# "what does it say about X" asks for one thing, even when X is a listed word ("about it", "about
# leave" with a leave.pdf). "An overview about this" and "tell me about this" do not.
_ABOUT_ONE_THING = re.compile(
    r"(?<!overview )(?<!summary )(?<!summarise )(?<!summarize )(?<!explain )(?<!describe )(?<!me )"
    r"(?<!us )\babout (?!(?:please|pls|plz|briefly|quickly|now|just|and|in|can|could|give|tell"
    r"|summar\w*)\b)"
)
# "summerize", "summery", "sumarise", "summarrize".
_MISSPELT = re.compile(r"^sum+[aeiou]?r+([iye]\w*)$")
_ALL = re.compile(
    r"\b(?:documents|docs|pdfs|files|collections?|all)\b"
    r"|(?:^| )(?:সব|(?:ফাইলগুলো|নথিগুলো|কালেকশন)\S*)(?: |$)"
)
# "in 1 line", "in two sentences": how long, not what about.
_LENGTH = re.compile(
    r"\b(?:\d{1,3}|an?|one|two|three|four|five|ten) (?:lines?|sentences?|words?|bullets?|points?)\b"
)


def _normalise(text: str) -> str:
    text = unicodedata.normalize("NFC", text).casefold().replace("'", "").replace("\u2019", "")
    kept = "".join(ch if unicodedata.category(ch)[0] in "LNM" else " " for ch in text)
    return " ".join(kept.split())


_LISTED = frozenset(_normalise(word) for word in _WORDS.split())
_SUMMARY_N = re.compile(unicodedata.normalize("NFC", _SUMMARY.pattern))
_ABOUT_N = re.compile(unicodedata.normalize("NFC", _ABOUT.pattern))
_ALL_N = re.compile(unicodedata.normalize("NFC", _ALL.pattern))


def _titles(filename: str) -> Iterator[tuple[str, bool]]:
    """Ways a person may write a file's name, and whether each is only the start of it ("Gray Hat
    Python" for "Gray Hat Python - Python Programming.pdf")."""
    yield _normalise(filename), False
    words = _normalise(filename.rsplit(".", 1)[0]).split()
    yield " ".join(words), False
    if words[:1] in (["the"], ["a"], ["an"]):
        words = words[1:]
        yield " ".join(words), False
    for size in range(len(words) - 1, 1, -1):
        yield " ".join(words[:size]), True


def name_documents(text: str, filenames: Sequence[str]) -> tuple[str, list[int]]:
    """The normalised message with each file it names replaced by "document", and those files.
    The longest name wins, whichever file it belongs to."""
    message = _normalise(text)
    names = [(name, short, i) for i, f in enumerate(filenames) for name, short in _titles(f)]
    named: list[int] = []
    for name, short, i in sorted(names, key=lambda n: (-len(n[0]), n[2])):
        # A name made of listed words ("report.pdf") adds nothing to "summarise the report".
        if i in named or len(name) <= 2 or f" {name} " not in f" {message} ":
            continue
        # "Explain social engineering attacks" is about the subject, not a book that starts so.
        if short and not (
            _SUMMARY_N.search(message)
            or " book" in message
            or "chapter" in message
            or (name.count(" ") >= 2 and re.search(r"\btell (?:me|us) about\b", message))
        ):
            continue
        named.append(i)
        message = " ".join(f" {message} ".replace(f" {name} ", " document ").split())
    return message, sorted(named)


def match_overview(text: str, filenames: Sequence[str]) -> tuple[int, ...] | None:
    """Which of ``filenames`` (newest first) a request for an overview is about, as indexes.

    None: not such a request. A file named in the message wins; "these files" means all of them;
    otherwise the newest one.
    """
    message, named = name_documents(text, filenames)
    message = _LENGTH.sub(" ", message)
    words = ["summarise" if _MISSPELT.match(w) else w for w in message.split()]
    if not words or not all(w in _LISTED for w in words):
        return None
    message = " ".join(words)
    if _ABOUT_ONE_THING.search(message):
        return None
    if not (_SUMMARY_N.search(message) or _ABOUT_N.search(message)):
        return None
    if not filenames:
        return ()
    if named:
        return tuple(named)
    return tuple(range(len(filenames))) if _ALL_N.search(message) else (0,)


def spread(token_counts: Sequence[int], budget: int) -> list[int]:
    """Indexes of as many passages as fit ``budget``, evenly spaced from the first to the last.

    All of them when they fit. At least one, so a single passage over the budget is still read."""
    n = len(token_counts)
    # No choice can hold more passages than the shortest ones would, so start there.
    most = sum(total <= budget for total in accumulate(sorted(token_counts)))
    for size in range(most, 1, -1):
        picked = [round(i * (n - 1) / (size - 1)) for i in range(size)]
        if sum(token_counts[i] for i in picked) <= budget:
            return picked
    return [0] if n else []
