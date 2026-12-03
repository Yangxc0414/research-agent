import { useEffect } from "react";
import type { RefObject } from "react";

function openDialogs(): HTMLElement[] {
  return Array.from(document.querySelectorAll<HTMLElement>("[aria-modal='true']"))
    .filter((element) => element.getClientRects().length);
}

export function useDialogFocus(
  dialogRef: RefObject<HTMLElement | null>,
  initialFocusRef: RefObject<HTMLElement | null>,
  open = true
) {
  useEffect(() => {
    const dialog = dialogRef.current;
    if (!open || !dialog) return;
    const opener = document.activeElement;
    initialFocusRef.current?.focus({ preventScroll: true });

    const handleTab = (event: KeyboardEvent) => {
      if (event.key !== "Tab" || event.defaultPrevented) return;
      const modals = openDialogs();
      if (modals[modals.length - 1] !== dialog) return;
      const targets = Array.from(dialog.querySelectorAll<HTMLElement>(
        "a[href],button,input,select,textarea,summary,[tabindex]"
      )).filter((element) => !element.matches(":disabled") && element.tabIndex >= 0 && element.getClientRects().length);
      const first = targets[0];
      const last = targets[targets.length - 1];
      const edge = event.shiftKey ? first : last;
      if (document.activeElement !== edge && dialog.contains(document.activeElement)) return;
      const next = event.shiftKey ? last : first;
      if (!next) return;
      event.preventDefault();
      next.focus();
    };

    document.addEventListener("keydown", handleTab);
    return () => {
      document.removeEventListener("keydown", handleTab);
      if (opener instanceof HTMLElement && opener.isConnected && opener.getClientRects().length) {
        opener.focus({ preventScroll: true });
        return;
      }
      const remaining = openDialogs().filter((element) => element !== dialog);
      remaining[remaining.length - 1]?.querySelector<HTMLElement>("button:not(:disabled)")?.focus();
    };
  }, [dialogRef, initialFocusRef, open]);
}
