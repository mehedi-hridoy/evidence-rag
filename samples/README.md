# Sample documents of the public demo

Every visitor of the demo can ask about these files, and nobody can change them.

| File | What it is | Licence |
|---|---|---|
| `documents/rental-agreement.md` | An invented agreement | MIT, like the code |
| The other three in `documents/` | Wikipedia articles with a source line added; the text is that of [the test corpus](../docs/corpus/bangladesh-wiki.md) | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/legalcode) |

Load them once into an empty demo database, from `backend/`, with the demo's settings in the environment:

```bash
uv run evidencerag ingest ../samples/documents --collection "Example documents"
uv run evidencerag build --collection "Example documents" --activate
uv run evidencerag samples mark "Example documents"
```
