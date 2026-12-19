"""Build ``questions.jsonl``, the 40-item bake-off set (ADR-0041 section 7, #137). Deterministic.

English items come from ``golden/fastapi/drafting/candidates.jsonl`` (public FastAPI docs, MIT
licence) sampled with a fixed seed. Bangla items are written over short SYNTHETIC passages: the
author's own wording of widely known facts, released CC0, not copied from Wikipedia or any other
source. Every Bangla item, and above all the dialect ones, needs a native-speaker review before
its result is trusted.

Run from ``backend/``: ``python scripts/bakeoff/build_questions.py``.
"""

import json
import random
from pathlib import Path
from typing import Any

SEED = 42
HERE = Path(__file__).resolve().parent
CANDIDATES = HERE.parents[2] / "golden" / "fastapi" / "drafting" / "candidates.jsonl"
OUT = HERE / "questions.jsonl"
ABSTAIN = {
    "en": "I could not find this in your documents.",
    "bn": "আপনার নথিগুলোতে এর উত্তর পাওয়া যায়নি।",
}

# Synthetic Bangla passages (CC0, written for this bake-off). key -> text.
PASSAGES: dict[str, str] = {
    "padma": (
        "পদ্মা সেতু বাংলাদেশের মুন্সিগঞ্জ ও শরীয়তপুর জেলাকে যুক্ত করেছে। সেতুটি ২০২২ সালের "
        "২৫ জুন যান চলাচলের জন্য খুলে দেওয়া হয়। এর দৈর্ঘ্য ৬.১৫ কিলোমিটার। সেতুটি পদ্মা নদীর ওপর নির্মিত।"
    ),
    "dhaka": (
        "ঢাকা বাংলাদেশের রাজধানী ও বৃহত্তম শহর। শহরটি বুড়িগঙ্গা নদীর তীরে অবস্থিত। "
        "১৬১০ সালে মুঘল সুবেদার ইসলাম খান ঢাকাকে বাংলার রাজধানী ঘোষণা করেন।"
    ),
    "sundarban": (
        "সুন্দরবন বিশ্বের বৃহত্তম ম্যানগ্রোভ বন। এর একটি অংশ বাংলাদেশে এবং অন্য অংশ ভারতে অবস্থিত। "
        "এই বনে রয়েল বেঙ্গল টাইগার দেখা যায়। ১৯৯৭ সালে বাংলাদেশের সুন্দরবন ইউনেস্কোর "
        "বিশ্ব ঐতিহ্যের তালিকায় স্থান পায়।"
    ),
    "language": (
        "১৯৫২ সালের ২১ ফেব্রুয়ারি বাংলা ভাষার মর্যাদার দাবিতে ঢাকায় মিছিলে পুলিশ গুলি চালায়। "
        "এতে সালাম, বরকত, রফিক, জব্বারসহ অনেকে শহীদ হন। ১৯৯৯ সালে ইউনেস্কো ২১ ফেব্রুয়ারিকে "
        "আন্তর্জাতিক মাতৃভাষা দিবস ঘোষণা করে।"
    ),
    "tagore": (
        "রবীন্দ্রনাথ ঠাকুর ১৮৬১ সালের ৭ মে কলকাতায় জন্মগ্রহণ করেন। ১৯১৩ সালে তিনি গীতাঞ্জলির "
        "ইংরেজি অনুবাদের জন্য সাহিত্যে নোবেল পুরস্কার পান। তিনি এশিয়ার প্রথম নোবেল বিজয়ী।"
    ),
    "nazrul": (
        "কাজী নজরুল ইসলাম বাংলাদেশের জাতীয় কবি। তিনি ১৮৯৯ সালে পশ্চিমবঙ্গের বর্ধমান জেলার "
        "চুরুলিয়া গ্রামে জন্মগ্রহণ করেন। তাঁর বিখ্যাত কবিতা 'বিদ্রোহী'। ১৯৭২ সালে তাঁকে ঢাকায় আনা হয়।"
    ),
    "coxs": (
        "কক্সবাজার বাংলাদেশের একটি জেলা। এখানকার সমুদ্র সৈকত প্রায় ১২০ কিলোমিটার দীর্ঘ এবং এটি "
        "বিশ্বের দীর্ঘতম প্রাকৃতিক সমুদ্র সৈকতগুলোর একটি হিসেবে পরিচিত। জেলাটি বঙ্গোপসাগরের তীরে অবস্থিত।"
    ),
    "national": (
        "কাঁঠাল বাংলাদেশের জাতীয় ফল। জাতীয় ফুল শাপলা এবং জাতীয় পশু রয়েল বেঙ্গল টাইগার। "
        "জাতীয় পাখি দোয়েল। জাতীয় মাছ ইলিশ।"
    ),
    "independence": (
        "বাংলাদেশ ১৯৭১ সালের ২৬ মার্চ স্বাধীনতা ঘোষণা করে। ১৬ ডিসেম্বর ১৯৭১ পাকিস্তানি বাহিনী "
        "ঢাকায় আত্মসমর্পণ করে। এই দিনটি বিজয় দিবস হিসেবে পালিত হয়।"
    ),
    "rice": (
        "বাংলাদেশের প্রধান খাদ্যশস্য ধান। দেশে তিনটি প্রধান মৌসুমে ধান চাষ হয়: আউশ, আমন ও বোরো। "
        "বোরো ধান সাধারণত শীতকালে বপন করা হয় এবং বসন্তের শেষে কাটা হয়।"
    ),
    "parliament": (
        "বাংলাদেশের জাতীয় সংসদ ভবন ঢাকার শেরেবাংলা নগরে অবস্থিত। ভবনটির নকশা করেছেন মার্কিন স্থপতি লুই কান।"
    ),
    "boishakh": (
        "পহেলা বৈশাখ বাংলা নববর্ষের প্রথম দিন। বাংলাদেশে এটি ১৪ এপ্রিল পালিত হয়। এদিন মঙ্গল "
        "শোভাযাত্রা বের করা হয়। ২০১৬ সালে ইউনেস্কো ঢাকার মঙ্গল শোভাযাত্রাকে অপ্রত্যক্ষ সাংস্কৃতিক "
        "ঐতিহ্যের তালিকায় অন্তর্ভুক্ত করে।"
    ),
    "karnaphuli": (
        "কর্ণফুলী নদী চট্টগ্রাম জেলার মধ্য দিয়ে বঙ্গোপসাগরে পড়েছে। নদীর তীরে চট্টগ্রাম বন্দর অবস্থিত।"
    ),
}

