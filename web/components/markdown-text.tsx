"use client";

import {
  Component,
  createContext,
  memo,
  useContext,
  useMemo,
  type ComponentProps,
  type ReactNode,
} from "react";
import Markdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { remarkCitations, type Source } from "@/lib/chat-model";
import { cn } from "@/lib/utils";

const chipClass =
  "mx-0.5 inline-block rounded-full bg-evidence px-1.5 align-baseline text-xs font-medium leading-5 text-evidence-ink hover:ring-1 hover:ring-evidence-ink focus-visible:outline-2 focus-visible:outline-neutral-500";

type MdNode = { type: string; url?: string; value?: string; children?: MdNode[] };
const MAX_DEPTH = 40;

/**
 * Runs BEFORE remarkCitations. Model output can write `[x](cite:c1)` itself; only markers the app
 * generates from `[cN]` text may become chips, so author-written `cite:` links are unwrapped to
 * their text. Also caps nesting depth so hostile output cannot overflow the recursive render.
 */
export function remarkSanitizeModelOutput() {
  const isCite = (n: MdNode) => /^cite:/i.test((n.url ?? "").trim());
  const walk = (node: MdNode, depth: number) => {
    if (!node.children) return;
    const next: MdNode[] = [];
    for (const child of node.children) {
      if (child.type === "definition" && isCite(child)) continue;
      if (depth >= MAX_DEPTH && child.children) {
        next.push({ type: "text", value: "[nested content omitted]" });
        continue;
      }
      walk(child, depth + 1);
      if (child.type === "link" && isCite(child)) next.push(...(child.children ?? []));
      else next.push(child);
    }
    node.children = next;
  };
  return (tree: MdNode) => walk(tree, 0);
}

const isChip = (n: MdNode | undefined) => n?.type === "link" && !!n.url?.startsWith("cite:");

/**
 * Runs AFTER remarkCitations. Models write "[c1], [c3]", which would leave commas between the chips
 * that wrap onto their own line. Only a comma with a chip on both sides is dropped, at render time.
 */
function remarkJoinCitations() {
  const walk = (node: MdNode) => {
    node.children?.forEach((child, i, all) => {
      if (child.type !== "text") walk(child);
      else if (/^\s*,\s*$/.test(child.value ?? "") && isChip(all[i - 1]) && isChip(all[i + 1])) {
        child.value = " ";
      }
    });
  };
  return walk;
}

const REMARK = [remarkGfm, remarkSanitizeModelOutput, remarkCitations, remarkJoinCitations];
const MARKER = /^c\d+$/;

/** Falls back to plain text if rendering throws (e.g. stack overflow on hostile input). */
class RenderGuard extends Component<
  { fallback: string; children: ReactNode },
  { failed: boolean }
> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  componentDidUpdate(prev: { fallback: string }) {
    if (this.state.failed && prev.fallback !== this.props.fallback) this.setState({ failed: false });
  }
  render() {
    return this.state.failed ? (
      <p className="my-1 whitespace-pre-wrap break-words">{this.props.fallback}</p>
    ) : (
      this.props.children
    );
  }
}
// Images would let injected output exfiltrate data via a URL; render nothing instead.
const DISALLOWED = ["img"];
// Keep our `cite:` links; everything else goes through a conservative allow-list.
const urlTransform = (url: string) =>
  url.startsWith("cite:") || /^(https?:|mailto:|#|\/(?!\/))/i.test(url) ? url : "";

interface Citations {
  sources: Record<string, Source>;
  activeMarker: string | null;
  onOpenSource: (source: Source) => void;
}

const CitationContext = createContext<Citations>({
  sources: {},
  activeMarker: null,
  onOpenSource: () => {},
});

/** A citation chip for our own `cite:` links, an ordinary external link otherwise. */
function Anchor({ href, children }: ComponentProps<"a">) {
  const { sources, activeMarker, onOpenSource } = useContext(CitationContext);
  if (href?.startsWith("cite:")) {
    const marker = href.slice(5);
    const src = MARKER.test(marker) && Object.hasOwn(sources, marker) ? sources[marker] : undefined;
    const resolvable = !!src && src.document_id !== null && src.start_char !== null;
    return (
      <button
        type="button"
        disabled={!resolvable}
        aria-pressed={activeMarker === marker}
        title={resolvable ? ([src.filename, src.location].filter(Boolean).join(", ") || "Show source") : "Source not available"}
        className={cn(
          chipClass,
          !resolvable && "opacity-50",
          activeMarker === marker && "bg-evidence-ink text-evidence",
        )}
        onClick={() => src && onOpenSource(src)}
      >
        {children}
      </button>
    );
  }
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" className="underline">
      {children}
    </a>
  );
}

// Module level on purpose: a renderer with a new identity makes React remount every chip, which
// loses keyboard focus when the source panel opens. Per-message data comes through context.
const COMPONENTS: Components = {
  a: Anchor,
  pre: ({ children }) => (
    // Focusable so a wide block can be scrolled with the keyboard.
    <pre tabIndex={0} className="my-3 overflow-x-auto rounded-xl bg-neutral-900 p-4 text-sm leading-6 text-neutral-100 dark:bg-neutral-950 [&_code]:bg-transparent [&_code]:p-0">
      {children}
    </pre>
  ),
  code: ({ children, className }) => (
    <code className={cn("font-mono text-[0.9em]", className, !className && "rounded bg-hover px-1")}>
      {children}
    </code>
  ),
  h1: ({ children }) => <h3 className="mt-4 mb-2 text-xl font-semibold">{children}</h3>,
  h2: ({ children }) => <h3 className="mt-4 mb-2 text-lg font-semibold">{children}</h3>,
  h3: ({ children }) => <h3 className="mt-3 mb-1 font-semibold">{children}</h3>,
  p: ({ children }) => <p className="my-2 first:mt-0 last:mb-0">{children}</p>,
  ul: ({ children }) => <ul className="my-2 list-disc space-y-1 pl-6">{children}</ul>,
  ol: ({ children }) => <ol className="my-2 list-decimal space-y-1 pl-6">{children}</ol>,
  blockquote: ({ children }) => (
    <blockquote className="my-2 border-l-2 border-line pl-4 text-muted">{children}</blockquote>
  ),
  table: ({ children }) => (
    <div className="my-3 overflow-x-auto">
      <table className="w-full border-collapse text-sm [&_td]:border-t [&_td]:border-line [&_td]:px-2 [&_td]:py-1.5 [&_th]:px-2 [&_th]:py-1.5 [&_th]:text-left">
        {children}
      </table>
    </div>
  ),
};

/** Markdown with `[c1]` markers rendered as chips. No raw HTML is ever interpreted. */
export const MarkdownText = memo(function MarkdownText({
  text,
  sources,
  activeMarker,
  onOpenSource,
}: {
  text: string;
  sources: Record<string, Source>;
  activeMarker: string | null;
  onOpenSource: (source: Source) => void;
}) {
  const citations = useMemo(
    () => ({ sources, activeMarker, onOpenSource }),
    [sources, activeMarker, onOpenSource],
  );
  return (
    <RenderGuard fallback={text}>
      <CitationContext value={citations}>
        <Markdown
          remarkPlugins={REMARK}
          urlTransform={urlTransform}
          components={COMPONENTS}
          disallowedElements={DISALLOWED}
        >
          {text}
        </Markdown>
      </CitationContext>
    </RenderGuard>
  );
});
