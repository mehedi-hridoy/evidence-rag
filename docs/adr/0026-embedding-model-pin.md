# ADR-0026: Pinned Embedding Model, Chunk Tokenizer and CPU Determinism

- **Status:** Accepted
- **Date:** 2026-12-03

## Context

PRD §11 picks sentence-transformers with `intfloat/multilingual-e5-small` at a pinned revision, and the model's own tokenizer as the chunk tokenizer. EVAL-13 needs embeddings to reproduce bit-for-bit, and ING-5 caches vectors by (model, revision, text hash), which is only sound if a vector depends on its text alone. The model's `modules.json` is Transformer, mean pooling, Normalize (384 dims), and `max_seq_length` is 512, beyond which sentence-transformers silently truncates. CPU float results change with thread count, kernel choice and padding (batch composition).

## Options considered

- **Track `main` and batch for speed:** least setup work. However, upstream commits or padding can change vector bits, and a cached vector may differ from a recomputed one.
- **Pinned revision, one thread, batch size 1, float32:** each vector is a pure function of (revision, library versions, text). Indexing is slower, but the cache covers repeated work.
- **ONNX or quantised variant:** faster, but these are different numerics from the model the PRD names, and it adds a second runtime.

## Decision

1. **Model:** `intfloat/multilingual-e5-small` at revision `614241f622f53c4eeff9890bdc4f31cfecc418b3` (HEAD on 2026-12-03). The weights have been unchanged since `7cf867c` (2023-07); later commits only add ONNX, OpenVINO and eval files. Load with `SentenceTransformer(MODEL_ID, revision=REVISION, device="cpu")`. Both constants live in `adapters/embedders/` and also go into the index-build identity (ADR-0027).
2. **Inputs:** exactly `"query: " + text` for queries and `"passage: " + text` for chunks. Prefixing is done in the adapter, never by callers.
3. **Normalisation:** the pinned `2_Normalize` module does the L2 normalisation. Pass `normalize_embeddings=False` so it is not applied twice. The adapter asserts `abs(norm - 1) < 1e-5` and `dim == 384`. Cosine similarity is then the dot product (ADR-004).
4. **Tokenizer:** the fast tokenizer (`tokenizer.json`) at the same revision. A tokenizer adapter in `adapters/embedders/` encodes the whole document text with `add_special_tokens=False` and maps `offset_mapping` to character spans `Sequence[tuple[int, int]]`, dropping zero-length spans. Chunkers in `core` are pure and take these precomputed spans, so `core` does no I/O. `chunk.token_count` is the number of tokens in the chunk's window. It is **not** `len(encode(chunk.text))`, because re-encoding a window that starts or ends mid-word with a subword tokenizer gives a different count. The 512-token limit is checked by the embedder adapter on the text it actually encodes (prefix and special tokens included). An input over the limit raises an error instead of being silently truncated, so chunker size limits must leave a few tokens of margin.
5. **Determinism:** `torch.set_num_threads(1)` and `torch.set_num_interop_threads(1)` once per process, before any torch work (the interop setting raises an error if it is called later), `torch.use_deterministic_algorithms(True)`, `model.eval()` under `torch.inference_mode()`, float32 only (no half precision, no autocast), and **batch size 1**, so there is no padding. Library versions are pinned by `uv.lock`; the index build records them as metadata (ADR-0027).
6. **Scope of bit-for-bit:** the same machine and the same lockfile. Across CPUs, results may differ in the last bits. Stored build vectors and the ING-5 cache are the source of truth, so evaluation reads stored vectors rather than recomputing them.
7. **Cache key:** `text_hash = sha256(UTF-8 of the exact model input, prefix included)`. Queries and passages therefore never collide. `chunks.text_hash` uses the same definition so a build joins to `embeddings`. Vectors are stored as pgvector `vector(384)` (float32). They are written and read in pgvector's text format (`'[v1,v2,...]'`, `::vector` on write, `::text` on read), so there is no `pgvector` Python dependency. Callers cast to float32 before writing and after reading. pgvector prints float32 as its shortest round-tripping decimal, so the round trip is exact. An integration test proves it: the bytes of the float32 array are equal before and after.
8. **CI and tests:** unit tests use `FakeEmbedder`: a 384-dimension vector from `numpy.random.default_rng(int(sha256(input)[:16], 16))`, L2-normalised. Chunker unit tests take hand-built span lists and need no tokenizer. Tests that load the real model are marked `model`, run offline (`HF_HUB_OFFLINE=1`), and read `HF_HOME`, which `actions/cache` restores. The cache key is the model ID plus revision. On a cache miss, `snapshot_download(..., revision=REVISION, allow_patterns=[config, tokenizer, safetensors, modules, pooling files])` downloads about 470 MB and skips the ONNX, OpenVINO and `.bin` files.

## Consequences (trade-offs accepted)

- Indexing is single-threaded and unbatched. That is roughly tens of milliseconds per chunk, so minutes for a corpus, and each text is embedded only once thanks to the cache.
- Bumping torch, transformers or sentence-transformers can move bits. Existing builds keep their stored vectors, and a new build after the bump may differ in the last bits.
- `token_count` is counted in model tokens over the document-level tokenisation. Re-encoding a chunk on its own can differ by a few tokens at the window edges, which the embedder's 512 check absorbs. These are not generator tokens (PRD §11 already accepts this).
- Changing the model or revision is a new ADR plus new builds. Old builds stay comparable on their own terms.

## Revisit if

- Building an index for a full corpus takes more than about 10 minutes. Then measure batching with length bucketing against batch size 1 for bit differences.
- Cross-machine reproducibility is needed. Then make cached query vectors part of the run record.
