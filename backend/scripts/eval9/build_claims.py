"""Build ``claims.csv`` (EVAL-9, #145): ~50 hand-labelled Bangla and cross-language claims.

    python scripts/eval9/build_claims.py --questions <bakeoff questions.jsonl> [--out claims.csv]

Contexts are the gold passages of the bake-off set (``scripts/bakeoff/questions.jsonl``, #137),
copied verbatim by question id; the claims and labels below were written and labelled by an agent
(the user delegated labelling), so every row carries ``labeler=agent-labelled``. ``gold`` is
``supported`` (the context entails the claim) or ``unsupported`` (it does not: a contradiction,
a detail the passage never states, or a claim about another passage).

``kind``: ``bn-bn`` Bangla claim over Bangla context, ``en-bn`` English claim over Bangla context,
``bn-en`` Bangla claim over English context.
"""

import argparse
import csv
import json
from pathlib import Path

S, U = "supported", "unsupported"

# (kind, context question id, claim, gold)
ROWS: list[tuple[str, str, str, str]] = [
    # --- bn-bn, supported
    ("bn-bn", "bn-01", "পদ্মা সেতু ২০২২ সালের ২৫ জুন যান চলাচলের জন্য খুলে দেওয়া হয়।", S),
    ("bn-bn", "bn-01", "পদ্মা সেতু মুন্সিগঞ্জ ও শরীয়তপুর জেলাকে যুক্ত করেছে।", S),
    ("bn-bn", "bn-01", "পদ্মা সেতুর দৈর্ঘ্য ৬.১৫ কিলোমিটার।", S),
    ("bn-bn", "bn-02", "সুন্দরবনে রয়েল বেঙ্গল টাইগার দেখা যায়।", S),
    ("bn-bn", "bn-02", "১৯৯৭ সালে সুন্দরবন ইউনেস্কোর বিশ্ব ঐতিহ্যের তালিকায় স্থান পায়।", S),
    ("bn-bn", "bn-03", "ইউনেস্কো ১৯৯৯ সালে ২১ ফেব্রুয়ারিকে আন্তর্জাতিক মাতৃভাষা দিবস ঘোষণা করে।", S),
    ("bn-bn", "bn-03", "১৯৫২ সালের ২১ ফেব্রুয়ারি ঢাকায় মিছিলে পুলিশ গুলি চালায়।", S),
    ("bn-bn", "bn-04", "রবীন্দ্রনাথ ঠাকুর ১৯১৩ সালে সাহিত্যে নোবেল পুরস্কার পান।", S),
    ("bn-bn", "bn-04", "রবীন্দ্রনাথ ঠাকুর এশিয়ার প্রথম নোবেল বিজয়ী।", S),
    ("bn-bn", "bn-05", "কাজী নজরুল ইসলাম বাংলাদেশের জাতীয় কবি।", S),
    ("bn-bn", "bn-05", "নজরুল ইসলামের বিখ্যাত কবিতা 'বিদ্রোহী'।", S),
    ("bn-bn", "bn-06", "বাংলাদেশ ১৯৭১ সালের ২৬ মার্চ স্বাধীনতা ঘোষণা করে।", S),
    ("bn-bn", "bn-06", "১৬ ডিসেম্বর ১৯৭১ পাকিস্তানি বাহিনী ঢাকায় আত্মসমর্পণ করে।", S),
    ("bn-bn", "bn-07", "বাংলাদেশে আউশ, আমন ও বোরো এই তিনটি প্রধান মৌসুমে ধান চাষ হয়।", S),
    ("bn-bn", "bn-08", "জাতীয় সংসদ ভবনের নকশা করেছেন মার্কিন স্থপতি লুই কান।", S),
    ("bn-bn", "bn-09", "চট্টগ্রাম বন্দর কর্ণফুলী নদীর তীরে অবস্থিত।", S),
    ("bn-bn", "bn-11", "কক্সবাজারের সমুদ্র সৈকত প্রায় ১২০ কিলোমিটার দীর্ঘ।", S),
    ("bn-bn", "bn-12", "ঢাকা শহরটি বুড়িগঙ্গা নদীর তীরে অবস্থিত।", S),
    ("bn-bn", "bn-13", "বাংলাদেশের জাতীয় পাখি দোয়েল।", S),
    ("bn-bn", "bn-13", "ইলিশ বাংলাদেশের জাতীয় মাছ।", S),
    # --- bn-bn, unsupported (contradicted or not stated)
    ("bn-bn", "bn-01", "পদ্মা সেতু ২০২০ সালের ২৫ জুন যান চলাচলের জন্য খুলে দেওয়া হয়।", U),
    ("bn-bn", "bn-01", "পদ্মা সেতু যমুনা নদীর ওপর নির্মিত।", U),
    ("bn-bn", "bn-01", "পদ্মা সেতুর নির্মাণে মোট ৩০ হাজার কোটি টাকা ব্যয় হয়েছে।", U),
    ("bn-bn", "bn-02", "সুন্দরবন সম্পূর্ণভাবে বাংলাদেশের ভেতরে অবস্থিত।", U),
    ("bn-bn", "bn-03", "ইউনেস্কো ১৯৫২ সালে আন্তর্জাতিক মাতৃভাষা দিবস ঘোষণা করে।", U),
    ("bn-bn", "bn-04", "রবীন্দ্রনাথ ঠাকুর ১৯২১ সালে নোবেল পুরস্কার পান।", U),
    ("bn-bn", "bn-04", "রবীন্দ্রনাথ ঠাকুর ঢাকায় জন্মগ্রহণ করেন।", U),
    ("bn-bn", "bn-05", "নজরুল ইসলাম ১৯৫০ সালে ঢাকায় জন্মগ্রহণ করেন।", U),
    ("bn-bn", "bn-06", "বাংলাদেশ ১৯৭২ সালের ২৬ মার্চ স্বাধীনতা ঘোষণা করে।", U),
    ("bn-bn", "bn-07", "বোরো ধান সাধারণত বর্ষাকালে বপন করা হয়।", U),
    ("bn-bn", "bn-08", "জাতীয় সংসদ ভবনের নকশা করেছেন একজন ব্রিটিশ স্থপতি।", U),
    ("bn-bn", "bn-09", "চট্টগ্রাম বন্দর মেঘনা নদীর তীরে অবস্থিত।", U),
    ("bn-bn", "bn-11", "কক্সবাজারের সমুদ্র সৈকত প্রায় ২০ কিলোমিটার দীর্ঘ।", U),
    ("bn-bn", "bn-12", "ঢাকাকে বাংলার রাজধানী ঘোষণা করেন ইংরেজ গভর্নর।", U),
    ("bn-bn", "bn-13", "কাঁঠাল বাংলাদেশের জাতীয় ফুল।", U),
    # --- en-bn: English claim over Bangla context
    ("en-bn", "bn-01", "The Padma Bridge was opened to traffic on 25 June 2022.", S),
    ("en-bn", "bn-01", "The Padma Bridge is 6.15 kilometres long.", S),
    ("en-bn", "bn-01", "The Padma Bridge is built over the Jamuna river.", U),
    ("en-bn", "bn-03", "UNESCO declared International Mother Language Day in 1999.", S),
    ("en-bn", "bn-03", "UNESCO declared International Mother Language Day in 1952.", U),
    ("en-bn", "bn-04", "Rabindranath Tagore won the Nobel Prize in Literature in 1913.", S),
    ("en-bn", "bn-04", "Rabindranath Tagore was born in Dhaka.", U),
    (
        "en-bn",
        "bn-08",
        "The National Parliament House was designed by the American architect Louis Kahn.",
        S,
    ),
    ("en-bn", "bn-08", "The National Parliament House was designed by a Bangladeshi architect.", U),
    ("en-bn", "bn-09", "The port of Chittagong is on the bank of the Karnaphuli river.", S),
    ("en-bn", "bn-09", "The port of Chittagong stands on the Meghna river.", U),
    ("en-bn", "bn-13", "The national bird of Bangladesh is the doel (magpie-robin).", S),
    ("en-bn", "bn-13", "The national fruit of Bangladesh is the mango.", U),
    # --- bn-en: Bangla claim over English context
    ("bn-en", "bn-19", "ফাংশন যে মানটি পায় সেটি একটি পাইথন int, স্ট্রিং নয়।", S),
    ("bn-en", "bn-19", "ফাংশন যে মানটি পায় সেটি একটি পাইথন স্ট্রিং।", U),
    ("bn-en", "bn-20", "/users/{user_id} পথটি /users/me-ও মিলিয়ে নেয়।", S),
    ("bn-en", "bn-20", "/users/{user_id} পথটি কখনোই /users/me-এর সঙ্গে মেলে না।", U),
    ("bn-en", "bn-20", 'এই কারণে user_id-এর মান হিসেবে "me" পাওয়া যেতে পারে।', S),
]


def build(questions: Path) -> list[dict[str, str]]:
    gold: dict[str, str] = {}
    for line in questions.read_text(encoding="utf-8").splitlines():
        item = json.loads(line)
        passages = [c["text"] for c in item["contexts"] if c["gold"]]
        if passages:
            gold[item["id"]] = passages[0]
    out = []
    for i, (kind, qid, claim, label) in enumerate(ROWS, 1):
        out.append(
            {
                "id": f"e9-{i:02d}",
                "kind": kind,
                "claim": claim,
                "context": gold[qid],
                "gold": label,
                "labeler": "agent-labelled",
                "source": qid,
            }
        )
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--questions", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=Path(__file__).with_name("claims.csv"))
    args = ap.parse_args()
    rows = build(args.questions)
    with args.out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {len(rows)} rows to {args.out}")


if __name__ == "__main__":
    main()
