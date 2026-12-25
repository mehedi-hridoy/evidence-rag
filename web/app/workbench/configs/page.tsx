"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Empty, ErrorNotice, Loading, Page, TABLE, TD, TableScroll, TH, fmtDate } from "@/components/workbench/common";
import { createPipelineConfig, listPipelineConfigs } from "@/lib/workbench-api";

export default function ConfigsPage() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["wb", "configs"], queryFn: listPipelineConfigs });
  const [name, setName] = useState("");
  const [text, setText] = useState('{\n  "retriever": "hybrid"\n}');
  const [parseError, setParseError] = useState<string | null>(null);
  const create = useMutation({
    mutationFn: (body: Record<string, unknown>) => createPipelineConfig(name.trim(), body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["wb", "configs"] }),
  });
  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    try {
      const body = JSON.parse(text);
      if (body === null || typeof body !== "object" || Array.isArray(body)) throw new Error("Body must be a JSON object");
      setParseError(null);
      create.mutate(body as Record<string, unknown>);
    } catch (err) {
      setParseError(err instanceof Error ? err.message : "Invalid JSON");
    }
  };
  return (
    <Page current="/workbench/configs" title="Pipeline configs">
      <form onSubmit={submit} className="mb-6 max-w-xl space-y-2">
        <Input aria-label="Config name" placeholder="name, e.g. hybrid-60" value={name} onChange={(e) => setName(e.target.value)} required />
        <textarea
          aria-label="Config body (JSON)"
          className="h-32 w-full rounded-md border border-neutral-300 bg-transparent p-2 font-mono text-xs dark:border-neutral-700"
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        <Button type="submit" disabled={create.isPending || !name.trim()}>
          {create.isPending ? "Creating..." : "Create config"}
        </Button>
        {parseError && (
          <p role="alert" className="text-sm text-red-700 dark:text-red-400">
            {parseError}
          </p>
        )}
        {create.isError && <ErrorNotice error={create.error} />}
        {create.isSuccess && <p className="text-sm">Saved config {create.data.name} ({create.data.config_hash.slice(0, 8)}).</p>}
      </form>
      {q.isPending && <Loading what="configs" />}
      {q.isError && <ErrorNotice error={q.error} />}
      {q.data && q.data.items.length === 0 && <Empty>No configs yet.</Empty>}
      {q.data && q.data.items.length > 0 && (
        <TableScroll label="Pipeline configs">
        <table className={TABLE}>
          <thead>
            <tr>
              {["Name", "Hash", "Retriever", "Created", "Settings"].map((h) => (
                <th key={h} className={TH}>
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {q.data.items.map((c) => (
              <tr key={c.id}>
                <td className={TD}>{c.name}</td>
                <td className={TD}>{c.config_hash.slice(0, 8)}</td>
                <td className={TD}>{String(c.body.retriever ?? "-")}</td>
                <td className={`${TD} whitespace-nowrap`}>{fmtDate(c.created_at)}</td>
                <td className={TD}>
                  <details>
                    <summary className="cursor-pointer text-muted">Show JSON</summary>
                    <pre className="mt-1 text-xs whitespace-pre-wrap break-words">{JSON.stringify(c.body, null, 2)}</pre>
                  </details>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        </TableScroll>
      )}
    </Page>
  );
}
