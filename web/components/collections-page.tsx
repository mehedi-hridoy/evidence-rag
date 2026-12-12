"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { listCollections } from "@/lib/api";
import { newChatHref } from "@/lib/routes";
import { Button } from "@/components/ui/button";
import { AppHeader } from "@/components/app-header";
import { CollectionsSidebar } from "@/components/collections-sidebar";

export function CollectionsPage() {
  const [selected, setSelected] = useState<string | null>(null);
  const collections = useQuery({ queryKey: ["collections"], queryFn: listCollections });
  const current = collections.data?.items.find((c) => c.id === selected);
  return (
    <div className="flex h-screen flex-col">
      <AppHeader />
      <div className="flex min-h-0 flex-1">
        <CollectionsSidebar selectedId={selected} onSelect={setSelected} />
        <main className="flex flex-1 flex-col items-center justify-center gap-3 p-8 text-sm text-neutral-500">
          {current ? (
            <>
              <p>
                <strong className="text-neutral-900 dark:text-neutral-100">{current.name}</strong>:{" "}
                {current.document_count} document(s),{" "}
                {current.active_build_id ? "indexed" : "not indexed yet"}.
              </p>
              {current.active_build_id ? (
                <Link href={newChatHref(current.id)} className="underline">
                  Ask
                </Link>
              ) : (
                <>
                  <Button size="sm" disabled aria-disabled>
                    Ask
                  </Button>
                  <p>Ask is available once an index build is ready. Upload documents, then build the index.</p>
                </>
              )}
            </>
          ) : (
            <p>Select or create a collection, upload Markdown files and build the index.</p>
          )}
        </main>
      </div>
    </div>
  );
}
