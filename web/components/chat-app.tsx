"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { listCollections } from "@/lib/api";
import { ChatPanel } from "@/components/chat-panel";
import { CollectionsSidebar } from "@/components/collections-sidebar";
import { ConversationList } from "@/components/conversation-list";

interface Session {
  collectionId: string | null;
  conversationId: string | null;
  /** Bumps when the user switches conversation, remounting the panel. */
  nonce: number;
}

export function ChatApp() {
  const [s, setS] = useState<Session>({ collectionId: null, conversationId: null, nonce: 0 });
  // Shares the sidebar's cache entry; tells the panel whether the collection has an index.
  const collections = useQuery({ queryKey: ["collections"], queryFn: listCollections });
  const indexed =
    collections.data?.items.find((c) => c.id === s.collectionId)?.active_build_id != null;
  return (
    <div className="flex h-screen flex-col">
      <header className="flex items-center justify-between border-b border-neutral-200 px-4 py-2 dark:border-neutral-800">
        <h1 className="text-sm font-semibold">EvidenceRAG</h1>
        <Link href="/workbench" className="text-sm underline">
          Workbench
        </Link>
      </header>
      <div className="flex min-h-0 flex-1">
        <CollectionsSidebar
          selectedId={s.collectionId}
          onSelect={(id) =>
            setS((p) => ({ collectionId: id, conversationId: null, nonce: p.nonce + 1 }))
          }
        />
        {s.collectionId && (
          <ConversationList
            collectionId={s.collectionId}
            selectedId={s.conversationId}
            onSelect={(id) => setS((p) => ({ ...p, conversationId: id, nonce: p.nonce + 1 }))}
          />
        )}
        <ChatPanel
          key={`${s.collectionId ?? "none"}:${s.nonce}`}
          collectionId={s.collectionId}
          conversationId={s.conversationId}
          indexed={indexed}
          // Created by the first send: track it without remounting the live stream.
          onCreated={(id) => setS((p) => ({ ...p, conversationId: id }))}
        />
      </div>
    </div>
  );
}
