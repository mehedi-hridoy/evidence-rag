import { useQueryClient } from "@tanstack/react-query";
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
  const [createdId, setCreatedId] = useState<string | null>(null);
  const job = useRef<AttachJob | null>(null);
  const abort = useRef<AbortController | null>(null);

  useEffect(() => () => abort.current?.abort(), []);

  const reset = useCallback(() => {
    job.current = null;
    setCreatedId(null);
    setError(null);
  }, []);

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
    if (rest.length === 0) reset();
  };

  const dismiss = () => setProblems([]);

  const clear = () => {
    setFiles([]);
    setStep(null);
    reset();
  };

  /** Resolves with the collection once it is indexed; null when it failed or was stopped. */
  const run = async (collectionId: string | null, newName: string): Promise<string | null> => {
    abort.current?.abort();
    const ctrl = new AbortController();
    abort.current = ctrl;
    job.current ??= newJob(collectionId, newName);
    const current = job.current;
    setError(null);
    setProblems([]);
    const refresh = () =>
      Promise.all(
        ["collections", "documents", "index-builds"].map((key) =>
          qc.invalidateQueries({ queryKey: [key] }),
        ),
      );
    try {
      const result = await runAttach(
        current,
        files,
        (s) => {
          if (ctrl.signal.aborted) return;
          setStep(s);
          setCreatedId(current.collectionId);
          // So that the picker can name a collection that was just created.
          if (s === "uploading") void qc.invalidateQueries({ queryKey: ["collections"] });
        },
        ctrl.signal,
      );
      await refresh();
      if (ctrl.signal.aborted) return null;
      setCreatedId(result.collectionId);
      setProblems(result.duplicates.map((n) => `${n} was already in this collection.`));
      return result.collectionId;
    } catch (err) {
      void refresh();
      if (ctrl.signal.aborted) return null;
      setCreatedId(current.collectionId);
      setStep(null);
      setError(err instanceof Error ? err.message : "Could not add the files.");
      return null;
    }
  };

  const cancel = () => {
    abort.current?.abort();
    setCreatedId(job.current?.collectionId ?? null);
    setStep(null);
  };

  return {
    files,
    problems,
    step,
    error,
    /** The collection this job made or used, once known. */
    createdId,
    add,
    dismiss,
    remove,
    clear,
    reset,
    run,
    cancel,
    setStep,
  };
}
