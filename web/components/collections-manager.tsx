"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileText, Pencil, Plus, Trash2, Upload } from "lucide-react";
import Link from "next/link";
import { useRef, useState } from "react";
import { uploadGroup } from "@/lib/attach-flow";
import {
  ApiError,
  createCollection,
  deleteDocument,
  listCollections,
  listDocuments,
  removeCollection,
  renameCollection,
} from "@/lib/api";
import { ownCollections } from "@/lib/collections";
import { ACCEPT, checkFiles, uploadGroups } from "@/lib/files";
import { newChatHref } from "@/lib/routes";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { useDemo } from "@/components/demo-gate";
import { DemoUploadNote } from "@/components/demo-upload-note";
import { IndexBuildControl } from "@/components/index-build-control";
import { SampleTag } from "@/components/sample-tag";

const msg = (e: unknown) => (e instanceof Error ? e.message : "Something went wrong");
const isNotFound = (e: unknown) => e instanceof ApiError && e.notFound;

type Pending =
  | { kind: "collection"; id: string; name: string }
  | { kind: "document"; cid: string; id: string; name: string };

function RenameForm({
  initial,
  busy,
  onSubmit,
  onCancel,
}: {
  initial: string;
  busy: boolean;
  onSubmit: (name: string) => void;
  onCancel: () => void;
}) {
  const [value, setValue] = useState(initial);
  return (
    <form
      className="flex flex-1 gap-1"
      onSubmit={(e) => {
        e.preventDefault();
        const n = value.trim();
        if (!n || n === initial) onCancel();
        else onSubmit(n);
      }}
    >
      <Input
        autoFocus
        aria-label="Collection name"
        value={value}
        disabled={busy}
        onChange={(e) => setValue(e.target.value)}
        onKeyDown={(e) => e.key === "Escape" && onCancel()}
      />
    </form>
  );
}

