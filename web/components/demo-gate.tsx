"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useContext, useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { LOGIN_EXPIRED_EVENT } from "@/lib/access-key";
import { API_BASE, getLogin } from "@/lib/api";
import { forgetVisitor } from "@/lib/forget";
import { newChatPath } from "@/lib/routes";
import { createVisitor, getVisitor, pendingVisitor, setDemoMode } from "@/lib/visitor";
import { GoogleSignIn } from "@/components/google-sign-in";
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

/** Null when the demo offers no sign-in: then there is no trace of it anywhere. */
export const LoginContext = createContext<string | null>(null);
export const useGoogleClientId = () => useContext(LoginContext);
/** Whether this visitor is signed in; undefined while that is not known or cannot be. */
export function useAccount(): boolean | undefined {
  const clientId = useGoogleClientId();
  const q = useQuery({ queryKey: ["login"], queryFn: getLogin, enabled: clientId !== null });
  return clientId === null ? undefined : q.data?.account;
}

/** Null when the server did not give a usable answer (asleep, starting, unreachable). */
async function askMode(): Promise<{ demo: boolean; clientId: string | null } | null> {
  try {
    const res = await fetch(`${API_BASE}/api/v1/health`, { signal: AbortSignal.timeout(ATTEMPT_MS) });
    const body = (await res.json().catch(() => null)) as {
      demo?: unknown;
      google_client_id?: unknown;
    } | null;
    const id = body?.google_client_id;
    const clientId = typeof id === "string" && id ? id : null;
    if (typeof body?.demo === "boolean") return { demo: body.demo, clientId };
    return res.ok ? { demo: false, clientId } : null;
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
  const [clientId, setClientId] = useState<string | null>(null);
  /** The welcome page's sign-in: the secret its token is tied to. */
  const [secret, setSecret] = useState<string | null>(null);
  /** Why the visitor is back on the welcome page. */
  const [notice, setNotice] = useState<string | null>(null);
  const qc = useQueryClient();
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
      const mode = await askMode();
      if (stopped) return;
      if (mode === null) {
        // A normal instance is already on screen and reports its own errors.
        if (normal) return;
        setWaking(true);
        retry = setTimeout(() => void ask(), RETRY_MS);
        return;
      }
      clearTimeout(slow);
      remember(mode.demo);
      setClientId(mode.demo ? mode.clientId : null);
      settle(mode.demo);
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

  useEffect(() => {
    const expired = (e: Event) => {
      setNotice((e as CustomEvent<string>).detail);
      setSecret(null);
      setState({ demo: true, entered: false });
      forgetVisitor(qc);
      router.replace(newChatPath);
    };
    window.addEventListener(LOGIN_EXPIRED_EVENT, expired);
    return () => window.removeEventListener(LOGIN_EXPIRED_EVENT, expired);
  }, [qc, router]);

  const welcome = state?.demo === true && !state.entered;
  useEffect(() => {
    if (!welcome || !clientId) return;
    // After the paint: reading storage and making random bytes do not belong in a render.
    const id = setTimeout(() => setSecret(pendingVisitor()));
    return () => clearTimeout(id);
  }, [welcome, clientId]);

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

  const enter = () => {
    createVisitor();
    setNotice(null);
    setSecret(null);
    if (pathname !== newChatPath) router.replace(newChatPath);
    setState({ demo: true, entered: true });
  };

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
        {notice && (
          <p role="alert" className="text-sm">
            {notice}
          </p>
        )}
        <Button onClick={enter}>Try the demo</Button>
        {clientId && secret && (
          <GoogleSignIn
            clientId={clientId}
            secret={secret}
            onSignedIn={() => {
              enter();
              qc.setQueryData(["login"], { account: true });
            }}
          />
        )}
      </Centered>
    );
  }
  const leave = () => {
    setState({ demo: true, entered: false });
    router.replace(newChatPath);
  };
  return (
    <LoginContext.Provider value={clientId}>
      <DemoContext.Provider value={leave}>{page}</DemoContext.Provider>
    </LoginContext.Provider>
  );
}
