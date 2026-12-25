"use client";

import { useAccount, useDemo } from "@/components/demo-gate";

/** Said wherever a file can be added, before one is chosen. Nothing outside the demo. */
export function DemoUploadNote({ className = "" }: { className?: string }) {
  const demo = useDemo();
  const account = useAccount();
  if (!demo) return null;
  return (
    <p className={`text-xs text-muted ${className}`}>
      Questions and files are sent to Google, which may use them to train its AI, so add nothing
      private. Your files and chats are deleted after {account ? "30 days" : "about a week"}.
    </p>
  );
}