/** Everything that manages collections: create, rename, delete, upload, index, documents. */
export function CollectionsManager({
  selectedId,
  onSelect,
}: {
  selectedId: string | null;
  onSelect: (id: string | null) => void;
}) {
  const qc = useQueryClient();
  const demo = useDemo();
  // The demo says what is wrong with an upload beside the upload button.
  const [refused, setRefused] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [pending, setPending] = useState<Pending | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [filter, setFilter] = useState<{ cid: string | null; text: string }>({ cid: null, text: "" });
  const fileInput = useRef<HTMLInputElement>(null);

  const collections = useQuery({ queryKey: ["collections"], queryFn: listCollections });
  const own = collections.data && ownCollections(collections.data.items);
  const documents = useQuery({
    queryKey: ["documents", selectedId],
    queryFn: () => listDocuments(selectedId as string),
    enabled: selectedId !== null,
  });
  const refresh = () => qc.invalidateQueries({ queryKey: ["collections"] });
  const refreshDocs = () =>
    Promise.all([refresh(), qc.invalidateQueries({ queryKey: ["documents"] })]);

  const create = useMutation({
    mutationFn: createCollection,
    onSuccess: (c) => {
      setName("");
      onSelect(c.id);
      return refresh();
    },
  });
  // A 404 means it is already gone (deleted elsewhere): resync the lists instead of failing.
  const gone = (what: string) => {
    setNotice(`${what} no longer exists. The list was refreshed.`);
    return refreshDocs();
  };
  const rename = useMutation({
    mutationFn: (v: { id: string; name: string }) => renameCollection(v.id, v.name),
    onSuccess: () => {
      setRenamingId(null);
      return refresh();
    },
    onError: (e, v) => {
      if (!isNotFound(e)) return;
      setRenamingId(null);
      if (v.id === selectedId) onSelect(null);
      return gone("Collection");
    },
  });
  const remove = useMutation({
    mutationFn: removeCollection,
    onSettled: () => setPending(null),
    onSuccess: (_d, id) => {
      if (id === selectedId) onSelect(null);
      // Its chats went with it.
      return Promise.all([refresh(), qc.invalidateQueries({ queryKey: ["conversations"] })]);
    },
    onError: (e, id) => {
      if (!isNotFound(e)) return;
      if (id === selectedId) onSelect(null);
      return gone("Collection");
    },
  });
  const upload = useMutation({
    mutationFn: async (v: { id: string; files: File[] }) => {
      // A busy server is asked again for the same batch: it stored nothing of it.
      const { signal } = new AbortController();
      const groups = uploadGroups(v.files);
      for (const [i, group] of groups.entries()) {
        try {
          await uploadGroup(v.id, group, signal);
        } catch (err) {
          const rest = groups.slice(i + 1).flat();
          if (!demo || !rest.length || !(err instanceof ApiError)) throw err;
          const names = rest.map((f) => f.name).join(", ");
          const message = `${err.message} Not uploaded: ${names}.`;
          throw new ApiError(err.status, err.code, message, err.retryable);
        }
      }
    },
    // Settled: earlier batches stay uploaded when a later one fails.
    onSettled: refreshDocs,
  });
  const removeDoc = useMutation({
    mutationFn: (v: { cid: string; did: string }) => deleteDocument(v.cid, v.did),
    onSettled: () => setPending(null),
    onSuccess: refreshDocs,
    onError: (e) => (isNotFound(e) ? gone("Document") : undefined),
  });

  const uploadError =
    demo && upload.variables?.id === selectedId && upload.error && !isNotFound(upload.error)
      ? upload.error
      : null;
  const error = [create, rename, remove, demo ? null : upload, removeDoc]
    .map((m) => m?.error)
    .find((e) => e && !isNotFound(e));

  const current = own?.find((c) => c.id === selectedId);
  const query = filter.cid === selectedId ? filter.text : "";
  const all = documents.data?.items ?? [];
  const needle = query.trim().toLocaleLowerCase();
  const matching = all.filter((d) => d.filename.toLocaleLowerCase().includes(needle));
  // Row actions: always visible on touch screens, on hover or focus with a mouse.
  const reveal =
    "flex shrink-0 [@media(hover:hover)]:opacity-0 group-hover:opacity-100 group-focus-within:opacity-100";

  return (
    <div className="flex min-w-0 flex-1 flex-col gap-6 overflow-y-auto p-4 md:flex-row md:overflow-hidden">
      <section aria-label="Collections" className="flex shrink-0 flex-col gap-2 md:w-72 md:min-h-0">
        <h2 className="px-2 text-sm font-medium text-muted">Collections</h2>
        <form
          className="flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (name.trim()) create.mutate(name.trim());
          }}
        >
          <Input aria-label="New collection name" placeholder="New collection" value={name} onChange={(e) => setName(e.target.value)} />
          <Button size="icon" type="submit" aria-label="Create collection" disabled={create.isPending} className="h-9 w-9 shrink-0">
            <Plus className="h-4 w-4" />
          </Button>
        </form>

        {notice && (
          <p role="status" className="text-sm text-amber-700 dark:text-amber-400">
            {notice}{" "}
            <button type="button" className="underline" onClick={() => setNotice(null)}>
              Dismiss
            </button>
          </p>
        )}
        {error && (
          <p role="alert" className="text-sm text-red-700 dark:text-red-400">
            {msg(error)}
          </p>
        )}
        {collections.isPending && (
          <div role="status" aria-label="Loading collections" className="flex flex-col gap-2">
            {[0, 1, 2].map((i) => (
              <div key={i} className="h-8 animate-pulse rounded-lg bg-hover" />
            ))}
          </div>
        )}
        {collections.isError && (
          <p role="alert" className="text-sm text-red-700 dark:text-red-400">
            Could not load collections: {msg(collections.error)}{" "}
            <button type="button" className="underline" onClick={() => void collections.refetch()}>
              Retry
            </button>
          </p>
        )}
        {own?.length === 0 && (
          <p className="px-2 text-sm text-muted">No collections yet. Create one above.</p>
        )}

        <ul className="flex min-h-0 flex-col gap-0.5 overflow-y-auto max-md:max-h-56">
          {own?.map((c) => (
            <li
              key={c.id}
              className={cn(
                "group flex items-center gap-1 rounded-lg pr-1 text-sm",
                c.id === selectedId ? "bg-hover" : "hover:bg-hover",
              )}
            >
              {renamingId === c.id ? (
                <RenameForm
                  initial={c.name}
                  busy={rename.isPending}
                  onSubmit={(n) => rename.mutate({ id: c.id, name: n })}
                  onCancel={() => setRenamingId(null)}
                />
              ) : (
                <button
                  type="button"
                  aria-current={c.id === selectedId ? "true" : undefined}
                  className="flex min-w-0 flex-1 items-center gap-2 px-2.5 py-2 text-left"
                  onClick={() => onSelect(c.id)}
                >
                  <span className="truncate">{c.name}</span>
                  <span className="text-xs text-muted">({c.document_count})</span>
                  {c.sample && <SampleTag />}
                </button>
              )}
              {!c.sample && (
                <span className={reveal}>
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label={`Rename ${c.name}`}
                    title="Rename"
                    onClick={() => {
                      rename.reset();
                      setRenamingId(c.id);
                    }}
                  >
                    <Pencil className="h-3.5 w-3.5" />
                  </Button>
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label={`Delete ${c.name}`}
                    title="Delete"
                    onClick={() => setPending({ kind: "collection", id: c.id, name: c.name })}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </Button>
                </span>
              )}
            </li>
          ))}
        </ul>
      </section>

      <section aria-label="Documents" className="mx-auto flex w-full min-w-0 max-w-3xl flex-col gap-3 md:min-h-0 md:flex-1">
        {selectedId === null ? (
          <p className="m-auto py-8 text-center text-sm text-muted">
            Pick a collection to see its documents, or create one and upload your files.
          </p>
        ) : (
          <>
            <div className="flex flex-wrap items-start gap-2">
              <input
                ref={fileInput}
                type="file"
                accept={ACCEPT}
                multiple
                hidden
                onChange={(e) => {
                  const { accepted, problems } = checkFiles(Array.from(e.target.files ?? []));
                  const said = problems.length ? problems.join(" ") : null;
                  if (demo) setRefused(said);
                  else setNotice(said);
                  if (accepted.length) upload.mutate({ id: selectedId, files: accepted });
                  e.target.value = "";
                }}
              />
              {!current?.sample && (
                <Button size="sm" disabled={upload.isPending} onClick={() => fileInput.current?.click()}>
                  <Upload className="h-3.5 w-3.5" />
                  {upload.isPending ? "Uploading..." : "Upload documents"}
                </Button>
              )}
              {current && !current.sample && (
                <IndexBuildControl
                  key={current.id}
                  collectionId={current.id}
                  indexed={current.active_build_id !== null}
                />
              )}
              <span className="flex-1" />
              {current?.active_build_id ? (
                <Button asChild variant="outline" size="sm">
                  <Link href={newChatHref(current.id)}>Ask</Link>
                </Button>
              ) : (
                current && (
                  <Button variant="outline" size="sm" disabled title="Available once an index build is ready">
                    Ask
                  </Button>
                )
              )}
            </div>
            {!current?.sample && <DemoUploadNote />}
            {demo && (refused || uploadError) && (
              <p role="alert" className="text-sm break-words text-red-700 dark:text-red-400">
                {[refused, uploadError && msg(uploadError)].filter(Boolean).join(" ")}
              </p>
            )}
            {current?.sample && (
              <p className="text-sm text-muted">
                This is a sample that everyone can read. To add your own files, create a collection.
              </p>
            )}
            {current && !current.sample && current.active_build_id === null && (
              <p className="text-sm text-muted">
                Ask is available once an index build is ready. Upload documents, then build the index.
              </p>
            )}
            {all.length > 0 && (
              <div className="flex items-center gap-3">
                <Input
                  type="search"
                  aria-label="Filter documents"
                  placeholder="Filter documents"
                  value={query}
                  onChange={(e) => setFilter({ cid: selectedId, text: e.target.value })}
                />
                <span className="shrink-0 text-sm text-muted tabular-nums" data-testid="document-count">
                  {needle ? `${matching.length} of ${all.length}` : all.length}{" "}
                  {all.length === 1 ? "document" : "documents"}
                </span>
              </div>
            )}
            {documents.isPending && <p className="text-sm text-muted">Loading...</p>}
            {documents.isError && (
              <p role="alert" className="text-sm text-red-700 dark:text-red-400">
                Could not load documents: {msg(documents.error)}
              </p>
            )}
            {documents.data?.items.length === 0 && (
              <p className="text-sm text-muted">No documents yet.</p>
            )}
            {needle !== "" && matching.length === 0 && (
              <p className="text-sm text-muted">No document matches the filter.</p>
            )}
            <ul className="min-h-0 overflow-y-auto max-md:max-h-[60dvh]">
              {matching.map((d) => (
                <li key={d.id} className="group flex items-center gap-2 rounded-lg px-2 py-1 text-sm hover:bg-hover">
                  <FileText className="h-4 w-4 shrink-0 text-muted" />
                  <span className="min-w-0 flex-1 truncate" title={d.filename}>
                    {d.filename}
                  </span>
                  {!current?.sample && (
                    <span className={reveal}>
                      <Button
                        variant="ghost"
                        size="icon"
                        aria-label={`Delete ${d.filename}`}
                        title="Delete"
                        onClick={() =>
                          setPending({ kind: "document", cid: selectedId, id: d.id, name: d.filename })
                        }
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </Button>
                    </span>
                  )}
                </li>
              ))}
            </ul>
          </>
        )}
      </section>

      {pending && (
        <ConfirmDialog
          title={`Delete ${pending.kind} "${pending.name}"?`}
          description={
            pending.kind === "collection"
              ? "Its documents and all its chats are removed from the app too. You cannot undo this here."
              : "The document is removed from the collection. Rebuild the index afterwards."
          }
          busy={remove.isPending || removeDoc.isPending}
          onCancel={() => setPending(null)}
          onConfirm={() =>
            pending.kind === "collection"
              ? remove.mutate(pending.id)
              : removeDoc.mutate({ cid: pending.cid, did: pending.id })
          }
        />
      )}
    </div>
  );
}
