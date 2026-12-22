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
        [
            ("en/padma-river.md", "After the construction of the Farakka Barrage"),
            ("en/padma-river.md", "The flow reduction caused many problems in Bangladesh"),
        ],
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
        {"absence": ["1997", "6 December"]},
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
        {"absence": ["Kirtinasha", "Kirtinasa", "Rajballabh"]},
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
        {"absence": ["Chapainawabganj", "Chapai"]},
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
        "ঢাকা বাংলাদেশের কোন মর্যাদার শহর, এবং ঢাকার পরের দ্বিতীয় বৃহত্তম নগরীর স্থলভাগের আয়তন কত?",
        "ঢাকা বাংলাদেশের রাজধানী ও বৃহত্তম শহর; দ্বিতীয় বৃহত্তম নগরীর স্থলভাগের আয়তন ১৫৭ বর্গকিলোমিটার।",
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
        "সিলট শহর কিতার লাগি বিখ্যাত?",
        "চা বাগান ও প্রাকৃতিক দৃশ্যের জন্য।",
        [("bn/sylhet.md", "সিলেট তার চা বাগান এবং প্রাকৃতিক দৃশ্যের জন্য পরিচিত")],
        True,
    ),
    (
        "gb-040",
        "bn",
        DIA,
        D,
        "চাটগাঁ শহর হন গাঙর পারে আছে?",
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


def X(**kw: object) -> dict[str, object]:
    """Extras for a candidate: para (blind rewrite), absence (terms), group (variant group)."""
    return kw


# Refreeze additions (review of PR #173). Cross-language items use a fact that exists ONLY in
# the other language's article: `absence` lists terms that curate.py must NOT find in the
# question-language article of the same topic. NEW items first, then the rewrites below.
# fmt: off
NEW = [
    # English question over a fact found only in the Bangla article (absence: English terms).
    ("gb-058", "en", STD, D, "How far is Cox's Bazar from the city of Chittagong?", "152 km.",
     [("bn/coxs-bazar.md", "চট্টগ্রাম শহর থেকে ১৫২")], False, X(absence=["152"])),
    ("gb-059", "en", STD, D, "What is the most reliable source on Lalon's thought, and how many songs does it consist of?",
     "The songs he composed himself: 288 of them.",
     [("bn/lalon.md", "২৮৮টি গান")], False, X(absence=["288"])),
    ("gb-060", "en", STD, D, "Who was the first female student of the University of Dhaka, and in which department and year did she take her MA?",
     "Leela Nag, in the English department, MA in 1923.",
     [("bn/university-of-dhaka.md", "প্রথম ছাত্রী লীলা নাগ")], False, X(absence=["Leela", "Lila"])),
    ("gb-061", "en", STD, D, "In which year did exports finally stop completely, after falling to 8.5 lakh taka in 1807?",
     "In 1817.",
     [("bn/jamdani.md", "১৮১৭ সালে রপ্তানি")], False, X(absence=["1817", "1807"])),
    ("gb-062", "en", STD, D, "Which poet from a village in Rajshahi composed the verse narrative Yogir Punthi in 1705?",
     "Shukur Mahmud, of Sindurikusumi village.",
     [("bn/rajshahi.md", "যোগীর পুথি")], False, X(absence=["Shukur", "Sukur", "Jogir", "Yogir"])),
    ("gb-063", "en", STD, D, "Roughly how many awards has Muhammad Yunus received in total?",
     "About 145, national and international.",
     [("bn/muhammad-yunus.md", "প্রায় ১৪৫টি পুরস্কার")], False, X(absence=["145"])),
    # Bangla question over a fact found only in the English article (absence: Bangla terms).
    ("gb-064", "bn", COL, D, "ভাই, ইলিশ মাছের কত ভাগ নাকি বাংলাদেশ থেকেই ধরা হয়, জানো কিছু?",
     "প্রায় ৯৭ শতাংশ।",
     [("en/ilish.md", "97% of the total hilsa catch")], False, X(absence=["৯৭", "97"])),
    ("gb-065", "bn", STD, D, "মূল শহীদ মিনারের ভিত কত ফুট মাপের ছিল?", "১০.৫ ফুট (৩.২ মিটার)।",
     [("en/shaheed-minar.md", "10.5 feet")], False, X(absence=["১০.৫", "10.5", "সাড়ে দশ", "সাড়ে ১০"])),
    ("gb-066", "bn", STD, D, "ভোলা ঘূর্ণিঝড় স্থলভাগে আঘাত হানার সময় জলোচ্ছ্বাস কত উঁচু ছিল?", "১০ মিটার (৩৩ ফুট)।",
     [("en/bhola-cyclone.md", "10-metre")], False, X(absence=["১০ মিটার", "১০-মিটার", "10 m", "৩৩ ফুট"])),
    ("gb-067", "bn", COL, D, "বাঘের বাচ্চা পেটে থাকে কয় দিন, বলো তো?", "১০৪ থেকে ১০৬ দিন।",
     [("en/bengal-tiger.md", "gestation period of 104")], False, X(absence=["১০৪", "104"])),
    ("gb-068", "bn", STD, D, "১৯৭২ থেকে ২০১৪ সালের মধ্যে যমুনা ও পদ্মার মিলনস্থল প্রায় কতটা সরে গেছে?",
     "দক্ষিণ-পূর্ব দিকে চৌদ্দ কিলোমিটারের বেশি।",
     [("en/jamuna-river.md", "fourteen kilometres")], False, X(absence=["১৪ কিলো", "১৪ কি", "চৌদ্দ", "14 k", "fourteen"])),
    ("gb-069", "bn", STD, D, "আনুমানিক কতজন মানুষ বাংলা লিপি ব্যবহার করেন?",
     "আনুমানিক ৩০ কোটি মানুষ।",
     [("en/bengali-alphabet.md", "300 million")], False, X(absence=["৩০ কোটি", "৩০০ মিলিয়ন", "300"], attr=["ব্যবহারকারী", "ব্যবহার করেন"])),
    ("gb-070", "bn", STD, D, "১৯০৬ সালে কংগ্রেসের কলকাতা অধিবেশনে বঙ্গভঙ্গের নিন্দা করে কে প্রস্তাব এনেছিলেন, এবং তিনি নবাব সলিমুল্লাহর কী হতেন?",
     "খাজা আতিকুল্লাহ; তিনি নবাব সলিমুল্লাহর সৎ ভাই।",
     [("en/partition-of-bengal-1905.md", "Khwaja Atiqullah")], False, X(absence=["আতিকুল্লাহ", "আতিকউল্লাহ", "আতিকুল্লা", "Atiqullah"])),
    ("gb-071", "bn", DIA, D, "গ্রামীণ ব্যাংকের ১৯৯৫ সালের পর থেইক্যা কত ভাগ ঋণ সুদের আয় আর জমার টেহা দিয়া চলে, কন তো?",
     "৯০ শতাংশ।",
     [("en/grameen-bank.md", "90% of Grameen")], True, X(absence=["৯০ শতাংশ", "৯০%", "90%", "৯০ ভাগ"])),
    # Genuine condition / exception items.
    ("gb-072", "en", STD, C, "How often are Jatiya Sangsad elections held, and when does an election come earlier?",
     "Every five years, unless the president dissolves the Sangsad earlier.",
     [("en/jatiya-sangsad.md", "Elections to the body are held every five years")], False, X()),
    ("gb-073", "en", STD, C, "Which membership requirement applies to the prime minister and the ministers in Bangladesh?",
     "The prime minister must be a member of parliament, and so must at least 90% of the ministers.",
     [("en/jatiya-sangsad.md", "The prime minister must be a member of parliament")], False, X()),
    ("gb-074", "en", STD, C, "In what circumstances do Bengal tigers often turn man-eater?",
     "When injured, old or weak, or when their regular prey becomes scarce.",
     [("en/bengal-tiger.md", "If injured, old or weak")], False, X()),
    ("gb-075", "bn", STD, C, "বছরের কোন দিনটি ছাড়া শহীদ মিনার অবহেলিত অবস্থায় পড়ে থাকে?",
     "২১ ফেব্রুয়ারি ছাড়া বছরের বাকি সময় অবহেলিত থাকে।",
     [("bn/shaheed-minar.md", "২১ ফেব্রুয়ারি ব্যতীত")], False, X()),
    ("gb-076", "bn", STD, C, "জামদানি শাড়ি সাধারণত কেমন রঙের হয়, আর এর ব্যতিক্রম কী?",
     "সাধারণত হালকা রঙের; তবে এখন বিভিন্ন রঙের জামদানি শাড়িও পাওয়া যায়।",
     [("bn/jamdani.md", "জামদানি শাড়ি সাধারণত হালকা রঙের")], False, X()),
    ("gb-077", "en", STD, C, "On what terms did the interim government lift its ban on ilish exports in September 2024?",
     "Only partially: to allow 3,000 tonnes of fish to be exported for Durga Puja.",
     [("en/ilish.md", "partially lifted on 21 September 2024")], False, X()),
    # Multi-passage items.
    ("gb-078", "en", STD, M, "When did the Constituent Assembly approve Bangladesh's constitution, and where has parliament sat since 1981?",
     "It approved the constitution on 4 November 1972; since 1981 the sessions are held in Jatiya Sangsad Bhaban in Sher-e-Bangla Nagar, Dhaka.",
     [("en/jatiya-sangsad.md", "approved the constitution on 4 November 1972"),
      ("en/jatiya-sangsad.md", "Since 1981, Jatiya Sangsad Bhaban")], False, X()),
    ("gb-079", "en", STD, M, "What share of the hilsa catch comes from Bangladesh, and how many people are directly involved in catching the fish?",
     "An estimated 97% of the catch; about 450,000 people are directly involved.",
     [("en/ilish.md", "97% of the total hilsa catch"),
      ("en/ilish.md", "450,000 people are directly")], False, X()),
    # Direct items from topics that had no question yet.
    ("gb-080", "en", STD, D, "Which eighteenth-century naturalist coined the tiger's original scientific name?",
     "Carl Linnaeus, in 1758.",
     [("en/bengal-tiger.md", "Carl Linnaeus in 1758")], False, X()),
    ("gb-081", "en", STD, D, "What was the estimated total cost of the damage from the Bhola cyclone, in US dollars of the time?",
     "US$86.4 million.",
     [("en/bhola-cyclone.md", "US$86.4 million")], False, X()),
    ("gb-082", "en", STD, D, "Who headed the committee set up in 1972 to renovate the Shaheed Minar?",
     "The then president, Abu Sayeed Chowdhury.",
     [("en/shaheed-minar.md", "headed by the then president Abu Sayeed Chowdhury")], False, X()),
    ("gb-083", "en", STD, D, "How many people lived in the undivided province of Bengal before 1905, and what rank did it hold in British India?",
     "78.5 million; it was British India's largest province.",
     [("en/partition-of-bengal-1905.md", "population of 78.5 million")], False, X()),
    ("gb-084", "en", STD, D, "Until which year was there no direct road link across the Jamuna between Dhaka and Rajshahi Division?",
     "1996.",
     [("en/jamuna-river.md", "barrier in establishing a direct road link")], False, X()),
    ("gb-085", "en", STD, D, "Who took over as chairman of Grameen Bank in 2024?",
     "Professor Abdul Hannan Chowdhury.",
     [("en/grameen-bank.md", "Abdul Hannan Chowdhury was appointed")], False, X()),
    ("gb-086", "en", STD, D, "Into how many wards and mahallas is the city of Cox's Bazar divided?",
     "27 wards and 58 mahallas.",
     [("en/coxs-bazar.md", "58 mahallas and 27 wards")], False, X()),
    ("gb-087", "bn", STD, D, "ঢাকা বিশ্ববিদ্যালয়ের ক্যাম্পাসের আয়তন কত?", "প্রায় ২৫৪.০৮ একর।",
     [("bn/university-of-dhaka.md", "২৫৪.০৮ একর")], False, X()),
    ("gb-088", "bn", STD, D, "বঙ্গভঙ্গ রদের পর বাঙালি মুসলমানদের সান্ত্বনা দিতে ব্রিটিশরা কোন প্রতিষ্ঠান গড়ে, এবং কত সালে?",
     "১৯২১ সালে ঢাকা বিশ্ববিদ্যালয়।",
     [("bn/partition-of-bengal-1905.md", "১৯২১ সালে ঢাকা বিশ্ববিদ্যালয় প্র")], False, X()),
    ("gb-089", "bn", STD, D, "বৈশাখে চট্টগ্রামে কুস্তির সবচেয়ে বড় আসর কোথায় বসে?", "১২ বৈশাখ, চট্টগ্রামের লালদিঘী ময়দানে (জব্বারের বলি খেলা)।",
     [("bn/pohela-boishakh.md", "জব্বারের বলি খেলা")], False, X()),
    ("gb-090", "bn", STD, D, "রাজশাহীর হাইটেক পার্ক কত জমির ওপর গড়ে উঠেছে?", "প্রায় ৩১ একর জমির ওপর, পদ্মা নদীর তীরে।",
     [("bn/rajshahi.md", "হাইটেক পার্ক অবস্থিত")], False, X()),
    # Added in the second refreeze (review of #173): replacements for dropped cross-language items.
    ("gb-098", "en", STD, D, "How many seats for visitors are there in the Jatiya Sangsad building?",
     "430.",
     [("bn/jatiya-sangsad.md", "দর্শক আসন সংখ্যা ৪৩০")], False, X(absence=["430"], attr=["visitor", "gallery"])),
    ("gb-099", "en", STD, D, "On what date was the Sundarbans recognised as a Ramsar site?",
     "On 21 May 1992.",
     [("bn/sundarbans.md", "রামসার")], False, X(absence=["21 May", "1992"], attr=["Ramsar site", "wetland of international"])),
]
# fmt: on
ANSWERABLE += NEW

# Blind rewrites (ADR-0043 section 2): the question was reworded from the old question and the
# answer only, without re-reading the evidence sentence. id -> (new question, new answer or None).
PARAPHRASES: dict[str, tuple[str, str | None]] = {
    "gb-001": ("On what date did the Padma Bridge open to traffic?", None),
    "gb-004": (
        "On which date did the Pakistani forces in the east lay down their arms at Dhaka?",
        None,
    ),
    "gb-005": ("In which year did Tagore receive the Nobel Prize in Literature?", None),
    "gb-006": ("On what date was Bangladesh's founding president killed, and where?", None),
    "gb-007": (
        "How did the West Pakistani leadership respond in March 1971 to the election result in the east?",
        None,
    ),
    "gb-010": (
        "What is the estimated number of tigers in the mangrove forest shared by Bangladesh and India?",
        None,
    ),
    "gb-012": (
        "Which Mughal governor gave Dhaka a new name in honour of the emperor, and what was the name?",
        None,
    ),
    "gb-021": ("পদ্মা নদীর উত্তর পাড়ে বাংলাদেশের কোন বড় শহরটি গড়ে উঠেছে?", None),
    "gb-023": ("ব্রহ্মপুত্র নদের সঙ্গে যমুনা নদীর সম্পর্ক কী?", "যমুনা ব্রহ্মপুত্র নদের প্রধান শাখা।"),
    "gb-026": ("বুড়িগঙ্গার কোন পাড়ে ঢাকা শহর গড়ে উঠেছে?", None),
    "gb-027": ("স্বাধীনতা যুদ্ধ কতদিন চলে এবং কীভাবে তার অবসান হয়?", None),
    "gb-028": ("বাংলাদেশ কোন বছর সংসদীয় গণতন্ত্রে ফিরে আসে?", None),
    "gb-029": ("বাংলাদেশ কাজী নজরুল ইসলামকে কোন রাষ্ট্রীয় পরিচয়ে স্বীকৃতি দেয়?", None),
    "gb-033": ("২০০৪ সালের হিসাবে সুন্দরবনে বাঘের সংখ্যা কত অনুমান করা হয়েছিল?", None),
    "gb-052": ("কাজী নজরুল ইসলাম কোন উপাধিতে খ্যাত?", None),
    "gb-053": ("বঙ্গবন্ধু শেখ মুজিবুর রহমানের জন্মতারিখ কত?", None),
    "gb-055": ("গোয়ালন্দে এসে পদ্মা কোন নদীর সঙ্গে মিশে গেছে?", None),
    "gb-056": ("চট্টগ্রাম বন্দর থেকে বিদেশে কী কী পণ্য পাঠানো হয়?", None),
    "gb-057": ("ক্ষমতা না ছাড়ার সময়ে ভুট্টো পেছনে কী প্রস্তুতি নিচ্ছিলেন?", None),
}
# Types corrected after review: these were sequence questions, not conditions or exceptions.
TYPE_FIXES = {"gb-007": "direct", "gb-011": "direct", "gb-057": "direct"}

# (id, lang, register, question, [absent terms: English and Bangla], native_review, topic)
# A near-miss has a `topic` slug: the English and the Bangla article of that topic exist and
# contain `topic_terms`, while the asked-for fact is absent from the whole corpus.
UNANSWERABLE = [
    (
        "gb-042",
        "en",
        STD,
        "How tall is the Burj Khalifa?",
        ["Burj Khalifa", "বুর্জ খলিফা"],
        False,
        None,
    ),
    ("gb-043", "bn", STD, "বিটকয়েন কে আবিষ্কার করেছেন?", ["Bitcoin", "বিটকয়েন"], False, None),
    ("gb-044", "en", STD, "Who painted the Mona Lisa?", ["Mona Lisa", "মোনালিসা"], False, None),
    ("gb-045", "bn", STD, "আইফেল টাওয়ার কোথায় অবস্থিত?", ["Eiffel", "আইফেল"], False, None),
    (
        "gb-046",
        "en",
        STD,
        "What is the length of the Padma Bridge in kilometres?",
        ["6.15", "৬.১৫"],
        False,
        ("padma-river", ["Padma Bridge", "পদ্মা নদী"]),
    ),
    (
        "gb-047",
        "en",
        STD,
        "Which company built the main bridge structure of the Padma Bridge?",
        ["China Major Bridge", "চায়না মেজর ব্রিজ"],
        False,
        ("padma-river", ["Padma Bridge", "পদ্মা নদী"]),
    ),
    ("gb-048", "en", STD, "Who is the chief executive of Tesla?", ["Tesla", "টেসলা"], False, None),
    ("gb-049", "bn", COL, "ভাই, ইউটিউব কবে চালু হইছিল জানো?", ["YouTube", "ইউটিউব"], False, None),
    ("gb-050", "bn", STD, "তাজমহল নির্মাণ শুরু হয়েছিল কোন সালে?", ["Taj Mahal", "তাজমহল"], False, None),
    (
        "gb-051",
        "en",
        STD,
        "Who composed the national anthem of Pakistan?",
        ["Jalandhari", "জালন্ধরী"],
        False,
        None,
    ),
    # Near misses: the topic is in the corpus (both languages), the fact is not.
    (
        "gb-091",
        "en",
        STD,
        "How many rooms does the Seagull Hotel in Cox's Bazar have?",
        ["Seagull", "সী গাল", "সিগাল"],
        False,
        ("coxs-bazar", ["hotel", "হোটেল"]),
    ),
    (
        "gb-092",
        "bn",
        STD,
        "বাংলা বাঘের কামড়ের শক্তি কত পিএসআই?",
        ["bite force", "কামড়ের শক্তি", "কামড়ের জোর"],
        False,
        ("bengal-tiger", ["tiger", "বাঘ"]),
    ),
    (
        "gb-093",
        "en",
        STD,
        "Who was the architect of Curzon Hall at the University of Dhaka?",
        ["Chisholm", "চিশলম", "চিসোলম", "চিশোলম"],
        False,
        ("university-of-dhaka", ["Curzon Hall", "কার্জন হল"]),
    ),
    (
        "gb-094",
        "bn",
        STD,
        "কক্সবাজারের ইনানী সমুদ্র সৈকত কত কিলোমিটার দীর্ঘ?",
        ["Inani", "ইনানী"],
        False,
        ("coxs-bazar", ["beach", "সৈকত"]),
    ),
    (
        "gb-095",
        "bn",
        STD,
        "বাংলা হরফের প্রথম ছাপার টাইপ কে তৈরি করেছিলেন?",
        ["Wilkins", "উইলকিন্স", "Halhed", "হ্যালহেড"],
        False,
        ("bengali-alphabet", ["script", "লিপি"]),
    ),
    (
        "gb-096",
        "en",
        STD,
        "How many jamdani looms operate in Rupganj?",
        ["Rupganj", "রূপগঞ্জ"],
        False,
        ("jamdani", ["loom", "তাঁত"]),
    ),
    (
        "gb-097",
        "bn",
        STD,
        "বাংলাদেশে ইলিশ উৎসব কবে অনুষ্ঠিত হয়?",
        ["Hilsa Festival", "ইলিশ উৎসব"],
        False,
        ("ilish", ["hilsa", "ইলিশ"]),
    ),
]


def _row(rid, lang, reg, typ, q, a, evs, native, extra=None, absent=None, topic=None):
    extra = extra or {}
    typ = TYPE_FIXES.get(rid, typ)
    para = bool(extra.get("para"))
    if rid in PARAPHRASES:
        q, new_a = PARAPHRASES[rid]
        a = new_a or a
        para = True
    cands = [ev(d, k) for d, k in evs]
    cross = any(c["doc"].split("/")[0] != lang for c in cands) if cands else False
    row = {
        "id": rid, "question": q, "type": typ, "paraphrased": para, "answerable": typ != "unanswerable",
        "reference_answer": a, "evidence": cands, "language": lang, "register": reg,
        "source_file": sorted({c["doc"] for c in cands}), "cross_language": cross,
        "needs_native_review": native, "drafted_by": "agent", "edited": False,
    }  # fmt: skip
    if extra.get("absence"):
        row["absent_in_question_lang"] = extra["absence"]
    if extra.get("attr"):
        row["absent_attr_terms"] = extra["attr"]
    if absent:
        row["absent_terms"] = absent
    if topic:
        row["topic"], row["topic_terms"] = topic
    return row


def main() -> None:
    rows = [_row(*a) for a in ANSWERABLE]
    rows += [
        _row(i, lg, rg, "unanswerable", q, "", [], nr, absent=t, topic=tp)
        for i, lg, rg, q, t, nr, tp in UNANSWERABLE
    ]
    OUT.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8"
    )
    print(f"wrote {len(rows)} candidates to {OUT}")


if __name__ == "__main__":
    main()
