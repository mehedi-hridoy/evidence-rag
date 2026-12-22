"""#143 smoke: a Bangla query ranks its own passage above distractors (real pinned e5)."""

import asyncio

import numpy as np
import pytest

from evidencerag.adapters.embedders.e5 import E5Embedder

PASSAGES = {
    "padma": "পদ্মা সেতু বাংলাদেশের মুন্সিগঞ্জ ও শরীয়তপুর জেলাকে যুক্ত করেছে। সেতুটি ২০২২ সালে খুলে দেওয়া হয়।",
    "sundarban": "সুন্দরবন বিশ্বের বৃহত্তম ম্যানগ্রোভ বন। এই বনে রয়েল বেঙ্গল টাইগার দেখা যায়।",
    "rice": "বাংলাদেশের প্রধান খাদ্যশস্য ধান। আউশ, আমন ও বোরো তিন মৌসুমে ধান চাষ হয়।",
    "language": "১৯৫২ সালের ২১ ফেব্রুয়ারি ভাষার দাবিতে ঢাকায় মিছিলে গুলি চালানো হয়।",
    "tagore": "রবীন্দ্রনাথ ঠাকুর ১৯১৩ সালে সাহিত্যে নোবেল পুরস্কার পান।",
}
QUERIES = {
    "padma": "পদ্মা সেতু কোন দুই জেলাকে যুক্ত করেছে?",
    "sundarban": "সুন্দরবনে কোন বাঘ দেখা যায়?",
    "rice": "বাংলাদেশে কোন তিন মৌসুমে ধান চাষ হয়?",
    "language": "ভাষা আন্দোলনে কত সালে গুলি চালানো হয়?",
    "tagore": "কে সাহিত্যে নোবেল পুরস্কার পেয়েছিলেন?",
}


@pytest.mark.model
def test_bangla_query_ranks_its_own_passage_first() -> None:
    e = E5Embedder()
    keys = list(PASSAGES)
    p = np.stack(asyncio.run(e.embed("passage", [PASSAGES[k] for k in keys])))
    q = np.stack(asyncio.run(e.embed("query", [QUERIES[k] for k in keys])))
    p /= np.linalg.norm(p, axis=1, keepdims=True)
    q /= np.linalg.norm(q, axis=1, keepdims=True)
    sims = q @ p.T
    assert [keys[i] for i in sims.argmax(axis=1)] == keys
