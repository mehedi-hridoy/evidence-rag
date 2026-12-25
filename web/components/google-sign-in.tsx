"use client";

import { useEffect, useRef, useState } from "react";
import { loginWithGoogle } from "@/lib/api";
import { googleNonce, loadGoogle } from "@/lib/google";

/**
 * Google's own button, which must keep its own look. Shows nothing until Google's script has drawn
 * it, so a blocked script leaves the page as it was.
 */
export function GoogleSignIn({
  clientId,
  secret,
  onSignedIn,
}: {
  clientId: string;
  /** The visitor secret the token is tied to. */
  secret: string;
  onSignedIn: () => void;
}) {
  const slot = useRef<HTMLDivElement>(null);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const done = useRef(onSignedIn);
  useEffect(() => {
    done.current = onSignedIn;
  });

  useEffect(() => {
    let gone = false;
    const signIn = async ({ credential }: { credential: string }) => {
      setError(null);
      try {
        await loginWithGoogle(credential, secret);
        done.current();
      } catch (err) {
        setError(err instanceof Error ? err.message : "Could not sign in.");
      }
    };
    void Promise.all([loadGoogle(), googleNonce(secret)])
      .then(([google, nonce]) => {
        if (gone || !slot.current) return;
        google.initialize({ client_id: clientId, callback: signIn, nonce, ux_mode: "popup" });
        const dark = window.matchMedia?.("(prefers-color-scheme: dark)").matches;
        google.renderButton(slot.current, {
          type: "standard",
          theme: dark ? "filled_black" : "outline",
          size: "large",
          text: "continue_with",
          width: 280,
          locale: "en", // else Google picks the language of the visitor's country
        });
        setReady(true);
      })
      // Sign-in is optional: without it there is nothing to say.
      .catch(() => {});
    return () => {
      gone = true;
    };
  }, [clientId, secret]);

  return (
    <div className="flex flex-col items-center gap-2 text-center">
      {/* A dark colour scheme would paint a white box behind Google's frame. */}
      <div ref={slot} data-testid="google-button" className="[color-scheme:light]" />
      {ready && (
        <p className="text-xs text-muted">
          Keeps your files for 30 days and on your other devices. We don&apos;t store your name or
          email.
        </p>
      )}
      {error && (
        <p role="alert" className="text-sm break-words text-red-700 dark:text-red-400">
          {error}
        </p>
      )}
    </div>
  );
}
