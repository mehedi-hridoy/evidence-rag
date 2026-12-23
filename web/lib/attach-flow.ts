/** Attach from the composer: create the collection if needed, upload, index, wait until ready. */
import {
  ApiError,
  createCollection,
  getIndexBuild,
  listCollections,
  startIndexBuild,
  uploadDocuments,
  type IndexBuild,
} from "./api";
import { MAX_RETRIES, POLL_MS, isTerminal } from "./use-index-build";

export type AttachStep = "creating" | "uploading" | "indexing" | "waiting" | "asking";

/** What already succeeded, so that a retry does not repeat it. */
export interface AttachJob {
  /** Null until the new collection exists. */
  collectionId: string | null;
  /** Name for the collection still to be created. */
  newName: string;
  /** A create request was sent and its answer may have been lost. */
  createTried: boolean;
  uploaded: Set<File>;
  indexed: boolean;
}

export const newJob = (collectionId: string | null, newName = ""): AttachJob => ({
  collectionId,
  newName,
  createTried: false,
  uploaded: new Set(),
  indexed: false,
});

/** How long to keep asking while another build holds the builder. */
const BUSY_LIMIT_MS = 15 * 60 * 1000;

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

async function createOnce(job: AttachJob): Promise<string> {
  // The name was free when it was chosen, so a collection that has it now is our earlier attempt.
  if (job.createTried) {
    const found = (await listCollections()).items.find((c) => c.name === job.newName);
    if (found) return found.id;
  }
  job.createTried = true;
  return (await createCollection(job.newName)).id;
}

/** Start a build; while one is already running (409), wait and ask again. */
async function startWhenFree(
  collectionId: string,
  onStep: (s: AttachStep) => void,
  signal: AbortSignal,
): Promise<IndexBuild> {
  for (let waited = 0; ; waited += POLL_MS) {
    try {
      const build = await startIndexBuild(collectionId);
      if (waited > 0) onStep("indexing");
      return build;
    } catch (err) {
      const busy = err instanceof ApiError && err.code === "build_in_progress";
      if (!busy || waited >= BUSY_LIMIT_MS) throw err;
      // The running build may not include these files, so start another once it is over.
      onStep("waiting");
      await sleep(POLL_MS, signal);
    }
  }
}

async function waitUntilReady(build: IndexBuild, signal: AbortSignal): Promise<void> {
  let failures = 0;
  let current = build;
  while (!isTerminal(current)) {
    await sleep(Math.min(POLL_MS * 2 ** failures, 30_000), signal);
    try {
      current = await getIndexBuild(current.id);
      failures = 0;
    } catch (err) {
      // Rate limits and short outages must not fail a build that is still running.
      if ((err instanceof ApiError && err.notFound) || ++failures > MAX_RETRIES) throw err;
    }
  }
  if (current.status !== "ready") {
    throw new ApiError(0, "index_build_failed", "Building the index failed.", true);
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
  if (!job.collectionId) {
    onStep("creating");
    job.collectionId = await createOnce(job);
  }
  signal.throwIfAborted();
  const duplicates: string[] = [];
  const pending = files.filter((f) => !job.uploaded.has(f));
  if (pending.length > 0) {
    onStep("uploading");
    const res = await uploadDocuments(job.collectionId, pending);
    for (const f of pending) job.uploaded.add(f);
    job.indexed = false;
    res.documents.forEach((d, i) => {
      if (d.status === "duplicate") duplicates.push(pending[i].name);
    });
    signal.throwIfAborted();
  }
  if (!job.indexed) {
    onStep("indexing");
    await waitUntilReady(await startWhenFree(job.collectionId, onStep, signal), signal);
    job.indexed = true;
  }
  signal.throwIfAborted();
  return { collectionId: job.collectionId, duplicates };
}
