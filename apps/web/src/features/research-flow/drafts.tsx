import { createContext, useContext, useRef, useState } from "react";
import type { Dispatch, ReactNode, SetStateAction } from "react";

// Ephemeral form drafts only, scoped to this workspace. Not workflow state, permissions or receipts.
// A conflict may remove a server artifact; remounting its form must not erase the user's edits.
const DraftContext = createContext<Map<string, unknown> | null>(null);
export function FlowDraftProvider({ children }: { children: ReactNode }) {
  const drafts = useRef(new Map<string, unknown>());
  return <DraftContext.Provider value={drafts.current}>{children}</DraftContext.Provider>;
}
export function useFlowDraft<T>(key: string, initial: T | (() => T)): [T, Dispatch<SetStateAction<T>>] {
  const drafts = useContext(DraftContext);
  const [value, setValue] = useState<T>(() => drafts?.has(key) ? drafts.get(key) as T : typeof initial === "function" ? (initial as () => T)() : initial);
  const update: Dispatch<SetStateAction<T>> = (next) => {
    setValue((previous) => {
      const resolved = typeof next === "function" ? (next as (current: T) => T)(previous) : next;
      drafts?.set(key, resolved);
      return resolved;
    });
  };
  return [value, update];
}