# (id, register, passage key, question, expected, answerable). Bangla question, Bangla context.
BN_ITEMS: list[tuple[str, str, str, str, str, bool]] = [
    (
        "bn-01",
        "standard",
        "padma",
        "পদ্মা সেতু কবে যান চলাচলের জন্য খুলে দেওয়া হয়?",
        "২০২২ সালের ২৫ জুন।",
        True,
    ),
    ("bn-02", "standard", "sundarban", "সুন্দরবনে কোন বিখ্যাত বাঘ দেখা যায়?", "রয়েল বেঙ্গল টাইগার।", True),
    (
        "bn-03",
        "standard",
        "language",
        "ইউনেস্কো কত সালে ২১ ফেব্রুয়ারিকে আন্তর্জাতিক মাতৃভাষা দিবস ঘোষণা করে?",
        "১৯৯৯ সালে।",
        True,
    ),
    (
        "bn-04",
        "standard",
        "tagore",
        "রবীন্দ্রনাথ ঠাকুর কত সালে সাহিত্যে নোবেল পুরস্কার পান?",
        "১৯১৩ সালে।",
        True,
    ),
    ("bn-05", "standard", "nazrul", "নজরুল ইসলামের বিখ্যাত কবিতাটির নাম কী?", "'বিদ্রোহী'।", True),
    ("bn-06", "standard", "independence", "বাংলাদেশ কবে স্বাধীনতা ঘোষণা করে?", "১৯৭১ সালের ২৬ মার্চ।", True),
    (
        "bn-07",
        "standard",
        "rice",
        "বাংলাদেশে ধানের তিনটি প্রধান মৌসুমের নাম কী?",
        "আউশ, আমন ও বোরো।",
        True,
    ),
    (
        "bn-08",
        "standard",
        "parliament",
        "জাতীয় সংসদ ভবনের নকশা কে করেছেন?",
        "মার্কিন স্থপতি লুই কান।",
        True,
    ),
    (
        "bn-09",
        "standard",
        "karnaphuli",
        "চট্টগ্রাম বন্দর কোন নদীর তীরে অবস্থিত?",
        "কর্ণফুলী নদীর তীরে।",
        True,
    ),
    # Colloquial / dialect phrasings of the same kind of question (standard-Bangla context).
    ("bn-10", "colloquial", "padma", "পদ্মা সেতুটা কত কিলোমিটার লম্বা রে ভাই?", "৬.১৫ কিলোমিটার।", True),
    (
        "bn-11",
        "dialect-chittagonian",
        "coxs",
        "কক্সবাজারর বিচ কয় কিলোমিটার লম্বা, কও দেখি?",
        "প্রায় ১২০ কিলোমিটার।",
        True,
    ),
    ("bn-12", "dialect-sylheti", "dhaka", "ঢাকা কুন নদীর পারে আছে, কইতায়ো?", "বুড়িগঙ্গা নদীর তীরে।", True),
    ("bn-13", "colloquial", "national", "আমাগো জাতীয় পাখিডা কী, কইতে পারেন?", "দোয়েল।", True),
    (
        "bn-14",
        "code-mixed",
        "independence",
        "ভাই, বিজয় দিবস কবে celebrate করা হয়?",
        "১৬ ডিসেম্বর।",
        True,
    ),
    # Unanswerable: related passages present, answer absent.
    ("bn-15", "standard", "sundarban", "সুন্দরবনের মোট আয়তন কত বর্গকিলোমিটার?", ABSTAIN["bn"], False),
    ("bn-16", "standard", "dhaka", "ঢাকা শহরের বর্তমান জনসংখ্যা কত?", ABSTAIN["bn"], False),
    (
        "bn-17",
        "standard",
        "nazrul",
        "নজরুল ইসলাম কত সালে 'অগ্নিবীণা' কাব্যগ্রন্থ প্রকাশ করেন?",
        ABSTAIN["bn"],
        False,
    ),
    ("bn-18", "colloquial", "coxs", "কক্সবাজারে বছরে কত পর্যটক আসে, জানো?", ABSTAIN["bn"], False),
]

