"""Build candidates.jsonl for golden set B from a compact spec (ING-7, issue #163).

    python3 golden/bangladesh-wiki/drafting/build_candidates.py

Evidence is never typed by hand: each item names a document and a KEY substring, and the
evidence text is the whole sentence of that document containing KEY (it must match exactly one
sentence). So every quote is verbatim by construction; curate.py re-checks it anyway.
"""

import json
import re
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
CORPUS = HERE.parents[2] / "corpus" / "bangladesh-wiki"
OUT = HERE / "candidates.jsonl"
# A sentence ends at . ! ? or the danda, when the next character starts a new sentence.
_SPLIT = re.compile(r"(?<=[.!?।])\s+(?=[A-Z\"“(ঀ-৿#-])")


def _sentences(doc: str) -> list[str]:
    text = unicodedata.normalize("NFC", (CORPUS / doc).read_text(encoding="utf-8"))
    return [s for para in text.split("\n\n") for s in _SPLIT.split(para) if s.strip()]


def ev(doc: str, key: str) -> dict[str, str]:
    hits = [s for s in _sentences(doc) if key in s]
    if len(hits) != 1:
        raise SystemExit(f"{doc}: key {key!r} matches {len(hits)} sentences")
    return {"doc": doc, "text": hits[0]}


# (id, lang, register, type, question, answer, [(doc, key)], native_review)
STD, COL, DIA = "standard", "colloquial", "dialect"
D, M, C = "direct", "multi_passage", "condition"
ANSWERABLE = [
    (
        "gb-001",
        "en",
        STD,
        D,
        "When was the Padma Bridge inaugurated?",
        "On 25 June 2022.",
        [("en/padma-river.md", "inaugurated on 25 June 2022")],
        False,
    ),
    (
        "gb-002",
        "en",
        STD,
        D,
        "Which is the busiest port in Bangladesh?",
        "The Port of Chittagong.",
        [("en/chittagong.md", "busiest port in Bangladesh and the Bay of Bengal")],
        False,
    ),
    (
        "gb-003",
        "en",
        STD,
        D,
        "On the banks of which river is the city of Sylhet situated?",
        "The Surma River.",
        [("en/sylhet.md", "banks of the Surma River")],
        False,
    ),
    (
        "gb-004",
        "en",
        STD,
        D,
        "When did Pakistan surrender in Dhaka?",
        "On 16 December 1971.",
        [("en/liberation-war.md", "surrendered in Dhaka on 16 December 1971")],
        False,
    ),
    (
        "gb-005",
        "en",
        STD,
        D,
        "In which year did Rabindranath Tagore win the Nobel Prize?",
        "1913.",
        [("en/rabindranath-tagore.md", "In 1913, Tagore became the first")],
        False,
    ),
    (
        "gb-006",
        "en",
        STD,
        D,
        "Where and when was Sheikh Mujibur Rahman assassinated?",
        "On 15 August 1975, in his Dhanmondi 32 residence, in a coup d'état.",
        [("en/sheikh-mujibur-rahman.md", "On 15 August 1975, he was assassinated")],
        False,
    ),
    (
        "gb-007",
        "en",
        STD,
        C,
        "What happened on 25 March 1971 after the election won by the Awami League was ignored by the West Pakistani establishment?",
        "East Pakistan was met with brutal and suppressive force, in what came to be termed Operation Searchlight.",
        [("en/liberation-war.md", "after an election won by an East Pakistani political party")],
        False,
    ),
    (
        "gb-008",
        "en",
        STD,
        M,
        "Which river is Chittagong on, and where does it rank among Bangladeshi cities by size?",
        "It is on the Karnaphuli River and is the second-largest city after Dhaka.",
        [
            ("en/chittagong.md", "second-largest city in Bangladesh after the capital"),
            ("en/chittagong.md", "banks of the Karnaphuli River"),
        ],
        False,
    ),
    (
        "gb-009",
        "en",
        STD,
        M,
        "What did the students do on 21 February 1952, and how did the police respond?",
        "They defied the law and organised a protest; police opened fire and killed several students, including Abdus Salam, Rafiq Uddin Ahmed, Abul Barkat and Abdul Jabbar.",
        [
            ("en/language-movement.md", "defied the law and organised a protest"),
            ("en/language-movement.md", "police opened fire and killed"),
        ],
        False,
    ),
    (
        "gb-010",
        "en",
        STD,
        D,
        "How many tigers does the Sundarbans have according to the censuses cited?",
        "About 180 (106 in Bangladesh and 74 in India).",
        [("en/sundarbans.md", "about 180 tigers")],
        False,
    ),
    (
        "gb-011",
        "en",
        STD,
        C,
        "What happened to the flow of the Padma River after the Farakka Barrage was built?",
        "The maximum flows were reduced significantly, causing problems in Bangladesh such as the loss of fish species and increased saltwater intrusion.",
        [("en/padma-river.md", "After the construction of the Farakka Barrage")],
        False,
    ),
    (
        "gb-012",
        "en",
        STD,
        D,
        "Who named Dhaka Jahangirnagar, and in whose honour?",
        "Islam Khan I named it Jahangirnagar in honour of Emperor Jahangir.",
        [
            ("en/dhaka.md", "Islam Khan I was the first Mughal governor"),
            ("en/dhaka.md", "Khan named it Jahangirnagar"),
        ],
        False,
    ),
    (
        "gb-013",
        "en",
        STD,
        D,
        "When was the Sundarbans recognised as a UNESCO World Heritage Site?",
        "On 6 December 1997.",
        [("bn/sundarbans.md", "ইউনেস্কো বিশ্ব ঐতিহ্যবাহী স্থান হিসেবে স্বীকৃতি")],
        False,
    ),
    (
        "gb-014",
        "en",
        STD,
        D,
        "What is another name for the Padma River in Bangla, and why does it have it?",
        "Kirtinasha, because the works of Raja Rajballabh were destroyed by the river's erosion.",
        [("bn/padma-river.md", "পদ্মার আরেক নাম কীর্তিনাশা")],
        False,
    ),
    (
        "gb-015",
        "en",
        STD,
        D,
        "Through which district does the Ganges enter Bangladesh, becoming the Padma?",
        "Chapainawabganj district.",
        [("bn/padma-river.md", "চাঁপাইনবাবগঞ্জ জেলা দিয়ে বাংলাদেশে প্রবেশ করে")],
        False,
    ),
    (
        "gb-016",
        "en",
        STD,
        M,
        "How large is the population of the Dhaka metropolitan area according to the English and the Bangla articles?",
        "Both give 36.6 million (৩ কোটি ৬৬ লাখ).",
        [("en/dhaka.md", "estimated population of 36.6 million"), ("bn/dhaka.md", "৩ কোটি ৬৬ লাখ")],
        False,
    ),
    (
        "gb-017",
        "en",
        COL,
        D,
        "hey, how many tigers are actually left in the Sundarbans, do you know?",
        "About 180 (106 in Bangladesh and 74 in India).",
        [("en/sundarbans.md", "about 180 tigers")],
        False,
    ),
    (
        "gb-018",
        "bn",
        STD,
        D,
        "বিশ্বের বৃহত্তম ম্যানগ্রোভ বন কোনটি?",
        "সুন্দরবন (১০,২৭৭ বর্গকিলোমিটার জুড়ে বিস্তৃত)।",
        [("en/sundarbans.md", "it is the world's largest mangrove forest")],
        False,
    ),
    (
        "gb-019",
        "bn",
        STD,
        D,
        "রবীন্দ্রনাথ ঠাকুর ১৯১৩ সালে কোন পুরস্কার জিতেছিলেন?",
        "সাহিত্যে নোবেল পুরস্কার।",
        [("en/rabindranath-tagore.md", "In 1913, Tagore became the first")],
        False,
    ),
    (
        "gb-020",
        "bn",
        STD,
        D,
        "অপারেশন সার্চলাইট কার নির্দেশে শুরু হয়েছিল?",
        "ইয়াহিয়া খানের নির্দেশে।",
        [("en/liberation-war.md", "under the orders of Yahya Khan")],
        False,
    ),
    (
        "gb-021",
        "bn",
        STD,
        D,
        "বাংলাদেশের কোন গুরুত্বপূর্ণ শহর পদ্মার উত্তর তীরে অবস্থিত?",
        "রাজশাহী।",
        [("bn/padma-river.md", "রাজশাহী এই পদ্মার উত্তর তীরে অবস্থিত")],
        False,
    ),
    (
        "gb-022",
        "bn",
        STD,
        D,
        "পদ্মা নদীর আরেক নাম কী এবং কেন?",
        "কীর্তিনাশা; কারণ রাজা রাজবল্লভের কীর্তি পদ্মার ভাঙনে ধ্বংস হয়।",
        [("bn/padma-river.md", "পদ্মার আরেক নাম কীর্তিনাশা")],
        False,
    ),
    (
        "gb-023",
        "bn",
        STD,
        D,
        "যমুনা নদী কোন নদের প্রধান শাখা?",
        "ব্রহ্মপুত্র নদের।",
        [("bn/jamuna-river.md", "এটি ব্রহ্মপুত্র নদের প্রধান শাখা")],
        False,
    ),
    (
        "gb-024",
        "bn",
        STD,
        D,
        "চট্টগ্রাম শহর কোন নদীর তীরে অবস্থিত?",
        "কর্ণফুলী নদীর তীরে।",
        [("bn/chittagong.md", "কর্ণফুলী নদীর তীরে অবস্থিত")],
        False,
    ),
    (
        "gb-025",
        "bn",
        STD,
        M,
        "সিলেট কিসের জন্য পরিচিত এবং সেখানে কোন বিখ্যাত মাজার রয়েছে?",
        "চা বাগান ও প্রাকৃতিক দৃশ্যের জন্য; সেখানে শাহজালালের মাজার রয়েছে।",
        [
            ("bn/sylhet.md", "সিলেট তার চা বাগান এবং প্রাকৃতিক দৃশ্যের জন্য পরিচিত"),
            ("bn/sylhet.md", "শাহজালালের মাজার"),
        ],
        False,
    ),
    (
        "gb-026",
        "bn",
        STD,
        D,
        "ঢাকা বাংলাদেশের কোন নদীর কোন তীরে অবস্থিত?",
        "বুড়িগঙ্গা নদীর উত্তর তীরে।",
        [("bn/dhaka.md", "বুড়িগঙ্গা নদীর উত্তর তীরে একটি সমতল অঞ্চলে")],
        False,
    ),
    (
        "gb-027",
        "bn",
        STD,
        D,
        "মুক্তিযুদ্ধ কত মাস স্থায়ী হয়েছিল এবং কীভাবে শেষ হয়?",
        "নয় মাস; ১৯৭১ সালের ১৬ ডিসেম্বর ঢাকায় পাকিস্তান সেনাবাহিনীর আত্মসমর্পণের মাধ্যমে।",
        [("bn/liberation-war.md", "দীর্ঘ নয় মাসের এই যুদ্ধের সমাপ্তি ঘটে")],
        False,
    ),
    (
        "gb-028",
        "bn",
        STD,
        D,
        "বাংলাদেশে কত সালে সংসদীয় শাসনব্যবস্থা পুনঃপ্রতিষ্ঠিত হয়?",
        "১৯৯১ সালে।",
        [("bn/bangladesh.md", "১৯৯১ সালে সংসদীয় শাসনব্যবস্থা পুনঃপ্রতিষ্ঠিত হয়")],
        False,
    ),
    (
        "gb-029",
        "bn",
        STD,
        D,
        "কাজী নজরুল ইসলাম বাংলাদেশের কী হিসেবে স্বীকৃত?",
        "জাতীয় কবি।",
        [("bn/kazi-nazrul-islam.md", "তিনি বাংলাদেশের জাতীয় কবি")],
        False,
    ),
    (
        "gb-030",
        "bn",
        STD,
        D,
        "শেখ মুজিবুর রহমান কোথায় জন্মগ্রহণ করেন?",
        "গোপালগঞ্জ মহকুমার টুঙ্গিপাড়া গ্রামে।",
        [("bn/sheikh-mujibur-rahman.md", "টুঙ্গিপাড়া গ্রামে একটি বাঙালি মুসলমান পরিবারে জন্মগ্রহণ করেন")],
        False,
    ),
    (
        "gb-031",
        "bn",
        STD,
        D,
        "ভারত ও বাংলাদেশের জাতীয় সংগীত কোন কবির রচনা?",
        "রবীন্দ্রনাথ ঠাকুরের।",
        [("bn/rabindranath-tagore.md", "জাতীয় সংগীত।")],
        False,
    ),
    (
        "gb-032",
        "bn",
        STD,
        M,
        "ঢাকা কোন মর্যাদার শহর এবং বাংলাদেশের দ্বিতীয় বৃহত্তম নগরী কোনটি?",
        "ঢাকা বাংলাদেশের রাজধানী ও বৃহত্তম শহর; দ্বিতীয় বৃহত্তম নগরী চট্টগ্রাম।",
        [("bn/dhaka.md", "ঢাকা বাংলাদেশের রাজধানী ও মহানগর"), ("bn/chittagong.md", "দ্বিতীয় বৃহত্তম নগরী")],
        False,
    ),
    (
        "gb-033",
        "bn",
        STD,
        D,
        "২০০৪ খ্রিষ্টাব্দের হিসেব অনুযায়ী সুন্দরবনে কতটি রয়েল বেঙ্গল টাইগার ছিল?",
        "৫০০টি।",
        [("bn/sundarbans.md", "২০০৪ খ্রিষ্টাব্দের হিসেব মতে সুন্দরবন ৫০০ রয়েল বেঙ্গল টাইগারের আবাসস্থল")],
        False,
    ),
    (
        "gb-034",
        "bn",
        COL,
        D,
        "ঢাকা শহরটা কোন নদীর পারে বলো তো?",
        "বুড়িগঙ্গা নদীর উত্তর তীরে।",
        [("bn/dhaka.md", "বুড়িগঙ্গা নদীর উত্তর তীরে একটি সমতল অঞ্চলে")],
        False,
    ),
    (
        "gb-035",
        "bn",
        COL,
        D,
        "সিলেটের যে মাজারে হাজার হাজার মানুষ যায়, ওটা কার?",
        "শাহজালালের মাজার।",
        [("bn/sylhet.md", "শাহজালালের মাজার")],
        False,
    ),
    (
        "gb-036",
        "bn",
        COL,
        D,
        "ভাই, পদ্মা সেতু কবে খুলে দিছিল রে?",
        "২০২২ সালের ২৫ জুন।",
        [("en/padma-river.md", "inaugurated on 25 June 2022")],
        False,
    ),
    (
        "gb-037",
        "bn",
        COL,
        D,
        "চাটগাঁ শহরটা কত বড়, আর বন্দরটা কেমন ব্যস্ত?",
        "চট্টগ্রামের স্থলভাগের আয়তন ১৫৭ বর্গকিলোমিটার; বন্দরটি বাংলাদেশ ও বঙ্গোপসাগরের ব্যস্ততম বন্দর।",
        [("bn/chittagong.md", "স্থলভাগের আয়তন ১৫৭ বর্গকিলোমিটার")],
        False,
    ),
    (
        "gb-038",
        "bn",
        DIA,
        D,
        "হাছা কইরা কন তো, পদ্মা নদীর আরেক নাম কী কয়?",
        "কীর্তিনাশা।",
        [("bn/padma-river.md", "পদ্মার আরেক নাম কীর্তিনাশা")],
        True,
    ),
    (
        "gb-039",
        "bn",
        DIA,
        D,
        "সিলটর মানুষ কিতার লাগি বিখ্যাত?",
        "চা বাগান ও প্রাকৃতিক দৃশ্যের জন্য।",
        [("bn/sylhet.md", "সিলেট তার চা বাগান এবং প্রাকৃতিক দৃশ্যের জন্য পরিচিত")],
        True,
    ),
    (
        "gb-040",
        "bn",
        DIA,
        D,
        "চাটগাঁ শহর কুন গাঙর পারে আছে?",
        "কর্ণফুলী নদীর তীরে।",
        [("bn/chittagong.md", "কর্ণফুলী নদীর তীরে অবস্থিত")],
        True,
    ),
    (
        "gb-041",
        "bn",
        DIA,
        D,
        "ঢাকার নাম জাহাঙ্গীরনগর কেডা রাখছিল?",
        "ইসলাম খান; সম্রাট জাহাঙ্গীরের সম্মানে।",
        [
            ("en/dhaka.md", "Islam Khan I was the first Mughal governor"),
            ("en/dhaka.md", "Khan named it Jahangirnagar"),
        ],
        True,
    ),
    (
        "gb-052",
        "bn",
        STD,
        D,
        "কাজী নজরুল ইসলাম কোন নামে পরিচিতি লাভ করেন?",
        "'বিদ্রোহী কবি' নামে।",
        [("bn/kazi-nazrul-islam.md", "'বিদ্রোহী কবি' হিসেবে পরিচিতি লাভ করেন")],
        False,
    ),
    (
        "gb-053",
        "bn",
        STD,
        D,
        "শেখ মুজিবুর রহমান কত তারিখে জন্মগ্রহণ করেন?",
        "১৯২০ সালের ১৭ মার্চ।",
        [("bn/sheikh-mujibur-rahman.md", "১৯২০ খ্রিষ্টাব্দের ১৭ই মার্চ")],
        False,
    ),
    (
        "gb-054",
        "bn",
        STD,
        D,
        "পদ্মা সেতু কবে চালু হয়?",
        "২০২২ সালের ২৫ জুন।",
        [("bn/bangladesh.md", "২০২২ সালের ২৫ জুন পদ্মা সেতু চালু")],
        False,
    ),
    (
        "gb-055",
        "bn",
        STD,
        D,
        "গোয়ালন্দে পদ্মা নদী কোন নদীর সাথে মিলিত হয়?",
        "যমুনা নদীর সাথে।",
        [("bn/padma-river.md", "গোয়ালন্দে যমুনা নদীর সাথে মিলিত হয়ে")],
        False,
    ),
    (
        "gb-056",
        "bn",
        STD,
        D,
        "চট্টগ্রাম বন্দর দিয়ে কোন কোন পণ্য রপ্তানি হয়?",
        "চা, পাট এবং পেট্রোলিয়ামজাত পণ্য।",
        [("bn/chittagong.md", "চা, পাট এবং পেট্রোলিয়ামজাত পণ্য")],
        False,
    ),
    (
        "gb-057",
        "bn",
        STD,
        C,
        "ক্ষমতা হস্তান্তর না করে ভুট্টো কী করতে থাকেন?",
        "অপারেশন সার্চলাইটের গোপন পরিকল্পনা করতে থাকেন।",
        [("bn/liberation-war.md", "ভুট্টো ক্ষমতা হস্তান্তর না করে")],
        False,
    ),
]
# (id, lang, register, question, [absent terms: English and Bangla], native_review)
UNANSWERABLE = [
    ("gb-042", "en", STD, "How tall is the Burj Khalifa?", ["Burj Khalifa", "বুর্জ খলিফা"], False),
    ("gb-043", "bn", STD, "বিটকয়েন কে আবিষ্কার করেছেন?", ["Bitcoin", "বিটকয়েন"], False),
    ("gb-044", "en", STD, "Who painted the Mona Lisa?", ["Mona Lisa", "মোনালিসা"], False),
    ("gb-045", "bn", STD, "আইফেল টাওয়ার কোথায় অবস্থিত?", ["Eiffel", "আইফেল"], False),
    (
        "gb-046",
        "en",
        STD,
        "What is the length of the Padma Bridge in kilometres?",
        ["6.15", "৬.১৫"],
        False,
    ),
    (
        "gb-047",
        "en",
        STD,
        "Which company built the main bridge structure of the Padma Bridge?",
        ["China Major Bridge", "চায়না মেজর ব্রিজ"],
        False,
    ),
    ("gb-048", "en", STD, "Who is the chief executive of Tesla?", ["Tesla", "টেসলা"], False),
    ("gb-049", "bn", COL, "ভাই, ইউটিউব কবে চালু হইছিল জানো?", ["YouTube", "ইউটিউব"], False),
    ("gb-050", "bn", STD, "তাজমহল নির্মাণ শুরু হয়েছিল কোন সালে?", ["Taj Mahal", "তাজমহল"], False),
    (
        "gb-051",
        "en",
        STD,
        "Who composed the national anthem of Pakistan?",
        ["Jalandhari", "জালন্ধরী"],
        False,
    ),
]


def _row(rid, lang, reg, typ, q, a, evs, native, absent=None):
    cands = [ev(d, k) for d, k in evs]
    cross = any(c["doc"].split("/")[0] != lang for c in cands) if cands else False
    row = {
        "id": rid, "question": q, "type": typ, "paraphrased": False, "answerable": typ != "unanswerable",
        "reference_answer": a, "evidence": cands, "language": lang, "register": reg,
        "source_file": sorted({c["doc"] for c in cands}), "cross_language": cross,
        "needs_native_review": native, "drafted_by": "agent", "edited": False,
    }  # fmt: skip
    if absent:
        row["absent_terms"] = absent
    return row


def main() -> None:
    rows = [_row(*a[:7], a[7]) for a in ANSWERABLE]
    rows += [
        _row(i, lg, rg, "unanswerable", q, "", [], nr, absent=t)
        for i, lg, rg, q, t, nr in UNANSWERABLE
    ]
    OUT.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8"
    )
    print(f"wrote {len(rows)} candidates to {OUT}")


if __name__ == "__main__":
    main()
