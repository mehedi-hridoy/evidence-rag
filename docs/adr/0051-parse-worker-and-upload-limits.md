# ADR-0051: PDFs and large text files are read in bounded worker processes; uploads up to 20 MiB

- **Status:** Accepted (tech-lead, 2026-12-23, under the user's standing delegation)
- Date: 2026-12-23
- Supersedes: only the upload size cap of ADR-0037 item 4 (16 MiB per request, `max_size 17MB`)

## Context
Users need PDFs up to 20 MB. pdfminer is pure Python: in a thread it holds the GIL (request latency
went from 4 ms to about 370 ms while a file was read), and reading is slow (100 dense pages 9 s,
500 pages 45 to 60 s). A small file can expand to gigabytes. There is one API process (ADR-0031)
on a small host, and uploads arrive far faster than they can be read.

## Options considered
1. Threads with page and character limits: simple, but stalls every other request and cannot be
   stopped or memory-capped.
2. A worker process per lane inside the API (`anyio.to_process`): no new service; can be killed and
   capped with `RLIMIT_DATA`. Work is lost if the server restarts.
3. A job queue with a separate worker service and an "upload accepted" state: survives restarts and
   lets the client leave, but needs a schema, an API change and another service to host.

## Decision
Option 2.

| Limit | Value |
|---|---|
| File / request | 20 MiB / 21 MiB (Caddy 22 MiB) |
| Pages per PDF | 500 |
| Characters of text per file (PDF, Markdown, text) | 4,194,304 |
| Worker memory (`RLIMIT_DATA`) | 1 GiB |
| Reading one file | 180 s |
| One upload request, waiting included | 300 s |

- PDFs, and text files over 256 KiB, are read in a worker. Smaller text files use a thread.
- Two lanes, one worker each: files up to 1 MiB (small) and above (large), so a small file never
  waits behind large ones.
- Admission: at most 8 upload requests in the small lane and 3 in the large one; a request with any
  large file counts as large. Beyond that, 503 `busy` with `Retry-After: 15`, before the files are
  read into memory; nothing is stored, so the web client safely sends the same batch again.
- When the client disconnects, its waiting work is dropped and its running worker killed.
- A file over a limit is 422. A worker that dies or cannot start is logged and is 503
  `parser_unavailable`. Missing the request deadline is 503 `upload_timeout`.
- A worker dies with the server (`PR_SET_PDEATHSIG`, Linux), and uvicorn cancels open requests 3 s
  after a stop signal so that a parse does not hold up shutdown.

## Consequences (trade-offs accepted)
- Worst case two workers use 2 GiB on top of the API; a host with less needs a lower ceiling.
- Throughput is one large file at a time (about 24 s for 19 MiB); a burst is refused, not queued.
- At most 3 large and 8 small requests hold their files in memory, about 230 MiB.
- Admission is global, so one caller can fill a lane; only the per-IP rate limit (ADR-0037) slows it.
- A request must stay connected while its files are read; open answer streams are also cut after
  3 s on shutdown.
- A request whose files take longer than 300 s in total stores nothing; the user must send fewer
  files.

## Revisit if
Uploads are often refused as busy, files must be accepted while the client is away, more than one
API process is run, or scanned PDFs (OCR) are wanted.