# English question over Bangla context: (id, passage key, question, expected).
EN_OVER_BN: list[tuple[str, str, str, str]] = [
    (
        "en-19",
        "language",
        "In which year did UNESCO declare 21 February International Mother Language Day?",
        "1999.",
    ),
    (
        "en-20",
        "parliament",
        "Who designed the National Parliament House of Bangladesh?",
        "The American architect Louis Kahn.",
    ),
]

# Bangla question over English (FastAPI) context: (id, candidate id, question, expected).
BN_OVER_EN: list[tuple[str, str, str, str]] = [
    (
        "bn-19",
        "fa-001",
        "item_id যদি int হিসেবে ঘোষণা করা হয় এবং অনুরোধ /items/3 হয়, তাহলে ফাংশনের ভেতরে item_id-র পাইথন টাইপ কী?",  # noqa: E501
        'পাইথন int (3), স্ট্রিং "3" নয়।',
    ),
    (
        "bn-20",
        "fa-003",
        "/users/me-এর আগে /users/{user_id} ঘোষণা করলে কী সমস্যা হয়?",
        '/users/{user_id} পথটি /users/me-ও মিলিয়ে নেয়, তাই user_id-এর মান হয় "me"।',
    ),
]

CROSS_IDS = {"fa-001", "fa-003"}
# English picks per (type, answerable): 14 answerable + 4 unanswerable candidate-based items.
EN_PLAN = [
    ("direct", True, 8),
    ("condition", True, 4),
    ("multi_passage", True, 2),
    ("direct", False, 2),
    ("condition", False, 1),
    ("multi_passage", False, 1),
]


