"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { getConversation, listCollections, type Collection } from "@/lib/api";
import { ownCollections } from "@/lib/collections";
import type { Source } from "@/lib/chat-model";
import { NEW_CHAT, chatHref, initialSession, newChatHref, onCreated, onParamChange } from "@/lib/routes";
import { COLLECTION_KEY, readStored, writeStored } from "@/lib/use-stored";
import { AppShell } from "@/components/app-shell";
import { ChatPanel, type ChatPanelProps } from "@/components/chat-panel";
import type { ActiveSource } from "@/components/message-bubble";
import { SourcePane } from "@/components/source-pane";

/** One mounted thread plus its source pane; remounted via `key` on navigation. */
function Workspace({
  conversationId,
  ...panel
}: Omit<ChatPanelProps, "active" | "onOpenSource" | "onReload">) {
  // Read at mount and on reload only: changing it mid-stream would restart the load effect.
  const [mountId, setMountId] = useState(conversationId);
  const [active, setActive] = useState<ActiveSource | null>(null);
  const [reload, setReload] = useState(0);
  const open = useCallback(
    (messageId: string, source: Source) =>
      setActive((a) =>
        a?.messageId === messageId && a.source.marker === source.marker ? null : { messageId, source },
      ),
    [],
  );
  const close = useCallback(() => setActive(null), []);
  const doReload = useCallback(() => {
    setMountId(conversationId);
    setReload((n) => n + 1);
  }, [conversationId]);
  return (
    <>
      <ChatPanel
        {...panel}
        key={reload}
        conversationId={mountId}
        active={active}
        onOpenSource={open}
        onReload={doReload}
      />
      {active && <SourcePane source={active.source} onClose={close} />}
    </>
  );
}

/** The collection a new chat starts with: the last one used, else the first with an index. */
export function defaultCollection(items: Collection[], lastUsed: string | null): string | null {
  const pick =
    items.find((c) => c.id === lastUsed) ??
    items.find((c) => c.active_build_id !== null) ??
    items[0];
  return pick?.id ?? null;
}

