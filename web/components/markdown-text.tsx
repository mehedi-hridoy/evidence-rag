"use client";

import { Component, memo, type ReactNode } from "react";
import Markdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { remarkCitations, type Source } from "@/lib/chat-model";
import { cn } from "@/lib/utils";

const chipClass =
  "mx-0.5 rounded-full border border-neutral-300 px-1.5 py-0 align-baseline text-xs hover:bg-neutral-200 dark:border-neutral-600 dark:hover:bg-neutral-700";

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

const REMARK = [remarkGfm, remarkSanitizeModelOutput, remarkCitations];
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
  const components: Components = {
    a({ href, children }) {
      if (href?.startsWith("cite:")) {
        const marker = href.slice(5);
        const src =
          MARKER.test(marker) && Object.hasOwn(sources, marker) ? sources[marker] : undefined;
        const resolvable = !!src && src.document_id !== null && src.start_char !== null;
        return (
          <button
            type="button"
            disabled={!resolvable}
            aria-pressed={activeMarker === marker}
            title={resolvable ? (src.filename ?? "Show source") : "Source not available"}
            className={cn(
              chipClass,
              !resolvable && "opacity-50",
              activeMarker === marker && "bg-neutral-200 dark:bg-neutral-700",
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
    },
    pre: ({ children }) => (
      <pre className="my-2 overflow-x-auto rounded-md bg-neutral-900 p-2 text-xs text-neutral-100">
        {children}
      </pre>
    ),
    code: ({ children, className }) => (
      <code className={cn(className, !className && "rounded bg-neutral-200 px-1 dark:bg-neutral-700")}>
        {children}
      </code>
    ),
    p: ({ children }) => <p className="my-1">{children}</p>,
    ul: ({ children }) => <ul className="my-1 list-disc pl-5">{children}</ul>,
    ol: ({ children }) => <ol className="my-1 list-decimal pl-5">{children}</ol>,
    table: ({ children }) => (
      <table className="my-2 border-collapse text-xs [&_td]:border [&_td]:px-2 [&_th]:border [&_th]:px-2">
        {children}
      </table>
    ),
  };
  return (
    <RenderGuard fallback={text}>
      <Markdown
        remarkPlugins={REMARK}
        urlTransform={urlTransform}
        components={components}
        disallowedElements={DISALLOWED}
      >
        {text}
      </Markdown>
    </RenderGuard>
  );
});
