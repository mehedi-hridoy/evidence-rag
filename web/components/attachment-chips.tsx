import { FileText, X } from "lucide-react";
import { detectLang } from "@/lib/lang";

const size = (n: number) =>
  n < 1024 * 1024 ? `${Math.max(1, Math.round(n / 1024))} KB` : `${(n / 1024 / 1024).toFixed(1)} MB`;

/** The files in the composer, and where they will go. */
export function AttachmentChips({
  files,
  target,
  locked,
  added,
  onRemove,
}: {
  files: File[];
  /** Said before anything is uploaded, e.g. "Files will be added to Handbook". */
  target: string;
  /** While sending, the set of files cannot change. */
  locked: boolean;
  /** Already uploaded: removing the chip leaves the document in the collection. */
  added: ReadonlySet<File>;
  onRemove: (file: File) => void;
}) {
  return (
    <div className="flex max-h-32 flex-wrap items-center gap-2 overflow-y-auto">
      <ul aria-label="Attached files" className="contents">
        {files.map((f, i) => (
          <li
            key={`${f.name}:${i}`}
            className="flex max-w-full items-center gap-1.5 rounded-xl border border-line py-1 pr-1 pl-2.5 text-sm"
          >
            <FileText className="h-4 w-4 shrink-0 text-muted" />
            <span lang={detectLang(f.name)} title={f.name} className="max-w-48 truncate">
              {f.name}
            </span>
            <span className="shrink-0 text-xs text-muted">
              {added.has(f) ? "added" : size(f.size)}
            </span>
            <button
              type="button"
              aria-label={`Remove ${f.name}`}
              title="Remove"
              disabled={locked}
              className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-muted hover:bg-hover disabled:opacity-40 focus-visible:outline-2 focus-visible:outline-neutral-500"
              onClick={() => onRemove(f)}
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </li>
        ))}
      </ul>
      <p data-testid="attach-target" className="min-w-0 text-xs break-words text-muted">
        {target}
      </p>
    </div>
  );
}
