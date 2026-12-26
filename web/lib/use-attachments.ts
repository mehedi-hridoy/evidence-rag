import { useQueryClient } from "@tanstack/react-query";
import { deleteCollection, isFinal } from "./api";
import { useCallback, useEffect, useRef, useState } from "react";
import { newJob, runAttach, type AttachJob, type AttachStep } from "./attach-flow";
import { checkFiles } from "./files";

/**
 * The files waiting in the composer and the progress of sending them. Nothing is uploaded until
 * `run`. State lives in the thread, so leaving it cancels the remaining steps.
 */
export function useAttachments() {
  const qc = useQueryClient();
  const [files, setFiles] = useState<File[]>([]);
  const [problems, setProblems] = useState<string[]>([]);
  const [step, setStep] = useState<AttachStep | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [errorFinal, setErrorFinal] = useState(false);
  const [createdId, setCreatedId] = useState<string | null>(null);
  /** Files the server already has: removing their chip does not remove them. */
  const [added, setAdded] = useState<ReadonlySet<File>>(new Set());
  const job = useRef<AttachJob | null>(null);
  const abort = useRef<AbortController | null>(null);
  // The run still in flight. A stopped run finishes its current request and records the result,
  // and the next one waits for that instead of repeating it.
  const running = useRef<Promise<unknown> | null>(null);

  useEffect(() => () => abort.current?.abort(), []);

  const reset = useCallback(() => {
    job.current = null;
    setCreatedId(null);
    setAdded(new Set());
    setError(null);
  }, []);

  /** Give up on the job: a collection it made and never filled is removed again. */
  const discard = () => {
    const old = job.current;
    reset();
    if (!old) return;
    const removal = Promise.resolve(running.current).then(async () => {
      if (!old.created || old.uploaded.size > 0 || !old.collectionId) return;
      // The API refuses to delete a collection that is not empty.
      await deleteCollection(old.collectionId).catch(() => {});
      await qc.invalidateQueries({ queryKey: ["collections"] });
    });
    // The next run waits for this, or it would see the empty one and take another name.
    running.current = removal;
    void removal.then(() => {
      if (running.current === removal) running.current = null;
    });
  };

  /** The reader chose this collection themselves: it stays, even if empty. */
  const keep = () => {
    if (job.current) job.current.created = false;
  };

  const add = (incoming: File[]) => {
    const { accepted, problems } = checkFiles(incoming, files);
    setProblems(problems);
    if (accepted.length > 0) setFiles([...files, ...accepted]);
  };

  const remove = (file: File) => {
    const rest = files.filter((f) => f !== file);
    setFiles(rest);
    setProblems([]);
    setError(null);
    if (added.has(file)) {
      setProblems([
        `${file.name} is already in the collection. Delete it on the Documents page if you do not want it.`,
      ]);
    }
    if (rest.length === 0) discard();
  };

  const dismiss = () => setProblems([]);

  const clear = () => {
    setFiles([]);
    setStep(null);
    reset();
  };

  /** Resolves with the collection once it is indexed; null when it failed or was stopped. */
  const run = (collectionId: string | null): Promise<string | null> => {
    abort.current?.abort();
    const ctrl = new AbortController();
    abort.current = ctrl;
    job.current ??= newJob(collectionId);
    const current = job.current;
    const previous = running.current;
    const refresh = () =>
      Promise.all(
        ["collections", "documents", "index-builds"].map((key) =>
          qc.invalidateQueries({ queryKey: [key] }),
        ),
      );
    /** Show what the job has achieved so far. */
    const publish = () => {
      setCreatedId(current.collectionId);
      setAdded(new Set(current.uploaded));
    };
    setError(null);
    setProblems([]);
    setStep(previous ? "preparing" : null);

    const task = (async () => {
      try {
        await previous;
        const result = await runAttach(
          current,
          files,
          (s) => {
            if (ctrl.signal.aborted) return;
            setStep(s);
            publish();
            // So that the picker can name a collection that was just created.
            if (s === "uploading") void qc.invalidateQueries({ queryKey: ["collections"] });
          },
          ctrl.signal,
        );
        await refresh();
        if (ctrl.signal.aborted) return null;
        publish();
        setProblems(result.duplicates.map((n) => `${n} was already in this collection.`));
        return result.collectionId;
      } catch (err) {
        void refresh();
        // Stopped (not replaced by a newer run): keep the screen true to what was done.
        if (abort.current === ctrl && job.current === current) publish();
        if (ctrl.signal.aborted) return null;
        setStep(null);
        setError(err instanceof Error ? err.message : "Could not add the files.");
        setErrorFinal(isFinal(err));
        return null;
      }
    })();
    running.current = task;
    void task.then(() => {
      if (running.current === task) running.current = null;
    });
    return task;
  };

  const cancel = () => {
    abort.current?.abort();
    setStep(null);
  };

  return {
    files,
    problems,
    step,
    error,
    /** Trying the same again cannot work. */
    errorFinal,
    /** The collection this job made or used, once known. */
    createdId,
    added,
    add,
    dismiss,
    remove,
    clear,
    discard,
    keep,
    run,
    cancel,
    setStep,
  };
}
