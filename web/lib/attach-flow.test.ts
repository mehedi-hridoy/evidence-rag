import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, type IndexBuild } from "./api";

const api = vi.hoisted(() => ({
  createCollection: vi.fn(),
  listAllCollections: vi.fn(),
  listIndexBuilds: vi.fn(),
  uploadDocuments: vi.fn(),
  startIndexBuild: vi.fn(),
  getIndexBuild: vi.fn(),
}));
vi.mock("./api", async (original) => ({ ...(await original<typeof import("./api")>()), ...api }));

import { newJob, runAttach, type AttachStep } from "./attach-flow";

const a = new File(["a"], "a.md");
const b = new File(["b"], "b.md");
const build = (status: IndexBuild["status"]) => ({ id: "b1", status }) as IndexBuild;
const down = () => new ApiError(0, "network_error", "Cannot reach the API server", true);
const busy = () => new ApiError(409, "build_in_progress", "already running", true);

let steps: AttachStep[] = [];
const run = (job: ReturnType<typeof newJob>, files = [a], signal = new AbortController().signal) =>
  runAttach(job, files, (s) => steps.push(s), signal);

beforeEach(() => {
  vi.useFakeTimers();
  steps = [];
  api.createCollection.mockResolvedValue({ id: "n1" });
  api.listAllCollections.mockResolvedValue([]);
  api.listIndexBuilds.mockResolvedValue([]);
  api.uploadDocuments.mockImplementation(async (_id, files: File[]) => ({
    documents: files.map(() => ({ status: "created" })),
  }));
  api.startIndexBuild.mockResolvedValue(build("building"));
  api.getIndexBuild.mockResolvedValue(build("ready"));
});
afterEach(() => {
  vi.useRealTimers();
  vi.resetAllMocks();
});

/** Settle a run that sleeps between polls. */
async function settle<T>(p: Promise<T>): Promise<T> {
  p.catch(() => {});
  await vi.runAllTimersAsync();
  return p;
}

