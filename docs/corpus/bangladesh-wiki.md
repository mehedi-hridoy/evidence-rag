# Corpus B: Bangladesh topics in English and Bangla (Wikipedia)

Thirty topics on Bangladesh (geography, history, language movement, people, culture), each as an English and a Bangla Wikipedia article at a pinned revision: 60 documents. The topics overlap, so cross-language questions make sense (PRD §13, ING-7). The pin keeps golden set B reproducible (EVAL-4).

| Field | Value |
|---|---|
| Source | English and Bangla Wikipedia, via the MediaWiki API (`action=parse&oldid=<revid>`) |
| Licence | CC BY-SA 4.0 (https://creativecommons.org/licenses/by-sa/4.0/); article text by the Wikipedia contributors, see each page's history |
| Fetched | 2026-12-19, with User-Agent `evidencerag-corpus-fetch/1.0`, one request at a time with a pause |
| Files | 60 (30 `en/`, 30 `bn/`), Unicode text only, NFC |
| Total size | 2,882,812 bytes (about 2.75 MiB): `en/` 896,885, `bn/` 1,985,927 bytes |
| Pins | `docs/corpus/bangladesh-wiki-pins.tsv` (slug, language, title, revision id) |
| Manifest | `docs/corpus/bangladesh-wiki-manifest.tsv` (path, size, SHA-256; sorted by path) |
| Tooling | `scripts/corpus_b.py` (stdlib only) |

The files are committed (unlike corpus A) because the HTML-to-Markdown conversion is part of what the golden quotes are checked against. The English and Bangla file of a topic share a name (`en/dhaka.md`, `bn/dhaka.md`). The two articles are independent texts, not translations, and they sometimes disagree (for example the Padma length: 356 km in English, 341 km in Bangla); the golden set avoids questions where they conflict.

## Conversion

Headings become `##`/`###`/`####`, paragraphs and list items are kept as text, and links, citations, infoboxes, tables, images, navboxes and everything from the first "References / See also / External links" style heading onward (English and Bangla headings) are dropped. Text is NFC. Some artefacts remain, for instance an empty `()` where a pronunciation span was removed and the occasional missing space. The converter is deterministic: the same pins give the same bytes, and the manifest checks it.

## Fetch and verify

From the repo root:

```
python3 scripts/corpus_b.py fetch      # download the pinned revisions into corpus/bangladesh-wiki/ (skips existing files; --force refetches)
python3 scripts/corpus_b.py verify     # check the files against the manifest, no network
python3 scripts/corpus_b.py pin        # re-resolve the topics to the latest revisions (only when changing the pin; then run fetch --force and manifest)
python3 scripts/corpus_b.py manifest   # regenerate the manifest
```

Every file is also checked in `backend/tests/unit/test_golden_b.py`: it parses with the real Markdown parser (which rejects legacy Bijoy text), is NFC, and matches the manifest.

## Attribution

Each article is CC BY-SA 4.0. Title, revision and permanent link:

| File | Title | Revision | Permanent link |
|---|---|---|---|
| `en/bangladesh.md` | Bangladesh | 1392239339 | <https://en.wikipedia.org/w/index.php?title=Bangladesh&oldid=1392239339> |
| `bn/bangladesh.md` | বাংলাদেশ | 9339619 | <https://bn.wikipedia.org/w/index.php?title=%E0%A6%AC%E0%A6%BE%E0%A6%82%E0%A6%B2%E0%A6%BE%E0%A6%A6%E0%A7%87%E0%A6%B6&oldid=9339619> |
| `en/dhaka.md` | Dhaka | 1392228701 | <https://en.wikipedia.org/w/index.php?title=Dhaka&oldid=1392228701> |
| `bn/dhaka.md` | ঢাকা | 9282328 | <https://bn.wikipedia.org/w/index.php?title=%E0%A6%A2%E0%A6%BE%E0%A6%95%E0%A6%BE&oldid=9282328> |
| `en/chittagong.md` | Chittagong | 1391515482 | <https://en.wikipedia.org/w/index.php?title=Chittagong&oldid=1391515482> |
| `bn/chittagong.md` | চট্টগ্রাম | 9335436 | <https://bn.wikipedia.org/w/index.php?title=%E0%A6%9A%E0%A6%9F%E0%A7%8D%E0%A6%9F%E0%A6%97%E0%A7%8D%E0%A6%B0%E0%A6%BE%E0%A6%AE&oldid=9335436> |
| `en/sylhet.md` | Sylhet | 1392237768 | <https://en.wikipedia.org/w/index.php?title=Sylhet&oldid=1392237768> |
| `bn/sylhet.md` | সিলেট | 9181913 | <https://bn.wikipedia.org/w/index.php?title=%E0%A6%B8%E0%A6%BF%E0%A6%B2%E0%A7%87%E0%A6%9F&oldid=9181913> |
| `en/padma-river.md` | Padma River | 1390127137 | <https://en.wikipedia.org/w/index.php?title=Padma_River&oldid=1390127137> |
| `bn/padma-river.md` | পদ্মা নদী | 9228283 | <https://bn.wikipedia.org/w/index.php?title=%E0%A6%AA%E0%A6%A6%E0%A7%8D%E0%A6%AE%E0%A6%BE_%E0%A6%A8%E0%A6%A6%E0%A7%80&oldid=9228283> |
| `en/jamuna-river.md` | Jamuna River (Bangladesh) | 1386896767 | <https://en.wikipedia.org/w/index.php?title=Jamuna_River_%28Bangladesh%29&oldid=1386896767> |
| `bn/jamuna-river.md` | যমুনা নদী (বাংলাদেশ) | 9274885 | <https://bn.wikipedia.org/w/index.php?title=%E0%A6%AF%E0%A6%AE%E0%A7%81%E0%A6%A8%E0%A6%BE_%E0%A6%A8%E0%A6%A6%E0%A7%80_%28%E0%A6%AC%E0%A6%BE%E0%A6%82%E0%A6%B2%E0%A6%BE%E0%A6%A6%E0%A7%87%E0%A6%B6%29&oldid=9274885> |
| `en/sundarbans.md` | Sundarbans | 1391420331 | <https://en.wikipedia.org/w/index.php?title=Sundarbans&oldid=1391420331> |
| `bn/sundarbans.md` | সুন্দরবন | 9233919 | <https://bn.wikipedia.org/w/index.php?title=%E0%A6%B8%E0%A7%81%E0%A6%A8%E0%A7%8D%E0%A6%A6%E0%A6%B0%E0%A6%AC%E0%A6%A8&oldid=9233919> |
| `en/coxs-bazar.md` | Cox's Bazar | 1388676470 | <https://en.wikipedia.org/w/index.php?title=Cox%27s_Bazar&oldid=1388676470> |
| `bn/coxs-bazar.md` | কক্সবাজার | 9188615 | <https://bn.wikipedia.org/w/index.php?title=%E0%A6%95%E0%A6%95%E0%A7%8D%E0%A6%B8%E0%A6%AC%E0%A6%BE%E0%A6%9C%E0%A6%BE%E0%A6%B0&oldid=9188615> |
| `en/liberation-war.md` | Bangladesh Liberation War | 1391162534 | <https://en.wikipedia.org/w/index.php?title=Bangladesh_Liberation_War&oldid=1391162534> |
| `bn/liberation-war.md` | বাংলাদেশের স্বাধীনতা যুদ্ধ | 9331170 | <https://bn.wikipedia.org/w/index.php?title=%E0%A6%AC%E0%A6%BE%E0%A6%82%E0%A6%B2%E0%A6%BE%E0%A6%A6%E0%A7%87%E0%A6%B6%E0%A7%87%E0%A6%B0_%E0%A6%B8%E0%A7%8D%E0%A6%AC%E0%A6%BE%E0%A6%A7%E0%A7%80%E0%A6%A8%E0%A6%A4%E0%A6%BE_%E0%A6%AF%E0%A7%81%E0%A6%A6%E0%A7%8D%E0%A6%A7&oldid=9331170> |
| `en/language-movement.md` | Bengali language movement | 1390050477 | <https://en.wikipedia.org/w/index.php?title=Bengali_language_movement&oldid=1390050477> |
| `bn/language-movement.md` | বাংলা ভাষা আন্দোলন | 9292862 | <https://bn.wikipedia.org/w/index.php?title=%E0%A6%AC%E0%A6%BE%E0%A6%82%E0%A6%B2%E0%A6%BE_%E0%A6%AD%E0%A6%BE%E0%A6%B7%E0%A6%BE_%E0%A6%86%E0%A6%A8%E0%A7%8D%E0%A6%A6%E0%A7%8B%E0%A6%B2%E0%A6%A8&oldid=9292862> |
| `en/sheikh-mujibur-rahman.md` | Sheikh Mujibur Rahman | 1388632011 | <https://en.wikipedia.org/w/index.php?title=Sheikh_Mujibur_Rahman&oldid=1388632011> |
| `bn/sheikh-mujibur-rahman.md` | শেখ মুজিবুর রহমান | 9279150 | <https://bn.wikipedia.org/w/index.php?title=%E0%A6%B6%E0%A7%87%E0%A6%96_%E0%A6%AE%E0%A7%81%E0%A6%9C%E0%A6%BF%E0%A6%AC%E0%A7%81%E0%A6%B0_%E0%A6%B0%E0%A6%B9%E0%A6%AE%E0%A6%BE%E0%A6%A8&oldid=9279150> |
| `en/rabindranath-tagore.md` | Rabindranath Tagore | 1392323568 | <https://en.wikipedia.org/w/index.php?title=Rabindranath_Tagore&oldid=1392323568> |
| `bn/rabindranath-tagore.md` | রবীন্দ্রনাথ ঠাকুর | 9314752 | <https://bn.wikipedia.org/w/index.php?title=%E0%A6%B0%E0%A6%AC%E0%A7%80%E0%A6%A8%E0%A7%8D%E0%A6%A6%E0%A7%8D%E0%A6%B0%E0%A6%A8%E0%A6%BE%E0%A6%A5_%E0%A6%A0%E0%A6%BE%E0%A6%95%E0%A7%81%E0%A6%B0&oldid=9314752> |
| `en/kazi-nazrul-islam.md` | Kazi Nazrul Islam | 1391127077 | <https://en.wikipedia.org/w/index.php?title=Kazi_Nazrul_Islam&oldid=1391127077> |
| `bn/kazi-nazrul-islam.md` | কাজী নজরুল ইসলাম | 9322966 | <https://bn.wikipedia.org/w/index.php?title=%E0%A6%95%E0%A6%BE%E0%A6%9C%E0%A7%80_%E0%A6%A8%E0%A6%9C%E0%A6%B0%E0%A7%81%E0%A6%B2_%E0%A6%87%E0%A6%B8%E0%A6%B2%E0%A6%BE%E0%A6%AE&oldid=9322966> |
| `en/ilish.md` | Ilish | 1379260171 | <https://en.wikipedia.org/w/index.php?title=Ilish&oldid=1379260171> |
| `bn/ilish.md` | ইলিশ | 9243426 | <https://bn.wikipedia.org/w/index.php?title=%E0%A6%87%E0%A6%B2%E0%A6%BF%E0%A6%B6&oldid=9243426> |
| `en/pohela-boishakh.md` | Pohela Boishakh | 1386969287 | <https://en.wikipedia.org/w/index.php?title=Pohela_Boishakh&oldid=1386969287> |
| `bn/pohela-boishakh.md` | পহেলা বৈশাখ | 9222067 | <https://bn.wikipedia.org/w/index.php?title=%E0%A6%AA%E0%A6%B9%E0%A7%87%E0%A6%B2%E0%A6%BE_%E0%A6%AC%E0%A7%88%E0%A6%B6%E0%A6%BE%E0%A6%96&oldid=9222067> |
| `en/jamdani.md` | Jamdani | 1386041876 | <https://en.wikipedia.org/w/index.php?title=Jamdani&oldid=1386041876> |
| `bn/jamdani.md` | জামদানি | 9215267 | <https://bn.wikipedia.org/w/index.php?title=%E0%A6%9C%E0%A6%BE%E0%A6%AE%E0%A6%A6%E0%A6%BE%E0%A6%A8%E0%A6%BF&oldid=9215267> |
| `en/university-of-dhaka.md` | University of Dhaka | 1391468330 | <https://en.wikipedia.org/w/index.php?title=University_of_Dhaka&oldid=1391468330> |
| `bn/university-of-dhaka.md` | ঢাকা বিশ্ববিদ্যালয় | 9338807 | <https://bn.wikipedia.org/w/index.php?title=%E0%A6%A2%E0%A6%BE%E0%A6%95%E0%A6%BE_%E0%A6%AC%E0%A6%BF%E0%A6%B6%E0%A7%8D%E0%A6%AC%E0%A6%AC%E0%A6%BF%E0%A6%A6%E0%A7%8D%E0%A6%AF%E0%A6%BE%E0%A6%B2%E0%A6%AF%E0%A6%BC&oldid=9338807> |
| `en/grameen-bank.md` | Grameen Bank | 1390423325 | <https://en.wikipedia.org/w/index.php?title=Grameen_Bank&oldid=1390423325> |
| `bn/grameen-bank.md` | গ্রামীণ ব্যাংক | 8894535 | <https://bn.wikipedia.org/w/index.php?title=%E0%A6%97%E0%A7%8D%E0%A6%B0%E0%A6%BE%E0%A6%AE%E0%A7%80%E0%A6%A3_%E0%A6%AC%E0%A7%8D%E0%A6%AF%E0%A6%BE%E0%A6%82%E0%A6%95&oldid=8894535> |
| `en/muhammad-yunus.md` | Muhammad Yunus | 1390200137 | <https://en.wikipedia.org/w/index.php?title=Muhammad_Yunus&oldid=1390200137> |
| `bn/muhammad-yunus.md` | মুহাম্মদ ইউনূস | 9313659 | <https://bn.wikipedia.org/w/index.php?title=%E0%A6%AE%E0%A7%81%E0%A6%B9%E0%A6%BE%E0%A6%AE%E0%A7%8D%E0%A6%AE%E0%A6%A6_%E0%A6%87%E0%A6%89%E0%A6%A8%E0%A7%82%E0%A6%B8&oldid=9313659> |
| `en/jatiya-sangsad.md` | Jatiya Sangsad | 1388743456 | <https://en.wikipedia.org/w/index.php?title=Jatiya_Sangsad&oldid=1388743456> |
| `bn/jatiya-sangsad.md` | জাতীয় সংসদ | 9216728 | <https://bn.wikipedia.org/w/index.php?title=%E0%A6%9C%E0%A6%BE%E0%A6%A4%E0%A7%80%E0%A6%AF%E0%A6%BC_%E0%A6%B8%E0%A6%82%E0%A6%B8%E0%A6%A6&oldid=9216728> |
| `en/bengal-tiger.md` | Bengal tiger | 1391944856 | <https://en.wikipedia.org/w/index.php?title=Bengal_tiger&oldid=1391944856> |
| `bn/bengal-tiger.md` | বেঙ্গল টাইগার | 9197318 | <https://bn.wikipedia.org/w/index.php?title=%E0%A6%AC%E0%A7%87%E0%A6%99%E0%A7%8D%E0%A6%97%E0%A6%B2_%E0%A6%9F%E0%A6%BE%E0%A6%87%E0%A6%97%E0%A6%BE%E0%A6%B0&oldid=9197318> |
| `en/bengal-famine-1943.md` | Bengal famine of 1943 | 1389828543 | <https://en.wikipedia.org/w/index.php?title=Bengal_famine_of_1943&oldid=1389828543> |
| `bn/bengal-famine-1943.md` | পঞ্চাশের মন্বন্তর | 9100904 | <https://bn.wikipedia.org/w/index.php?title=%E0%A6%AA%E0%A6%9E%E0%A7%8D%E0%A6%9A%E0%A6%BE%E0%A6%B6%E0%A7%87%E0%A6%B0_%E0%A6%AE%E0%A6%A8%E0%A7%8D%E0%A6%AC%E0%A6%A8%E0%A7%8D%E0%A6%A4%E0%A6%B0&oldid=9100904> |
| `en/partition-of-bengal-1905.md` | Partition of Bengal (1905) | 1376646077 | <https://en.wikipedia.org/w/index.php?title=Partition_of_Bengal_%281905%29&oldid=1376646077> |
| `bn/partition-of-bengal-1905.md` | বঙ্গভঙ্গ (১৯০৫) | 9207665 | <https://bn.wikipedia.org/w/index.php?title=%E0%A6%AC%E0%A6%99%E0%A7%8D%E0%A6%97%E0%A6%AD%E0%A6%99%E0%A7%8D%E0%A6%97_%28%E0%A7%A7%E0%A7%AF%E0%A7%A6%E0%A7%AB%29&oldid=9207665> |
| `en/international-mother-language-day.md` | International Mother Language Day | 1391517256 | <https://en.wikipedia.org/w/index.php?title=International_Mother_Language_Day&oldid=1391517256> |
| `bn/international-mother-language-day.md` | আন্তর্জাতিক মাতৃভাষা দিবস | 8760828 | <https://bn.wikipedia.org/w/index.php?title=%E0%A6%86%E0%A6%A8%E0%A7%8D%E0%A6%A4%E0%A6%B0%E0%A7%8D%E0%A6%9C%E0%A6%BE%E0%A6%A4%E0%A6%BF%E0%A6%95_%E0%A6%AE%E0%A6%BE%E0%A6%A4%E0%A7%83%E0%A6%AD%E0%A6%BE%E0%A6%B7%E0%A6%BE_%E0%A6%A6%E0%A6%BF%E0%A6%AC%E0%A6%B8&oldid=8760828> |
| `en/bengali-alphabet.md` | Bengali alphabet | 1392216992 | <https://en.wikipedia.org/w/index.php?title=Bengali_alphabet&oldid=1392216992> |
| `bn/bengali-alphabet.md` | বাংলা লিপি | 9278898 | <https://bn.wikipedia.org/w/index.php?title=%E0%A6%AC%E0%A6%BE%E0%A6%82%E0%A6%B2%E0%A6%BE_%E0%A6%B2%E0%A6%BF%E0%A6%AA%E0%A6%BF&oldid=9278898> |
| `en/baul.md` | Baul | 1391763437 | <https://en.wikipedia.org/w/index.php?title=Baul&oldid=1391763437> |
| `bn/baul.md` | বাউল | 9224821 | <https://bn.wikipedia.org/w/index.php?title=%E0%A6%AC%E0%A6%BE%E0%A6%89%E0%A6%B2&oldid=9224821> |
| `en/shaheed-minar.md` | Shaheed Minar, Dhaka | 1356230814 | <https://en.wikipedia.org/w/index.php?title=Shaheed_Minar%2C_Dhaka&oldid=1356230814> |
| `bn/shaheed-minar.md` | কেন্দ্রীয় শহীদ মিনার | 8435153 | <https://bn.wikipedia.org/w/index.php?title=%E0%A6%95%E0%A7%87%E0%A6%A8%E0%A7%8D%E0%A6%A6%E0%A7%8D%E0%A6%B0%E0%A7%80%E0%A6%AF%E0%A6%BC_%E0%A6%B6%E0%A6%B9%E0%A7%80%E0%A6%A6_%E0%A6%AE%E0%A6%BF%E0%A6%A8%E0%A6%BE%E0%A6%B0&oldid=8435153> |
| `en/rajshahi.md` | Rajshahi | 1389326831 | <https://en.wikipedia.org/w/index.php?title=Rajshahi&oldid=1389326831> |
| `bn/rajshahi.md` | রাজশাহী | 9232177 | <https://bn.wikipedia.org/w/index.php?title=%E0%A6%B0%E0%A6%BE%E0%A6%9C%E0%A6%B6%E0%A6%BE%E0%A6%B9%E0%A7%80&oldid=9232177> |
| `en/lalon.md` | Lalon | 1387324120 | <https://en.wikipedia.org/w/index.php?title=Lalon&oldid=1387324120> |
| `bn/lalon.md` | লালন | 9277946 | <https://bn.wikipedia.org/w/index.php?title=%E0%A6%B2%E0%A6%BE%E0%A6%B2%E0%A6%A8&oldid=9277946> |
| `en/bhola-cyclone.md` | 1970 Bhola cyclone | 1391146678 | <https://en.wikipedia.org/w/index.php?title=1970_Bhola_cyclone&oldid=1391146678> |
| `bn/bhola-cyclone.md` | ১৯৭০ ভোলা ঘূর্ণিঝড় | 9146320 | <https://bn.wikipedia.org/w/index.php?title=%E0%A7%A7%E0%A7%AF%E0%A7%AD%E0%A7%A6_%E0%A6%AD%E0%A7%8B%E0%A6%B2%E0%A6%BE_%E0%A6%98%E0%A7%82%E0%A6%B0%E0%A7%8D%E0%A6%A3%E0%A6%BF%E0%A6%9D%E0%A6%A1%E0%A6%BC&oldid=9146320> |
