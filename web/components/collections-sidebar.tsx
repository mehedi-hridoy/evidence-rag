"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileText, Pencil, Plus, Trash2, Upload } from "lucide-react";
import { useRef, useState } from "react";
import {
  ApiError,
  createCollection,
  deleteCollection,
  deleteDocument,
  listCollections,
  listDocuments,
  renameCollection,
  uploadDocuments,
} from "@/lib/api";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { IndexBuildControl } from "@/components/index-build-control";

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

export function CollectionsSidebar({
  selectedId,
  onSelect,
}: {
  selectedId: string | null;
  onSelect: (id: string | null) => void;
}) {
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [pending, setPending] = useState<Pending | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  const collections = useQuery({ queryKey: ["collections"], queryFn: listCollections });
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
    mutationFn: deleteCollection,
    onSettled: () => setPending(null),
    onSuccess: (_d, id) => {
      if (id === selectedId) onSelect(null);
      return refresh();
    },
    onError: (e, id) => {
      if (!isNotFound(e)) return;
      if (id === selectedId) onSelect(null);
      return gone("Collection");
    },
  });
  const upload = useMutation({
    mutationFn: (v: { id: string; files: File[] }) => uploadDocuments(v.id, v.files),
    onSuccess: refreshDocs,
  });
  const removeDoc = useMutation({
    mutationFn: (v: { cid: string; did: string }) => deleteDocument(v.cid, v.did),
    onSettled: () => setPending(null),
    onSuccess: refreshDocs,
    onError: (e) => (isNotFound(e) ? gone("Document") : undefined),
  });

  const error = [create, rename, remove, upload, removeDoc]
    .map((m) => m.error)
    .find((e) => e && !isNotFound(e));

  return (
    <aside className="flex w-72 shrink-0 flex-col gap-3 overflow-y-auto border-r border-neutral-200 p-3 dark:border-neutral-800">
      <h2 className="text-sm font-semibold">Collections</h2>
      <form
        className="flex gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim()) create.mutate(name.trim());
        }}
      >
        <Input placeholder="New collection" value={name} onChange={(e) => setName(e.target.value)} />
        <Button size="icon" type="submit" aria-label="Create collection" disabled={create.isPending}>
          <Plus className="h-4 w-4" />
        </Button>
      </form>

      {notice && (
        <p role="status" className="text-xs text-amber-600">
          {notice}{" "}
          <button type="button" className="underline" onClick={() => setNotice(null)}>
            Dismiss
          </button>
        </p>
      )}
      {error && (
        <p role="alert" className="text-xs text-red-600">
          {msg(error)}
        </p>
      )}
      {collections.isPending && (
        <div role="status" aria-label="Loading collections" className="flex flex-col gap-1">
          {[0, 1, 2].map((i) => (
            <div key={i} className="h-6 animate-pulse rounded bg-neutral-200 dark:bg-neutral-800" />
          ))}
        </div>
      )}
      {collections.isError && (
        <p role="alert" className="text-xs text-red-600">
          Could not load collections: {msg(collections.error)}{" "}
          <button type="button" className="underline" onClick={() => void collections.refetch()}>
            Retry
          </button>
        </p>
      )}
      {collections.data?.items.length === 0 && (
        <p className="text-xs text-neutral-500">No collections yet. Create one above.</p>
      )}

      <ul className="flex flex-col gap-1">
        {collections.data?.items.map((c) => (
          <li key={c.id}>
            <div
              className={cn(
                "group flex items-center gap-1 rounded-md px-2 py-1 text-sm",
                c.id === selectedId ? "bg-neutral-100 dark:bg-neutral-800" : "hover:bg-neutral-50 dark:hover:bg-neutral-900",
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
                <button className="flex-1 truncate text-left" onClick={() => onSelect(c.id)}>
                  {c.name}
                  <span className="ml-1 text-xs text-neutral-500">({c.document_count})</span>
                </button>
              )}
              <Button
                variant="ghost"
                size="icon"
                aria-label={`Rename ${c.name}`}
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
                onClick={() => setPending({ kind: "collection", id: c.id, name: c.name })}
              >
                <Trash2 className="h-3.5 w-3.5" />
              </Button>
            </div>

            {c.id === selectedId && (
              <div className="mt-1 ml-2 flex flex-col gap-1 border-l border-neutral-200 pl-2 dark:border-neutral-800">
                <input
                  ref={fileInput}
                  type="file"
                  accept=".md,.txt,.pdf"
                  multiple
                  hidden
                  onChange={(e) => {
                    const files = Array.from(e.target.files ?? []);
                    if (files.length) upload.mutate({ id: c.id, files });
                    e.target.value = "";
                  }}
                />
                <Button
                  variant="outline"
                  size="sm"
                  disabled={upload.isPending}
                  onClick={() => fileInput.current?.click()}
                >
                  <Upload className="h-3.5 w-3.5" />
                  {upload.isPending ? "Uploading..." : "Upload documents"}
                </Button>
                <IndexBuildControl collectionId={c.id} indexed={c.active_build_id !== null} />
                {documents.isPending && <p className="text-xs text-neutral-500">Loading...</p>}
                {documents.isError && (
                  <p role="alert" className="text-xs text-red-600">
                    Could not load documents: {msg(documents.error)}
                  </p>
                )}
                {documents.data?.items.length === 0 && (
                  <p className="text-xs text-neutral-500">No documents yet.</p>
                )}
                {documents.data?.items.map((d) => (
                  <div key={d.id} className="flex items-center gap-1 text-xs">
                    <FileText className="h-3.5 w-3.5 shrink-0" />
                    <span className="flex-1 truncate" title={d.filename}>
                      {d.filename}
                    </span>
                    <Button
                      variant="ghost"
                      size="icon"
                      aria-label={`Delete ${d.filename}`}
                      onClick={() =>
                        setPending({ kind: "document", cid: c.id, id: d.id, name: d.filename })
                      }
                    >
                      <Trash2 className="h-3 w-3" />
                    </Button>
                  </div>
                ))}
              </div>
            )}
          </li>
        ))}
      </ul>
      {pending && (
        <ConfirmDialog
          title={`Delete ${pending.kind} "${pending.name}"?`}
          description={
            pending.kind === "collection"
              ? "The collection must be empty. This cannot be undone."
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
    </aside>
  );
}
