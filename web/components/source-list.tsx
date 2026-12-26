import { splitCitations, type Source } from "@/lib/chat-model";

/** The files an answer cites, each with the chapter and page of its passages. */
export function SourceList({ text, sources, onOpen }: { text: string; sources: Record<string, Source>; onOpen: (s: Source) => void }) {
  const files = new Map<string, Source[]>();
  for (const marker of new Set(splitCitations(text).flatMap((p) => (p.kind === "cite" ? p.markers : [])))) {
    const s = Object.hasOwn(sources, marker) ? sources[marker] : undefined;
    if (!s?.filename || s.document_id === null || !s.location) continue;
    files.set(s.filename, [...(files.get(s.filename) ?? []), s]);
  }
  if (files.size === 0) return null;
  return (
    <ul aria-label="Sources" className="mt-3 space-y-1 text-sm text-muted">
      {[...files].map(([name, cited]) => (
        <li key={name} className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
          <span className="break-all">{name}</span>
          {cited.map((s) => (
            <button
              key={s.marker}
              type="button"
              className="text-left underline decoration-line underline-offset-4 hover:text-foreground focus-visible:outline-2 focus-visible:outline-neutral-500"
              onClick={() => onOpen(s)}
            >
              {s.marker}: {s.location}
            </button>
          ))}
        </li>
      ))}
    </ul>
  );
}
