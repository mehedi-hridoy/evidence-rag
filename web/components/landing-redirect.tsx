"use client";

import { useQuery } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { listConversations } from "@/lib/api";
import { landingPath } from "@/lib/routes";

/** "/" -> latest conversation, or the collections page when there is none. */
export function LandingRedirect() {
  const router = useRouter();
  const q = useQuery({ queryKey: ["landing"], queryFn: () => listConversations(null, 1), retry: false });
  useEffect(() => {
    if (q.isSuccess && q.isFetchedAfterMount) router.replace(landingPath(q.data.items[0]));
  }, [q.isSuccess, q.isFetchedAfterMount, q.data, router]);
  if (q.isError) {
    return (
      <div role="alert" className="m-auto flex flex-col items-center gap-2 p-8 text-sm text-red-900">
        <p>{q.error instanceof Error ? q.error.message : "Could not load conversations."}</p>
        <button type="button" className="underline" onClick={() => void q.refetch()}>
          Retry
        </button>
      </div>
    );
  }
  return <p className="m-auto p-8 text-sm text-neutral-500">Loading...</p>;
}
