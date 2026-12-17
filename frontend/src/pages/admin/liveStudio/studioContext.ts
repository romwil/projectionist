import { createContext, useContext } from "react";
import type { StudioChannelDetail, StudioPreviewEdits } from "../../../api/liveStudio";

export function studioPath(channelId: string, tab?: string): string {
  return `/admin/live-channels/studio/${encodeURIComponent(channelId)}${tab ? `/${tab}` : ""}`;
}

export type SaveState = "saved" | "saving" | "draft" | "error";

export type StudioContextValue = {
  channel: StudioChannelDetail;
  reload: () => Promise<void>;
  /** Run a save; the header shows Saving… then Saved (or the error). */
  save: <T>(work: () => Promise<T>) => Promise<T | undefined>;
  /** Unsaved edits the preview should show (marked "Draft"); null when nothing is pending. */
  setDraft: (edits: StudioPreviewEdits | null) => void;
  draft: StudioPreviewEdits | null;
};

export const StudioContext = createContext<StudioContextValue | null>(null);

export function useStudio(): StudioContextValue {
  const value = useContext(StudioContext);
  if (!value) throw new Error("useStudio outside the Studio");
  return value;
}
