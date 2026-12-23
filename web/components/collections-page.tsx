"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { listCollections } from "@/lib/api";
import { AppShell } from "@/components/app-shell";
import { CollectionsManager } from "@/components/collections-manager";

export function CollectionsPage() {
  const [selected, setSelected] = useState<string | null>(null);
  const collections = useQuery({ queryKey: ["collections"], queryFn: listCollections });
  const current = collections.data?.items.find((c) => c.id === selected);
  return (
    <AppShell title={current ? `Documents / ${current.name}` : "Documents"}>
      <CollectionsManager selectedId={selected} onSelect={setSelected} />
    </AppShell>
  );
}
