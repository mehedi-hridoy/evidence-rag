"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useContext, useEffect, useState } from "react";
import { API_BASE } from "@/lib/api";
import { newChatPath } from "@/lib/routes";
import { createVisitor, getVisitor, setDemoMode } from "@/lib/visitor";
import { Button } from "@/components/ui/button";

/** The last answer of the server, so that a normal instance renders without waiting for it. */
export const MODE_KEY = "evidencerag.mode";
const RETRY_MS = 3000;
const ATTEMPT_MS = 20_000;
/** A server that answers faster than this shows no waking message. */
const SLOW_MS = 1500;

/** Null outside the demo; in it, the way back to the welcome page. */
export const DemoContext = createContext<(() => void) | null>(null);
/** True on the public demo: closed pages and their links are hidden. */
export const useDemo = () => useContext(DemoContext) !== null;
export const useLeaveDemo = () => useContext(DemoContext);

/** Null when the server did not give a usable answer (asleep, starting, unreachable). */
async function askMode(): Promise<boolean | null> {
  try {
    const res = await fetch(`${API_BASE}/api/v1/health`, { signal: AbortSignal.timeout(ATTEMPT_MS) });
    const body = (await res.json().catch(() => null)) as { demo?: unknown } | null;
    if (typeof body?.demo === "boolean") return body.demo;
    return res.ok ? false : null;
  } catch {
    return null;
  }
}

const remember = (demo: boolean) => {
  try {
    window.localStorage.setItem(MODE_KEY, demo ? "demo" : "normal");
  } catch {
    /* storage blocked */
  }
};
const knownNormal = () => {
  try {
    return window.localStorage.getItem(MODE_KEY) === "normal";
  } catch {
    return false;
  }
};

/** On a person's own computer nothing is asleep: the app is not running. */
export const waitingText = (apiBase: string) =>
  /^https?:\/\/(localhost|127\.0\.0\.1)([:/]|$)/.test(apiBase)
    ? "Can't reach the server yet. Check that it is running. This page keeps trying."
    : "Waking up the server. This can take a minute.";

function Centered({ children }: { children: React.ReactNode }) {
  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-md flex-col items-center justify-center gap-4 px-6 text-center">
      {children}
    </main>
  );
}

export function DemoGate({ children }: { children: React.ReactNode }) {
  const [state, setState] = useState<{ demo: boolean; entered: boolean } | null>(null);
  const [waking, setWaking] = useState(false);
  const pathname = usePathname() ?? "";
  const router = useRouter();

  useEffect(() => {
    let stopped = false;
    let retry: ReturnType<typeof setTimeout> | undefined;
    const normal = knownNormal();
    const settle = (demo: boolean) => {
      setDemoMode(demo);
      setState({ demo, entered: demo && getVisitor() !== null });
    };
    const slow = setTimeout(() => setWaking(true), SLOW_MS);
    const ask = async () => {
      const demo = await askMode();
      if (stopped) return;
      if (demo === null) {
        // A normal instance is already on screen and reports its own errors.
        if (normal) return;
        setWaking(true);
        retry = setTimeout(() => void ask(), RETRY_MS);
        return;
      }
      clearTimeout(slow);
      remember(demo);
      settle(demo);
    };
    // After the first paint: the server render cannot read the browser's storage.
    const first = setTimeout(() => {
      if (normal) settle(false);
      void ask();
    });
    return () => {
      stopped = true;
      clearTimeout(first);
      clearTimeout(slow);
      clearTimeout(retry);
    };
  }, []);

  if (!state) {
    return waking ? (
      <Centered>
        <p role="status" className="text-muted">
          {waitingText(API_BASE)}
        </p>
      </Centered>
    ) : null;
  }
  if (!state.demo) return children;

  let page = children;
  // Test runs, comparisons and traces call routes that are closed to visitors (ADR-0069).
  if (pathname.startsWith("/workbench/")) {
    page = (
      <Centered>
        <h1 className="text-xl font-medium">Not part of the demo</h1>
        <Link href={newChatPath} className="underline">
          Back to the chat
        </Link>
      </Centered>
    );
  } else if (!state.entered) {
    page = (
      <Centered>
        <h1 className="text-2xl font-medium">EvidenceRAG</h1>
        <p className="text-muted">
          Ask questions about documents and see the passage each answer came from.
        </p>
        <Button
          onClick={() => {
            createVisitor();
            if (pathname !== newChatPath) router.replace(newChatPath);
            setState({ demo: true, entered: true });
          }}
        >
          Try the demo
        </Button>
      </Centered>
    );
  }
  const leave = () => {
    setState({ demo: true, entered: false });
    router.replace(newChatPath);
  };
  return <DemoContext.Provider value={leave}>{page}</DemoContext.Provider>;
}
