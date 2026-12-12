"use client";

import { useQuery } from "@tanstack/react-query";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useState } from "react";
import { getConversation, listCollections } from "@/lib/api";
import type { Source } from "@/lib/chat-model";
import {
  NEW_CHAT,
  chatHref,
  initialSession,
  newChatHref,
  onCreated,
  onParamChange,
} from "@/lib/routes";
import { AppHeader } from "@/components/app-header";
import { ChatPanel } from "@/components/chat-panel";
import { CollectionsSidebar } from "@/components/collections-sidebar";
import { ConversationList } from "@/components/conversation-list";
import type { ActiveSource } from "@/components/message-bubble";
import { SourcePane } from "@/components/source-pane";

/** One mounted thread plus its source pane; remounted via `key` on navigation. */
function Workspace({
  collectionId,
  conversationId,
  indexed,
  onCreated,
}: {
  collectionId: string;
  conversationId: string | null;
  indexed: boolean;
  onCreated: (id: string) => void;
}) {
  const [active, setActive] = useState<ActiveSource | null>(null);
  const [reload, setReload] = useState(0);
  const open = useCallback(
    (messageId: string, source: Source) =>
      setActive((a) =>
        a?.messageId === messageId && a.source.marker === source.marker ? null : { messageId, source },
      ),
    [],
  );
  const doReload = useCallback(() => setReload((n) => n + 1), []);
  return (
    <>
      <ChatPanel
        key={reload}
        collectionId={collectionId}
        conversationId={conversationId}
        indexed={indexed}
        active={active}
        onCreated={onCreated}
        onOpenSource={open}
        onReload={doReload}
      />
      {active && <SourcePane source={active.source} onClose={() => setActive(null)} />}
    </>
  );
}

export function ChatRoute() {
  const router = useRouter();
  const param = String(useParams<{ conversationId: string }>().conversationId);
  const qCollection = useSearchParams().get("collection");
  const isNew = param === NEW_CHAT;
  const routeKey = isNew ? `${NEW_CHAT}:${qCollection ?? ""}` : param;

  const [session, setSession] = useState(() => initialSession(routeKey));
  if (routeKey !== session.param) setSession(onParamChange(session, routeKey));
  const [createdCollection, setCreatedCollection] = useState<string | null>(null);

  const conv = useQuery({
    queryKey: ["conversation", param],
    queryFn: () => getConversation(param),
    enabled: !isNew,
    retry: false,
  });
  const collections = useQuery({ queryKey: ["collections"], queryFn: listCollections });
  const collectionId = isNew
    ? qCollection
    : (conv.data?.collection_id ?? (param === session.created ? createdCollection : null));
  const indexed =
    collections.data?.items.find((c) => c.id === collectionId)?.active_build_id != null;
  const mountedId = session.key.startsWith(`${NEW_CHAT}:`) ? null : session.key;

  const handleCreated = useCallback(
    (id: string) => {
      setSession((s) => onCreated(s, id));
      setCreatedCollection(collectionId);
      // Update the URL without a navigation, so the live stream is not remounted.
      window.history.replaceState(null, "", chatHref(id));
    },
    [collectionId],
  );

  let main;
  if (!isNew && conv.isPending) {
    main = (
      <div role="status" aria-label="Loading conversation" className="flex-1 space-y-3 p-4">
        <div className="h-8 w-1/3 animate-pulse rounded-lg bg-neutral-200 dark:bg-neutral-800" />
        <div className="h-16 w-2/3 animate-pulse rounded-lg bg-neutral-200 dark:bg-neutral-800" />
      </div>
    );
  } else if (!isNew && conv.isError && !collectionId) {
    main = (
      <div role="alert" className="m-auto flex flex-col items-center gap-2 text-sm text-red-900">
        <p>{conv.error instanceof Error ? conv.error.message : "Could not load the conversation."}</p>
        <button type="button" className="underline" onClick={() => void conv.refetch()}>
          Retry
        </button>
      </div>
    );
  } else {
    main = (
      <Workspace
        key={session.key}
        collectionId={collectionId as string}
        conversationId={mountedId}
        indexed={indexed}
        onCreated={handleCreated}
      />
    );
  }
  if (isNew && !collectionId) {
    main = (
      <p className="m-auto text-sm text-neutral-500">Select a collection to start a chat.</p>
    );
  }

  return (
    <div className="flex h-screen flex-col">
      <AppHeader />
      <div className="flex min-h-0 flex-1">
        <CollectionsSidebar
          selectedId={collectionId}
          onSelect={(id) => router.push(id ? newChatHref(id) : "/collections")}
        />
        {collectionId && (
          <ConversationList
            collectionId={collectionId}
            selectedId={isNew ? null : param}
            onSelect={(id) => router.push(id ? chatHref(id) : newChatHref(collectionId))}
          />
        )}
        {main}
      </div>
    </div>
  );
}
