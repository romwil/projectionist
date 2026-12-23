/**
 * Live · Antenna source filter (design/specs/live-antenna.md): All · Projectionist · Antenna.
 * Shown only when both sources have channels; kept per member; F cycles it.
 */
import { peekAuthSnapshot } from "./authGate.js";
import { channelSource } from "./liveChannels.js";

export type LiveSourceFilter = "all" | "projectionist" | "ota";

export const LIVE_SOURCE_FILTERS: LiveSourceFilter[] = ["all", "projectionist", "ota"];

type ChannelLike = { id?: string; source?: string; [key: string]: unknown };

export type LiveSourceCounts = { all: number; projectionist: number; ota: number };

export function liveSourceCounts(channels: ChannelLike[] | null | undefined): LiveSourceCounts {
  const counts = { all: 0, projectionist: 0, ota: 0 };
  for (const channel of channels || []) {
    if (!channel) continue;
    counts.all += 1;
    counts[channelSource(channel)] += 1;
  }
  return counts;
}

/** The filter (and the wider channel column) appear only when both sources have channels. */
export function showLiveSourceFilter(counts: LiveSourceCounts): boolean {
  return counts.ota > 0 && counts.projectionist > 0;
}

export function filterLiveChannels<T extends ChannelLike>(
  channels: T[] | null | undefined,
  filter: LiveSourceFilter,
): T[] {
  const list = channels || [];
  if (filter === "all") return list;
  return list.filter((channel) => channelSource(channel) === filter);
}

export function nextLiveSourceFilter(filter: LiveSourceFilter): LiveSourceFilter {
  const at = LIVE_SOURCE_FILTERS.indexOf(filter);
  return LIVE_SOURCE_FILTERS[(at + 1) % LIVE_SOURCE_FILTERS.length];
}

function storageKey(): string {
  const user = (peekAuthSnapshot() as { user?: { id?: unknown } } | null)?.user;
  const who = user?.id != null ? String(user.id) : "me";
  return `projectionist.live.sourceFilter.${who}`;
}

export function readLiveSourceFilter(): LiveSourceFilter {
  try {
    const raw = window.localStorage.getItem(storageKey()) as LiveSourceFilter | null;
    return raw && LIVE_SOURCE_FILTERS.includes(raw) ? raw : "all";
  } catch {
    return "all";
  }
}

export function writeLiveSourceFilter(filter: LiveSourceFilter): void {
  try {
    window.localStorage.setItem(storageKey(), filter);
  } catch {
    /* private mode: the filter just isn't remembered */
  }
}
