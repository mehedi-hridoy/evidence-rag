# Reading as much as the topic needs

- Date: 2026-12-26
- Decisions: [ADR-0070](../adr/0070-read-as-much-as-the-topic-needs.md), [ADR-0074](../adr/0074-one-mention-and-plurals.md)
- Script: `backend/scripts/scope_benchmark.py`, seed 7, embedding model `multilingual-e5-small`, no language model

## Question

A topic can be one word in a long file or a whole chapter. Does the text that is needed reach the language model in
both cases, without making ordinary questions worse?

## Method

Three sets of questions for each of two collections:

- **needle:** a word that occurs in one passage only. Score: is that passage in the context?
- **scope:** the title of a section of 4 or more passages, unique titles only. Score: the share of the section in the context.
- **golden:** the dev questions of the existing test sets. Score: the share of their evidence in the context. The
  held-back questions were not used.

Every row has the same questions. "2000" and "5000" are the tokens of room. Brackets are 95% bootstrap intervals.
"no headings" removes all section information, like a file without chapters.

## Results

### FastAPI docs: 2299 passages

| needle, n = 120 | in context | tokens |
|---|---|---|
| dense 2000 (before) | 0.175 [0.108, 0.242] | 1885 |
| dense 5000 | 0.225 [0.150, 0.300] | 4908 |
| hybrid RRF 5000 | 0.708 [0.625, 0.784] | 4882 |
| ours 5000 | 1.000 [1.000, 1.000] | 4906 |
| ours 5000, no headings | 1.000 [1.000, 1.000] | 4906 |

| scope, n = 28 | in context | tokens |
|---|---|---|
| dense 2000 (before) | 0.132 [0.055, 0.235] | 1817 |
| dense 5000 | 0.212 [0.106, 0.333] | 4878 |
| hybrid RRF 5000 | 0.262 [0.156, 0.377] | 4861 |
| ours 5000 | 0.929 [0.821, 1.000] | 4878 |
| ours 5000, no headings | 0.272 [0.143, 0.430] | 4878 |

| golden, n = 29 | in context | tokens |
|---|---|---|
| dense 2000 (before) | 0.983 [0.948, 1.000] | 1872 |
| dense 5000 | 1.000 [1.000, 1.000] | 4866 |
| hybrid RRF 5000 | 1.000 [1.000, 1.000] | 4872 |
| ours 5000 | 1.000 [1.000, 1.000] | 4869 |
| ours 5000, no headings | 1.000 [1.000, 1.000] | 4869 |
### Wikipedia, English and Bangla: 1995 passages

| needle, n = 120 | in context | tokens |
|---|---|---|
| dense 2000 (before) | 0.192 [0.125, 0.267] | 1803 |
| dense 5000 | 0.325 [0.242, 0.408] | 4874 |
| hybrid RRF 5000 | 0.675 [0.592, 0.758] | 4870 |
| ours 5000 | 1.000 [1.000, 1.000] | 4876 |
| ours 5000, no headings | 1.000 [1.000, 1.000] | 4876 |

| scope, n = 60 | in context | tokens |
|---|---|---|
| dense 2000 (before) | 0.171 [0.109, 0.238] | 1810 |
| dense 5000 | 0.281 [0.205, 0.357] | 4864 |
| hybrid RRF 5000 | 0.346 [0.262, 0.433] | 4859 |
| ours 5000 | 0.955 [0.902, 0.996] | 4858 |
| ours 5000, no headings | 0.360 [0.261, 0.460] | 4863 |

| golden, n = 43 | in context | tokens |
|---|---|---|
| dense 2000 (before) | 0.779 [0.651, 0.895] | 1815 |
| dense 5000 | 0.895 [0.791, 0.977] | 4873 |
| hybrid RRF 5000 | 0.826 [0.709, 0.930] | 4870 |
| ours 5000 | 0.895 [0.791, 0.977] | 4870 |
| ours 5000, no headings | 0.895 [0.791, 0.977] | 4871 |

## What it means

- At the same room, choosing what to read finds the single word and the whole section far more often than search by
  meaning, alone or fused with BM25. Ordinary questions are as good as search by meaning with 5,000 tokens.
- For ordinary Wikipedia questions the gain from 0.779 to 0.895 comes from the larger room, not from the choice.
- **Without headings the section gain is gone.** The voting rule alone does not find a long topic.

## Read these with care

- A needle is a word that stands in one passage, which is exactly what the rule looks for, so a score near 1 is expected.
  It shows that the rule works and that the usual search does not cover this case, not that every rare fact is found.
- The needle and scope sets are generated. A needle question is the word itself, and a scope question is the exact title
  of the section, which suits a method that looks at rare words and titles. Real questions are less kind.
- Only what reaches the model is measured, not the final answer.
- The rules were tuned on these same collections. A third collection has not been tried.
- An early version of the script had ambiguous titles (changelog headings) and included held-back questions. Both were
  fixed before these numbers.
- Later the same day, singular and plural became one word and an exact rare match got priority. The first try, without
  that priority, lost 6 points on FastAPI needles. The tables show the final code; Wikipedia needles were 0.942 before.
