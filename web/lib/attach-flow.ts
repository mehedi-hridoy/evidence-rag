/** Attach from the composer: create the collection if needed, upload, index, wait until ready. */
import {
  ApiError,
  createCollection,
  getIndexBuild,
  isFinal,
  listAllCollections,
  listIndexBuilds,
  startIndexBuild,
  uploadDocuments,
  type IndexBuild,
} from "./api";
import { collectionName, uploadGroups } from "./files";
import { MAX_RETRIES, POLL_MS, isTerminal } from "./use-index-build";
import { isDemo } from "./visitor";

export type AttachStep =
  | "preparing"
  | "creating"
  | "uploading"
  | "indexing"
  | "waiting"
  | "asking";

/** What already succeeded, so that a retry does not repeat it. */
export interface AttachJob {
  /** Null until the new collection exists. */
  collectionId: string | null;
  /** This job made the collection (so it may remove it again while it is still empty). */
  created: boolean;
  /** A create request whose answer may have been lost, and the collections that predate it. */
  attempt: { name: string; before: Set<string> } | null;
  uploaded: Set<File>;
  indexed: boolean;
}

export const newJob = (collectionId: string | null): AttachJob => ({
  collectionId,
  created: false,
  attempt: null,
  uploaded: new Set(),
  indexed: false,
});

/** How long to keep waiting on a busy builder or a rate limit before giving up. */
const PATIENCE_MS = 15 * 60 * 1000;
/** Gap between two build requests: the API allows 5 a minute. */
export const BUILD_GAP_MS = 15_000;

function sleep(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal.aborted) return reject(signal.reason);
    const onAbort = () => {
      clearTimeout(id);
      reject(signal.reason);
    };
    const id = setTimeout(() => {
      signal.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    signal.addEventListener("abort", onAbort, { once: true });
  });
}

/** Refused before anything was done: by the rate limiter, or because uploads are queued up. */
const limited = (err: unknown): err is ApiError =>
  err instanceof ApiError &&
  !isFinal(err) && // today's allowance does not come back by waiting a moment
  (err.status === 429 || (err.status === 503 && err.code === "busy"));
const retryDelay = (err: ApiError) => (err.retryAfter ? err.retryAfter * 1000 : BUILD_GAP_MS);

/** Repeat a refused request after the wait the server asked for. */
export async function patiently<T>(request: () => Promise<T>, signal: AbortSignal): Promise<T> {
  for (let waited = 0; ; ) {
    try {
      return await request();
    } catch (err) {
      if (!limited(err) || waited >= PATIENCE_MS) throw err;
      waited += retryDelay(err);
      await sleep(retryDelay(err), signal);
    }
  }
}

/** One upload request. In the demo a failure names its file; the message stays as it is. */
export async function uploadGroup(collectionId: string, group: File[], signal: AbortSignal) {
  try {
    return await patiently(() => uploadDocuments(collectionId, group), signal);
  } catch (err) {
    if (!isDemo() || !(err instanceof ApiError)) throw err;
    const named = `${group[0].name}: ${err.message}`;
    throw new ApiError(err.status, err.code, named, err.retryable);
  }
}

/** Not in the generated schema yet. */
type BuildError = {
  error?: string | { message?: string } | null;
  error_code?: "daily_limit" | "failed" | null;
};

/** What the server says about a failed build of the demo (a limit, say), if anything. */
export function buildFailure(build: IndexBuild | undefined): string | null {
  if (!isDemo() || build?.status !== "failed") return null;
  const { error } = build as BuildError;
  return (typeof error === "string" ? error : error?.message) || null;
}

/**
 * Create the collection for a new chat. The name comes from the full, current list, and a retry
 * adopts a collection only if it did not exist before our create request: never someone else's.
 */