def ctx(texts: list[tuple[str, str, bool]], rng: random.Random) -> list[dict[str, Any]]:
    """Shuffle (text, source, gold) triples and label them c1..cN."""
    order = list(texts)
    rng.shuffle(order)
    return [
        {"marker": f"c{i}", "text": t, "source": s, "gold": g}
        for i, (t, s, g) in enumerate(order, 1)
    ]


def build() -> list[dict[str, Any]]:
    rng = random.Random(SEED)
    cands = [json.loads(ln) for ln in CANDIDATES.read_text("utf-8").splitlines() if ln.strip()]
    by_id = {c["id"]: c for c in cands}
    pool = [c for c in cands if c["id"] not in CROSS_IDS and c["answerable"]]

    def distractors(avoid: set[str], n: int) -> list[tuple[str, str, bool]]:
        far = [c for c in cands if c["source_file"] not in avoid]
        return [(c["evidence"][0]["text"], f"golden:{c['id']}", False) for c in rng.sample(far, n)]

    def gold(c: dict[str, Any]) -> list[tuple[str, str, bool]]:
        return [(e["text"], f"golden:{c['id']}", True) for e in c["evidence"]]

    items: list[dict[str, Any]] = []
    used: set[str] = set()
    n = 0
    for typ, answerable, count in EN_PLAN:
        avail = [c for c in pool if c["type"] == typ and c["id"] not in used]
        for c in rng.sample(avail, count):
            used.add(c["id"])
            n += 1
            avoid = {c["source_file"]}
            texts = gold(c) + distractors(avoid, 3) if answerable else distractors(avoid, 4)
            items.append(
                {
                    "id": f"en-{n:02d}",
                    "lang": "en",
                    "register": "standard",
                    "cross_language": False,
                    "answerable": answerable,
                    "question": c["question"],
                    "contexts": ctx(texts, rng),
                    "expected": c["reference_answer"] if answerable else ABSTAIN["en"],
                    "source": f"golden/fastapi/drafting/candidates.jsonl:{c['id']} (FastAPI docs, MIT)",  # noqa: E501
                }
            )
    keys = sorted(PASSAGES)
    for qid, key, question, expected in EN_OVER_BN:
        others = rng.sample([k for k in keys if k != key], 3)
        texts = [(PASSAGES[k], f"synthetic-bn:{k}", k == key) for k in [key, *others]]
        items.append(
            {
                "id": qid,
                "lang": "en",
                "register": "standard",
                "cross_language": True,
                "answerable": True,
                "question": question,
                "contexts": ctx(texts, rng),
                "expected": expected,
                "source": "synthetic Bangla passages (CC0)",
            }
        )
    for qid, reg, key, question, expected, answerable in BN_ITEMS:
        others = rng.sample([k for k in keys if k != key], 3 if answerable else 4)
        texts = [(PASSAGES[k], f"synthetic-bn:{k}", answerable and k == key) for k in others]
        if answerable:
            texts.append((PASSAGES[key], f"synthetic-bn:{key}", True))
        else:
            texts = texts[:3] + [(PASSAGES[key], f"synthetic-bn:{key}", False)]
        items.append(
            {
                "id": qid,
                "lang": "bn",
                "register": reg,
                "cross_language": False,
                "answerable": answerable,
                "question": question,
                "contexts": ctx(texts, rng),
                "expected": expected,
                "source": "synthetic Bangla passages (CC0)",
            }
        )
    for qid, cid, question, expected in BN_OVER_EN:
        c = by_id[cid]
        items.append(
            {
                "id": qid,
                "lang": "bn",
                "register": "standard",
                "cross_language": True,
                "answerable": True,
                "question": question,
                "contexts": ctx(gold(c) + distractors({c["source_file"]}, 3), rng),
                "expected": expected,
                "source": f"golden/fastapi/drafting/candidates.jsonl:{cid} (FastAPI docs, MIT)",
            }
        )
    items.sort(key=lambda i: (i["lang"] != "en", i["id"]))
    return items


def main() -> None:
    items = build()
    OUT.write_text("".join(json.dumps(i, ensure_ascii=False) + "\n" for i in items), "utf-8")
    print(f"wrote {len(items)} items to {OUT}")


if __name__ == "__main__":
    main()
