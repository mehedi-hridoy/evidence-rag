"use client";

import { useDemo } from "@/components/demo-gate";

/** Said wherever a file can be added, before one is chosen. Nothing outside the demo. */
export function DemoUploadNote({ className = "" }: { className?: string }) {
  if (!useDemo()) return null;
  return (
    <p className={`text-xs text-muted ${className}`}>
      Questions and files are sent to Google, which may use them to train its AI, so add nothing
      private. Your files and chats are deleted after about a week.
    </p>
  );
}