describe("runAttach", () => {
  it("creates, uploads, builds and waits, in that order", async () => {
    await expect(settle(run(newJob(null)))).resolves.toEqual({ collectionId: "n1", duplicates: [] });
    expect(steps).toEqual(["creating", "uploading", "indexing"]);
    expect(api.createCollection).toHaveBeenCalledWith("a");
    expect(api.uploadDocuments).toHaveBeenCalledWith("n1", [a]);
    expect(api.getIndexBuild).toHaveBeenCalledTimes(1);
  });

  it("uses an existing collection and reports files it already had", async () => {
    api.uploadDocuments.mockResolvedValue({ documents: [{ status: "duplicate" }, { status: "created" }] });
    const res = await settle(run(newJob("c1"), [a, b]));
    expect(res).toEqual({ collectionId: "c1", duplicates: ["a.md"] });
    expect(api.createCollection).not.toHaveBeenCalled();
  });

  it("a retry after a failed build neither creates nor uploads again", async () => {
    api.getIndexBuild.mockResolvedValueOnce(build("failed"));
    const job = newJob(null);
    await expect(settle(run(job))).rejects.toThrow("Building the index failed.");
    await settle(run(job));
    expect(api.createCollection).toHaveBeenCalledTimes(1);
    expect(api.uploadDocuments).toHaveBeenCalledTimes(1);
    expect(api.startIndexBuild).toHaveBeenCalledTimes(2);
    // Once done, nothing is left to do.
    await settle(run(job));
    expect(api.startIndexBuild).toHaveBeenCalledTimes(2);
  });

  it("uploads only what was not uploaded before, and indexes again", async () => {
    const job = newJob("c1");
    await settle(run(job));
    await settle(run(job, [a, b]));
    expect(api.uploadDocuments).toHaveBeenLastCalledWith("c1", [b]);
    expect(api.startIndexBuild).toHaveBeenCalledTimes(2);
  });

  const col = (id: string, name: string, document_count = 0) => ({ id, name, document_count });

  it("adopts the collection whose create response was lost", async () => {
    api.createCollection.mockRejectedValueOnce(down());
    const job = newJob(null);
    await expect(settle(run(job))).rejects.toThrow("Cannot reach");
    api.listAllCollections.mockResolvedValue([col("n9", "a")]);
    await expect(settle(run(job))).resolves.toMatchObject({ collectionId: "n9" });
    expect(api.createCollection).toHaveBeenCalledTimes(1);
  });

  it("never adopts a collection that existed before the create", async () => {
    api.listAllCollections.mockResolvedValue([col("old", "a")]);
    api.createCollection.mockRejectedValueOnce(down());
    const job = newJob(null);
    await expect(settle(run(job))).rejects.toThrow();
    await expect(settle(run(job))).resolves.toMatchObject({ collectionId: "n1" });
    // The taken name was avoided, both times.
    expect(api.createCollection.mock.calls).toEqual([["a (2)"], ["a (2)"]]);
    expect(api.uploadDocuments).toHaveBeenCalledWith("n1", [a]);
  });

  it("names the collection after the current first file on every attempt", async () => {
    api.createCollection.mockRejectedValueOnce(down());
    const job = newJob(null);
    await expect(settle(run(job, [a, b]))).rejects.toThrow();
    api.listAllCollections.mockResolvedValue([col("n9", "a")]); // it did get created
    await settle(run(job, [b]));
    expect(api.createCollection).toHaveBeenLastCalledWith("b");
    expect(job.collectionId).toBe("n1");
  });

  it("watches a running build with GET and asks for its own once, after it", async () => {
    api.startIndexBuild.mockRejectedValueOnce(busy());
    api.listIndexBuilds
      .mockResolvedValueOnce([build("building")])
      .mockResolvedValueOnce([build("building")])
      .mockResolvedValueOnce([build("building")])
      .mockResolvedValue([build("ready")]);
    await settle(run(newJob("c1")));
    expect(steps).toEqual(["uploading", "indexing", "waiting", "indexing"]);
    expect(api.listIndexBuilds).toHaveBeenCalledTimes(4);
    expect(api.startIndexBuild).toHaveBeenCalledTimes(2);
  });

  it("asks no faster than the limit allows while another collection is building", async () => {
    api.startIndexBuild.mockRejectedValueOnce(busy()).mockRejectedValueOnce(busy());
    const p = run(newJob("c1"));
    await vi.advanceTimersByTimeAsync(14_000);
    expect(api.startIndexBuild).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(1_000);
    expect(api.startIndexBuild).toHaveBeenCalledTimes(2);
    await settle(p);
    expect(api.startIndexBuild).toHaveBeenCalledTimes(3);
  });

  it("waits as long as a 429 asks, then carries on", async () => {
    const slow = new ApiError(429, "rate_limited", "Too many requests", true);
    slow.retryAfter = 12;
    api.uploadDocuments.mockRejectedValueOnce(slow);
    api.startIndexBuild.mockRejectedValueOnce(slow);
    const p = run(newJob("c1"));
    await vi.advanceTimersByTimeAsync(11_000);
    expect(api.uploadDocuments).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(1_000);
    expect(api.uploadDocuments).toHaveBeenCalledTimes(2);
    expect(api.startIndexBuild).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(11_000);
    expect(api.startIndexBuild).toHaveBeenCalledTimes(1);
    await expect(settle(p)).resolves.toMatchObject({ collectionId: "c1" });
    expect(api.startIndexBuild).toHaveBeenCalledTimes(2);
  });

  it("asks again for a batch the server was too busy to read, and only for that one", async () => {
    const busy = new ApiError(503, "busy", "reading other files", true);
    busy.retryAfter = 15;
    const stored = { documents: Array.from({ length: 10 }, () => ({ status: "stored" })) };
    api.uploadDocuments.mockResolvedValueOnce(stored).mockRejectedValueOnce(busy);
    const big = Array.from({ length: 12 }, (_, i) => new File([new Uint8Array(2 * 1024 * 1024)], `${i}.md`));
    await settle(run(newJob("c1"), big));
    expect(api.uploadDocuments.mock.calls.map((c) => c[1].length)).toEqual([10, 2, 2]);
  });

  it("does not repeat an upload that failed for another reason", async () => {
    const late = new ApiError(503, "upload_timeout", "too long", true);
    api.uploadDocuments.mockRejectedValueOnce(late);
    await expect(settle(run(newJob("c1")))).rejects.toThrow("too long");
    expect(api.uploadDocuments).toHaveBeenCalledTimes(1);
  });

  it("uploads in several requests when the files exceed the request limit", async () => {
    // Twelve files of 2 MiB: ten fit under 20.5 MiB, two go in a second request.
    const big = Array.from({ length: 12 }, (_, i) => new File([new Uint8Array(2 * 1024 * 1024)], `${i}.md`));
    await settle(run(newJob("c1"), big));
    expect(api.uploadDocuments.mock.calls.map((c) => c[1].length)).toEqual([10, 2]);
  });

  it("keeps polling through a rate limit but stops on a missing build", async () => {
    api.getIndexBuild.mockRejectedValueOnce(new ApiError(429, "rate_limited", "slow down", true));
    await settle(run(newJob("c1")));
    api.getIndexBuild.mockRejectedValue(new ApiError(404, "build_not_found", "gone", false));
    await expect(settle(run(newJob("c1")))).rejects.toThrow("gone");
  });

  it("stops at the next step once cancelled", async () => {
    const ctrl = new AbortController();
    api.uploadDocuments.mockImplementation(async () => {
      ctrl.abort();
      return { documents: [{ status: "created" }] };
    });
    await expect(settle(run(newJob("c1"), [a], ctrl.signal))).rejects.toThrow();
    expect(api.startIndexBuild).not.toHaveBeenCalled();
  });
});
