"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { logout } from "@/lib/api";
import { forgetVisitor } from "@/lib/forget";
import { getVisitor } from "@/lib/visitor";
import { useAccount, useGoogleClientId, useLeaveDemo } from "@/components/demo-gate";
import { GoogleSignIn } from "@/components/google-sign-in";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";

const quiet =
  "self-start rounded-lg px-2.5 py-2 text-xs text-muted hover:bg-hover disabled:opacity-40 focus-visible:outline-2 focus-visible:outline-neutral-500";

/** "Sign in with Google" or "Sign out" at the bottom of the sidebar. Demo with a client id only. */
export function AccountControls() {
  const qc = useQueryClient();
  const clientId = useGoogleClientId();
  const account = useAccount();
  const leave = useLeaveDemo();
  const [secret, setSecret] = useState<string | null>(null);
  const opener = useRef<HTMLButtonElement>(null);
  const out = useMutation({
    mutationFn: logout,
    onSuccess: () => {
      leave?.();
      forgetVisitor(qc);
    },
  });
  // Unknown until the server has answered: offer neither.
  if (!clientId || account === undefined) return null;

  const close = () => {
    setSecret(null);
    setTimeout(() => opener.current?.focus());
  };
  if (account) {
    return (
      <>
        <button type="button" className={quiet} disabled={out.isPending} onClick={() => out.mutate()}>
          Sign out
        </button>
        {out.isError && (
          <p role="alert" className="px-2.5 text-xs text-red-700 dark:text-red-400">
            Could not sign out: {out.error.message}
          </p>
        )}
      </>
    );
  }
  return (
    <>
      <button ref={opener} type="button" className={quiet} onClick={() => setSecret(getVisitor())}>
        Sign in with Google
      </button>
      {secret && (
        <ConfirmDialog
          title="Sign in with Google"
          description="Your files and chats here stay with you."
          onCancel={close}
        >
          <GoogleSignIn
            clientId={clientId}
            secret={secret}
            onSignedIn={() => {
              qc.setQueryData(["login"], { account: true });
              // An account used elsewhere brings its own files and chats.
              void qc.invalidateQueries();
              setSecret(null);
            }}
          />
        </ConfirmDialog>
      )}
    </>
  );
}
