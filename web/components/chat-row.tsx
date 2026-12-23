"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useRef, useState } from "react";
import { ApiError, deleteConversation, renameConversation, type Conversation } from "@/lib/api";
import { detectLang } from "@/lib/lang";
import { chatHref, newChatPath } from "@/lib/routes";
import { cn } from "@/lib/utils";
import { ChatMenu } from "@/components/chat-menu";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";

export const UNTITLED = "New chat";

/** One chat of the sidebar: the link, or the rename field, and its menu. */
export function ChatRow({
  chat,
  selected,
  onNavigate,
}: {
  chat: Conversation;
  selected: boolean;
  onNavigate: () => void;
}) {
  const qc = useQueryClient();
  const titleId = useId();
  const menuButton = useRef<HTMLButtonElement>(null);
  const [editing, setEditing] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const rename = useMutation({
    mutationFn: (title: string) => renameConversation(chat.id, title),
    onSuccess: () =>
      Promise.all([
        qc.invalidateQueries({ queryKey: ["conversations"] }),
        qc.invalidateQueries({ queryKey: ["conversation", chat.id] }),
      ]),
  });
  const title = (rename.isPending ? rename.variables : chat.title) ?? UNTITLED;
  const focusMenu = () => setTimeout(() => menuButton.current?.focus());

  return (
    <li>
      <div
        className={cn(
          "group flex items-center rounded-lg hover:bg-hover",
          selected && "bg-hover",
        )}
      >
        {editing ? (
          <RenameField
            initial={chat.title ?? ""}
            onDone={(next, byKeyboard) => {
              setEditing(false);
              if (next !== null && next !== chat.title) rename.mutate(next);
              if (byKeyboard) focusMenu();
            }}
          />
        ) : (
          <>
            <Link
              id={titleId}
              href={chatHref(chat.id)}
              lang={detectLang(title)}
              title={title}
              aria-current={selected ? "page" : undefined}
              className="min-w-0 flex-1 truncate rounded-lg px-2.5 py-2 text-sm focus-visible:outline-2 focus-visible:outline-neutral-500"
              onClick={onNavigate}
            >
              {title}
            </Link>
            <ChatMenu
              buttonRef={menuButton}
              describedBy={titleId}
              alwaysVisible={selected}
              onRename={() => setEditing(true)}
              onDelete={() => setDeleting(true)}
            />
          </>
        )}
      </div>
      {rename.isError && (
        <p role="alert" className="px-2.5 text-xs text-red-700 dark:text-red-400">
          Could not rename: {rename.error.message}
        </p>
      )}
      {deleting && (
        <DeleteChat
          id={chat.id}
          title={title}
          open={selected}
          onClose={(deleted) => {
            setDeleting(false);
            if (!deleted) focusMenu();
            else if (selected) onNavigate();
          }}
        />
      )}
    </li>
  );
}

/** Enter or leaving the field saves; Escape or a blank title keeps the old one. */
function RenameField({
  initial,
  onDone,
}: {
  initial: string;
  onDone: (title: string | null, byKeyboard: boolean) => void;
}) {
  const [value, setValue] = useState(initial);
  const done = useRef(false); // Enter or Escape unmounts the field, which may also blur it
  const finish = (save: boolean, byKeyboard: boolean) => {
    if (done.current) return;
    done.current = true;
    onDone(save && value.trim() ? value.trim() : null, byKeyboard);
  };
  return (
    <input
      aria-label="Chat title"
      autoFocus
      maxLength={200}
      lang={detectLang(value)}
      value={value}
      onChange={(e) => setValue(e.target.value)}
      onFocus={(e) => e.target.select()}
      onBlur={() => finish(true, false)}
      onKeyDown={(e) => {
        if (e.nativeEvent.isComposing) return; // Enter that commits an input method
        if (e.key !== "Enter" && e.key !== "Escape") return;
        e.preventDefault();
        e.stopPropagation(); // Escape must not also close the phone drawer
        finish(e.key === "Enter", true);
      }}
      className="my-0.5 min-w-0 flex-1 rounded-md border border-line bg-background px-2 py-1.5 text-sm outline-2 -outline-offset-2 outline-neutral-500"
    />
  );
}

/** Mounted only while asking, so the rest of the sidebar needs no router. */
function DeleteChat({
  id,
  title,
  open,
  onClose,
}: {
  id: string;
  title: string;
  /** The chat on screen: deleting it goes to a new chat. */
  open: boolean;
  onClose: (deleted: boolean) => void;
}) {
  const qc = useQueryClient();
  const router = useRouter();
  const remove = useMutation({
    mutationFn: async () => {
      try {
        await deleteConversation(id);
      } catch (err) {
        if (!(err instanceof ApiError && err.notFound)) throw err; // already gone
      }
    },
    onSuccess: () => {
      onClose(true);
      if (open) router.push(newChatPath);
      // Stale, not refetched: the open thread would flash "not found" before it is replaced.
      void qc.invalidateQueries({ queryKey: ["conversation", id], refetchType: "none" });
      void qc.invalidateQueries({ queryKey: ["conversations"] });
    },
  });
  return (
    <ConfirmDialog
      title="Delete chat?"
      description={
        remove.isError
          ? `Could not delete: ${remove.error.message}`
          : `"${title}" will be removed from your chats. You cannot undo this.`
      }
      busy={remove.isPending}
      onConfirm={() => remove.mutate()}
      onCancel={() => onClose(false)}
    />
  );
}