async function createCollectionOnce(
  job: AttachJob,
  firstFile: string,
  signal: AbortSignal,
): Promise<string> {
  const all = await patiently(listAllCollections, signal);
  const lost = job.attempt;
  const ours = lost
    ? all.find((c) => c.name === lost.name && !lost.before.has(c.id) && c.document_count === 0)
    : undefined;
  const others = all.filter((c) => c !== ours);
  const name = collectionName(
    firstFile,
    others.map((c) => c.name),
  );
  // The reader may have removed the first file since: then the lost collection has the wrong name.
  if (ours && ours.name === name) {
    job.created = true;
    return ours.id;
  }
  signal.throwIfAborted();
  job.attempt = { name, before: new Set(all.map((c) => c.id)) };
  try {
    const id = (await patiently(() => createCollection(name), signal)).id;
    job.created = true;
    return id;
  } catch (err) {
    // A refusal means nothing was created; only a lost or failed response leaves a doubt.
    if (err instanceof ApiError && err.status >= 400 && err.status < 500) job.attempt = null;
    throw err;
  }
}

/** Poll while this collection has a build running. True if it had one. */
async function waitForRunningBuild(collectionId: string, signal: AbortSignal): Promise<boolean> {
  for (let seen = false, waited = 0; ; waited += POLL_MS) {
    const [latest] = await patiently(() => listIndexBuilds(collectionId), signal);
    if (latest?.status !== "building" || waited >= PATIENCE_MS) return seen;
    seen = true;
    await sleep(POLL_MS, signal);
  }
}

/** Start a build. While one is already running, watch it and only then ask for ours. */
async function startWhenFree(
  collectionId: string,
  onStep: (s: AttachStep) => void,
  signal: AbortSignal,
): Promise<IndexBuild> {
  for (let waited = 0; ; ) {
    try {
      const build = await startIndexBuild(collectionId);
      if (waited > 0) onStep("indexing");
      return build;
    } catch (err) {
      const busy = err instanceof ApiError && err.code === "build_in_progress";
      if (!(busy || limited(err)) || waited >= PATIENCE_MS) throw err;
      onStep("waiting");
      // The running build may not include these files, so ours starts once it is over.
      if (busy && (await waitForRunningBuild(collectionId, signal))) {
        waited += BUILD_GAP_MS;
        continue;
      }
      // Rate limited, or the builder is busy with another collection, which we cannot watch.
      const delay = limited(err) ? retryDelay(err) : BUILD_GAP_MS;
      waited += delay;
      await sleep(delay, signal);
    }
  }
}

async function waitUntilReady(build: IndexBuild, signal: AbortSignal): Promise<void> {
  let failures = 0;
  let current = build;
  while (!isTerminal(current)) {
    await sleep(Math.min(POLL_MS * 2 ** failures, 30_000), signal);
    try {
      current = await patiently(() => getIndexBuild(current.id), signal);
      failures = 0;
    } catch (err) {
      // Short outages must not fail a build that is still running.
      if ((err instanceof ApiError && err.notFound) || ++failures > MAX_RETRIES) throw err;
    }
  }
  if (current.status !== "ready") {
    const message = buildFailure(current) ?? "Building the index failed.";
    // A build refused by a daily limit is final: no Retry is offered.
    const limit = (current as BuildError).error_code === "daily_limit";
    throw new ApiError(0, limit ? "daily_limit" : "index_build_failed", message, !limit);
  }
}

export interface AttachResult {
  collectionId: string;
  /** Files the collection already had. */
  duplicates: string[];
}

export async function runAttach(
  job: AttachJob,
  files: File[],
  onStep: (s: AttachStep) => void,
  signal: AbortSignal,
): Promise<AttachResult> {
  signal.throwIfAborted();
  if (!job.collectionId) {
    onStep("creating");
    // Recorded as soon as it exists, so that a stop right now does not lose it.
    job.collectionId = await createCollectionOnce(job, files[0].name, signal);
  }
  const collectionId = job.collectionId;
  signal.throwIfAborted();
  const duplicates: string[] = [];
  const pending = files.filter((f) => !job.uploaded.has(f));
  for (const batch of uploadGroups(pending)) {
    onStep("uploading");
    const res = await uploadGroup(collectionId, batch, signal);
    for (const f of batch) job.uploaded.add(f);
    job.indexed = false;
    res.documents.forEach((d, i) => {
      if (d.status === "duplicate") duplicates.push(batch[i].name);
    });
    signal.throwIfAborted();
  }
  if (!job.indexed) {
    onStep("indexing");
    await waitUntilReady(await startWhenFree(collectionId, onStep, signal), signal);
    job.indexed = true;
  }
  signal.throwIfAborted();
  return { collectionId, duplicates };
}
