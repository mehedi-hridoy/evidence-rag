"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { deleteMyData } from "@/lib/api";
import { COLLECTION_KEY, writeStored } from "@/lib/use-stored";
import { clearVisitor } from "@/lib/visitor";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";

/** Demo only: erases everything of this visitor, then `onDeleted` goes back to the welcome page. */
export function DeleteMyData({ onDeleted }: { onDeleted: () => void }) {
  const qc = useQueryClient();
  const [asking, setAsking] = useState(false);
  const opener = useRef<HTMLButtonElement>(null);
  const erase = useMutation({
    mutationFn: deleteMyData,
    onSuccess: () => {
      clearVisitor();
      writeStored(COLLECTION_KEY, "");
      onDeleted();
      qc.clear();
    },
  });
  return (
    <>
      <button
        ref={opener}
        type="button"
        className="self-start rounded-lg px-2.5 py-2 text-xs text-muted hover:bg-hover focus-visible:outline-2 focus-visible:outline-neutral-500"
        onClick={() => {
          erase.reset();
          setAsking(true);
        }}
      >
        Delete my data
      </button>
      {asking && (
        <ConfirmDialog
          title="Delete my data?"
          description="Your files, collections and chats disappear now and are erased from the server soon after. You cannot undo this."
          error={erase.isError ? `Could not delete your data: ${erase.error.message}` : undefined}
          busy={erase.isPending}
          onConfirm={() => erase.mutate()}
          onCancel={() => {
            setAsking(false);
            setTimeout(() => opener.current?.focus());
          }}
        />
      )}
    </>
  );
}
