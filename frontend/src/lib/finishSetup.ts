export type FinishSetupItem = {
  id: string;
  label: string;
  detail: string;
  to: string;
  button: string;
  status: "done" | "open";
};

export type FinishSetupState = {
  items: FinishSetupItem[];
  done: number;
  total: number;
  hidden: boolean;
  complete: boolean;
  fingerprint: string;
};

export function finishSetupProgress(state: Pick<FinishSetupState, "done" | "total">): string {
  const done = Number(state.done) || 0;
  const total = Number(state.total) || 0;
  if (total <= 0) return "";
  if (done >= total) return `${done} of ${total}`;
  return `${done} of ${total} · the rest whenever you like`;
}

export function finishSetupVisible(state: FinishSetupState | null | undefined): boolean {
  if (!state) return false;
  if (state.complete) return false;
  if (state.hidden) return false;
  return Array.isArray(state.items) && state.items.length > 0;
}

export function orderedFinishSetupItems(items: readonly FinishSetupItem[]): FinishSetupItem[] {
  const done = items.filter((item) => item.status === "done");
  const open = items.filter((item) => item.status !== "done");
  return [...done, ...open];
}
