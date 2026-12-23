import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { shouldShowBulkActionProgress } from "../lib/bulkActionProgress.js";
import { createId } from "../lib/id.js";

type BulkProgressState = "running" | "success" | "error" | string;

export type BulkProgress = {
  id: string;
  label: string;
  current: number;
  total: number;
  state: BulkProgressState;
  /** Epoch seconds, once it finished. */
  finishedAt?: number;
};

export type BulkProgressSnapshot = {
  active: BulkProgress | null;
  /** Finished in this session, newest first (the bell's Activity → Done / Needs you). */
  history: BulkProgress[];
  clearFinished: () => void;
};

const HISTORY_MAX = 5;

type BulkStartOptions = {
  label?: string;
  total?: number;
  asynchronous?: boolean;
};

type BulkFinishOptions = {
  label?: string;
  state?: BulkProgressState;
};

type BulkActionProgressApi = {
  start: (opts: BulkStartOptions) => string | null;
  update: (id: string | null | undefined, current: number) => void;
  finish: (id: string | null | undefined, opts?: BulkFinishOptions) => void;
  clear: () => void;
};

const BulkActionProgressContext = createContext<BulkActionProgressApi | null>(null);
const BulkProgressStateContext = createContext<BulkProgressSnapshot>({
  active: null,
  history: [],
  clearFinished: () => {},
});

type BulkActionProgressProviderProps = {
  children?: React.ReactNode;
};

export function BulkActionProgressProvider({ children }: BulkActionProgressProviderProps) {
  const [progress, setProgress] = useState<BulkProgress | null>(null);
  const [history, setHistory] = useState<BulkProgress[]>([]);
  const clearTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => () => clearTimeout(clearTimerRef.current ?? undefined), []);

  const clear = useCallback(() => {
    clearTimeout(clearTimerRef.current ?? undefined);
    clearTimerRef.current = null;
    setProgress(null);
  }, []);

  const start = useCallback(({ label, total, asynchronous = false }: BulkStartOptions) => {
    if (!shouldShowBulkActionProgress({ total, asynchronous })) return null;
    clearTimeout(clearTimerRef.current ?? undefined);
    // createId works on HTTP LAN; crypto.randomUUID is missing/throws off HTTPS.
    const id = createId();
    setProgress({ id, label: label || "", current: 0, total: total ?? 0, state: "running" });
    return id;
  }, []);

  const update = useCallback((id: string | null | undefined, current: number) => {
    if (!id) return;
    setProgress((active) => (active?.id === id ? { ...active, current } : active));
  }, []);

  const finish = useCallback((id: string | null | undefined, { label, state = "success" }: BulkFinishOptions = {}) => {
    if (!id) return;
    setProgress((active) => {
      if (active?.id !== id) return active;
      const done = { ...active, label: label || active.label, current: active.total, state, finishedAt: Date.now() / 1000 };
      setHistory((items) => [done, ...items.filter((item) => item.id !== id)].slice(0, HISTORY_MAX));
      return done;
    });
    clearTimeout(clearTimerRef.current ?? undefined);
    clearTimerRef.current = setTimeout(clear, state === "error" ? 5000 : 3000);
  }, [clear]);

  const clearFinished = useCallback(() => setHistory([]), []);

  const value = useMemo(() => ({ start, update, finish, clear }), [clear, finish, start, update]);
  const snapshot = useMemo(
    () => ({ active: progress?.state === "running" ? progress : null, history, clearFinished }),
    [clearFinished, history, progress],
  );

  // The bar is retired (design/specs/system.md §1): the bell's Activity tab and
  // the avatar's progress ring read this state instead.
  return (
    <BulkActionProgressContext.Provider value={value}>
      <BulkProgressStateContext.Provider value={snapshot}>{children}</BulkProgressStateContext.Provider>
    </BulkActionProgressContext.Provider>
  );
}

/** What bulk actions are running or finished, for the bell and the avatar ring. */
export function useBulkProgressState() {
  return useContext(BulkProgressStateContext);
}

export function useBulkActionProgress() {
  const context = useContext(BulkActionProgressContext);
  if (!context) {
    throw new Error("useBulkActionProgress must be used inside BulkActionProgressProvider");
  }
  return context;
}
