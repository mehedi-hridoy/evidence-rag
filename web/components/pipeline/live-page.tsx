"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { listAllCollections } from "@/lib/api";
import { detectLang } from "@/lib/lang";
import { chatHref, traceHref } from "@/lib/routes";
import { loadLatestAnswer, useAsk } from "@/lib/use-pipeline";
import { COLLECTION_KEY, useStored } from "@/lib/use-stored";
import { AppShell } from "@/components/app-shell";
import { defaultCollection } from "@/components/chat-route";
import { CollectionPicker } from "@/components/collection-picker";
import { Composer } from "@/components/composer";
import { Button } from "@/components/ui/button";
import { ErrorNotice } from "@/components/workbench/common";
import { PipelineView } from "./pipeline-view";
import { Replay } from "./replay";

/** Watch a question go through the system. Until one is asked, the last chat answer is replayed. */
export function LivePage() {
  const collections = useQuery({ queryKey: ["collections", "all"], queryFn: listAllCollections });
  const latest = useQuery({
    queryKey: ["wb", "latest-answer"],
    queryFn: loadLatestAnswer,
    staleTime: Infinity, // a new object would start the replay again
    refetchOnMount: "always",
    refetchOnWindowFocus: false,
  });
  const [stored, setStored] = useStored(COLLECTION_KEY);
  const [question, setQuestion] = useState("");
  const { live, busy, stopping, error, traceId, conversationId, ask, stop } = useAsk();
  const usable = (collections.data ?? []).filter((c) => c.active_build_id !== null);
  const collectionId = defaultCollection(usable, stored);

  const submit = async () => {
    const text = question.trim();
    if (!text || !collectionId) return;
    setQuestion("");
    if (!(await ask(text, collectionId))) setQuestion(text);
  };

  const replay = latest.data;
  return (
    <AppShell title="How it works">
      <div className="min-w-0 flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-6xl px-4 pt-2 pb-12">
          <div className="mx-auto mb-10 max-w-3xl">
            <Composer
              value={question}
              onChange={setQuestion}
              onSubmit={() => void submit()}
              onStop={() => void stop()}
              busy={busy}
              stopping={stopping}
              ready={collectionId !== null}
              loading={collections.isPending}
              autoFocus={false}
              footer={
                <CollectionPicker collections={usable} selectedId={collectionId} onSelect={(id) => id && setStored(id)} />
              }
            />
            <p className="mt-2 px-3 text-sm text-muted">
              {collections.isSuccess && usable.length === 0 ? (
                <>
                  First <Link className="underline" href="/collections">add a document</Link>, then ask about it here.
                </>
              ) : (
                "Ask something and watch every step happen."
              )}
            </p>
            {(error || collections.isError) && (
              <div className="mt-3">
                {error ? (
                  <p role="alert" className="px-3 text-sm text-red-700 dark:text-red-400">{error}</p>
                ) : (
                  <ErrorNotice error={collections.error} />
                )}
              </div>
            )}
          </div>

          {live ? (
            <section>
              <p role="status" className="sr-only">
                {live.stage === "done" ? "The answer is finished." : "Working on the answer."}
              </p>
              <div className="mb-6 flex flex-wrap items-start justify-between gap-3">
                <p className="min-w-0 text-xl font-semibold text-balance break-words" lang={detectLang(live.question)}>
                  {live.question}
                </p>
                <div className="flex gap-2">
                  {!busy && conversationId && (
                    <Button asChild variant="outline" size="sm">
                      <Link href={chatHref(conversationId)}>Continue in chat</Link>
                    </Button>
                  )}
                  {!busy && traceId && (
                    <Button asChild variant="outline" size="sm">
                      <Link href={traceHref(traceId)}>All recorded data</Link>
                    </Button>
                  )}
                </div>
              </div>
              <PipelineView p={live} />
            </section>
          ) : (
            replay && (
              <Replay
                key={replay.trace.id}
                full={replay.pipeline}
                note="Your last question, replayed faster than it happened. The times shown are the recorded ones."
                actions={
                  <Button asChild variant="outline" size="sm">
                    <Link href={traceHref(replay.trace.id)}>All recorded data</Link>
                  </Button>
                }
              />
            )
          )}
          {!live && latest.isPending && (
            <p role="status" className="text-center text-sm text-muted">Loading your last question...</p>
          )}
        </div>
      </div>
    </AppShell>
  );
}
