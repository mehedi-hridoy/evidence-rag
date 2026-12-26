"use client";

import { createPortal } from "react-dom";
import { Button } from "@/components/ui/button";

/** Minimal modal confirm (role=alertdialog). Escape or Cancel dismisses. */
export function ConfirmDialog({
  title,
  description,
  error,
  confirmLabel = "Delete",
  busy = false,
  onConfirm,
  onCancel,
  children,
}: {
  title: string;
  description?: string;
  /** Why the action failed; announced by screen readers. */
  error?: string;
  confirmLabel?: string;
  busy?: boolean;
  /** Without it the dialog only shows `children` and Cancel. */
  onConfirm?: () => void;
  onCancel: () => void;
  children?: React.ReactNode;
}) {
  // In `document.body`: a caller inside the sidebar must not be clipped or hidden with it.
  return createPortal(
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40">
      <div
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="confirm-title"
        onKeyDown={(e) => {
          if (e.key !== "Escape") return;
          e.stopPropagation(); // not also the phone drawer
          onCancel();
        }}
        className="flex w-80 flex-col gap-3 rounded-md bg-white p-4 shadow-lg dark:bg-neutral-900"
      >
        <h3 id="confirm-title" className="text-sm font-semibold">
          {title}
        </h3>
        {description && <p className="text-xs break-words text-muted">{description}</p>}
        {error && (
          <p role="alert" className="text-xs break-words text-red-700 dark:text-red-400">
            {error}
          </p>
        )}
        {children}
        <div className="flex justify-end gap-2">
          <Button variant="outline" size="sm" autoFocus onClick={onCancel}>
            Cancel
          </Button>
          {onConfirm && (
            <Button variant="destructive" size="sm" disabled={busy} onClick={onConfirm}>
              {confirmLabel}
            </Button>
          )}
        </div>
      </div>
    </div>,
    document.body,
  );
}