export function ChatRoute() {
  // The pathname (unlike useParams) follows history.replaceState after a conversation is created.
  const pathname = usePathname() ?? "";
  const param = decodeURIComponent(pathname.split("/").filter(Boolean)[1] ?? NEW_CHAT);
  const qCollection = useSearchParams().get("collection");
  const isNew = param === NEW_CHAT;
  const routeKey = isNew ? `${NEW_CHAT}:${qCollection ?? ""}` : param;

  const [session, setSession] = useState(() => initialSession(routeKey));
  if (routeKey !== session.param) setSession(onParamChange(session, routeKey));
  const [createdCollection, setCreatedCollection] = useState<string | null>(null);
  // Picking a collection for a new chat must not remount the thread (and lose the typed text).
  const [picked, setPicked] = useState<{ mount: number; id: string } | null>(null);
  // Read once per thread: another tab must not change the collection of an unsent chat. Nothing
  // depends on it until the collections load, so the server's null cannot mismatch.
  const [lastUsed, setLastUsed] = useState(() => ({
    mount: session.mount,
    id: readStored(COLLECTION_KEY),
  }));
  if (lastUsed.mount !== session.mount) {
    setLastUsed({ mount: session.mount, id: readStored(COLLECTION_KEY) });
  }
  const mount = session.mount;
  const currentMount = useRef(mount);
  useEffect(() => {
    currentMount.current = mount;
  }, [mount]);

  // Also while the address still names the chat that this one was started from.
  const justCreated = !isNew && session.created !== null;
  const conv = useQuery({
    queryKey: ["conversation", param],
    queryFn: () => getConversation(param),
    enabled: !isNew && !justCreated,
    retry: false,
  });
  const collections = useQuery({ queryKey: ["collections"], queryFn: listCollections });
  const items = collections.data?.items ?? [];
  const own = ownCollections(items); // a new chat; an old one may still be about a test set
  // A link or Back can name a collection that was deleted since. Judged only on a fresh, whole list.
  const whole = collections.isSuccess && !collections.isFetching && !collections.data.next_cursor;
  const linked = whole && !own.some((c) => c.id === qCollection) ? null : qCollection;
  const newId =
    (picked?.mount === mount ? picked.id : null) ??
    linked ??
    defaultCollection(own, lastUsed.id);
  const collectionId = isNew
    ? newId
    : (justCreated ? createdCollection : (conv.data?.collection_id ?? null));
  const collection = items.find((c) => c.id === collectionId);
  const indexed = collection?.active_build_id != null;
  const mountedId =
    session.created ?? (session.key.startsWith(`${NEW_CHAT}:`) ? null : session.key);

  const handleCreated = useCallback(
    (id: string, used: string | null = collectionId) => {
      // A first send still in flight when the reader left must not pull them back.
      if (currentMount.current !== mount) return;
      setSession((s) => onCreated(s, id));
      setCreatedCollection(used);
      if (used) writeStored(COLLECTION_KEY, used);
      // Update the URL without a navigation, so the live stream is not remounted.
      window.history.replaceState(null, "", chatHref(id));
    },
    [collectionId, mount],
  );

  const documentsLink = (
    <Link href="/collections" className="underline">
      Documents
    </Link>
  );
  let notice: React.ReactNode = null;
  if (collections.isError) {
    notice = (
      <span role="alert">
        Could not load collections: {collections.error.message}{" "}
        <button type="button" className="underline" onClick={() => void collections.refetch()}>
          Retry
        </button>
      </span>
    );
  } else if (collections.isSuccess && isNew && own.length === 0) {
    notice = <>No collections yet. Attach files here, or add them on the {documentsLink} page.</>;
  } else if (collection?.sample && !indexed) {
    notice = <>This sample is not ready yet. Attach a file, or pick another collection.</>;
  } else if (collections.isSuccess && collection && !indexed) {
    notice = <>This collection has no index yet. Attach a file, or build it on the {documentsLink} page.</>;
  }

  let main;
  if (!isNew && !justCreated && conv.isPending) {
    main = (
      <div role="status" aria-label="Loading conversation" className="mx-auto w-full max-w-3xl space-y-4 px-4 py-6">
        <div className="ml-auto h-10 w-1/3 animate-pulse rounded-3xl bg-hover" />
        <div className="h-20 animate-pulse rounded-lg bg-hover" />
      </div>
    );
  } else if (!isNew && !justCreated && !collectionId && conv.isError && "status" in conv.error && conv.error.status === 404) {
    // Trying again cannot help: it was deleted, or the link is another person's.
    main = (
      <div role="alert" className="m-auto flex flex-col items-center gap-2 p-4 text-sm">
        <p>This chat is not here. It was deleted, or it belongs to someone else.</p>
        <Link href={`/chat/${NEW_CHAT}`} className="underline">
          New chat
        </Link>
      </div>
    );
  } else if (!isNew && !justCreated && conv.isError && !collectionId) {
    main = (
      <div role="alert" className="m-auto flex flex-col items-center gap-2 p-4 text-sm">
        <p>{conv.error instanceof Error ? conv.error.message : "Could not load the conversation."}</p>
        <button type="button" className="underline" onClick={() => void conv.refetch()}>
          Retry
        </button>
      </div>
    );
  } else {
    main = (
      <Workspace
        key={`${session.key}#${mount}`}
        collectionId={collectionId ?? ""}
        conversationId={mountedId}
        indexed={indexed}
        loading={collections.isPending}
        onCreated={handleCreated}
        notice={notice}
        collectionName={collection?.name}
        sample={collection?.sample}
        // Native history: Next follows it, and the new chat mounts on that collection.
        onOwnCollection={(id) => window.history.pushState(null, "", newChatHref(id))}
        newChat={
          isNew
            ? {
                collections: own,
                selectedId: collectionId,
                chosen: picked?.mount === mount || linked !== null,
                onSelect: (id) => {
                  setPicked({ mount, id });
                  writeStored(COLLECTION_KEY, id);
                },
              }
            : undefined
        }
      />
    );
  }

  return (
    <AppShell title={isNew ? undefined : collection?.name} selectedId={isNew ? null : param}>
      {main}
    </AppShell>
  );
}
