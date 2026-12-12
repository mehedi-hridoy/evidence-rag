import * as React from "react";
import { cn } from "@/lib/utils";

export function Input({ className, ...props }: React.InputHTMLAttributes<HTMLInputElement>) {
  return (
    <input
      className={cn(
        "h-9 w-full rounded-md border border-neutral-300 bg-transparent px-3 text-sm outline-none focus-visible:border-neutral-500 dark:border-neutral-700",
        className,
      )}
      {...props}
    />
  );
}
