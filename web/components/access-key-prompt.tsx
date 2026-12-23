"use client";

import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { setAccessKey, UNAUTHORIZED_EVENT } from "@/lib/access-key";

/** Shown after a 401: stores the entered key and reloads so every query retries with it. */
export function AccessKeyPrompt() {
  const [open, setOpen] = useState(false);
  const [value, setValue] = useState("");

  useEffect(() => {
    const show = () => setOpen(true);
    window.addEventListener(UNAUTHORIZED_EVENT, show);
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, show);
  }, []);

  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40">
      <form
        className="flex w-80 flex-col gap-3 rounded-md border border-neutral-300 bg-white p-4 text-sm dark:border-neutral-700 dark:bg-neutral-900"
        onSubmit={(e) => {
          e.preventDefault();
          if (!value.trim()) return;
          setAccessKey(value);
          window.location.reload();
        }}
      >
        <label htmlFor="access-key" className="font-medium">
          Access key required
        </label>
        <Input
          id="access-key"
          type="password"
          autoComplete="off"
          autoFocus
          value={value}
          onChange={(e) => setValue(e.target.value)}
        />
        <Button type="submit">Continue</Button>
      </form>
    </div>
  );
}
