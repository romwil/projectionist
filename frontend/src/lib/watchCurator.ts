/**
 * Pure helpers for Ask the curator from the Watch player (Item 11 Part 8,
 * docs/roadmap/accepted/2026-12-03-watch-server-capabilities.md §8).
 */

import type { ChatMessage, JsParam } from "../api/types";
import { isPhonePlayViewport } from "./chatLayout";
import { curatorContextLabel, type CuratorPanelContext } from "./curatorPanel";
import { formatClockMs } from "./theaterPlayer";

/** Width ceiling (px) where the Watch curator panel renders as a bottom sheet. */
export const WATCH_CURATOR_SHEET_MAX_WIDTH = 680;

export type WatchTitleLinkAction = "new-tab" | "confirm" | "default";

export type WatchCuratorPlaybackDecision = {
  action: "keep" | "pause" | "resume";
  rememberPlaying: boolean;
};

/**
 * True when the Watch curator panel should render as a phone bottom sheet
 * (narrow viewports `<= 680px` or phone-class landscape/portrait viewports).
 */
export function isWatchCuratorSheetViewport(width?: unknown, height?: unknown): boolean {
  let w = Number(width);
  let h = Number(height);
  if ((!Number.isFinite(w) || w <= 0) && typeof window !== "undefined") {
    w = Number(window.innerWidth);
  }
  if ((!Number.isFinite(h) || h <= 0) && typeof window !== "undefined") {
    h = Number(window.innerHeight);
  }
  if (Number.isFinite(w) && w > 0 && w <= WATCH_CURATOR_SHEET_MAX_WIDTH) {
    return true;
  }
  return isPhonePlayViewport(w, h);
}

/** Whole playhead minute (`Math.floor(nowMs / 60000)`), clamped at 0. */
export function watchCuratorPlayheadMinute(nowMs: number | null | undefined): number {
  const numeric = Number(nowMs);
  if (!Number.isFinite(numeric) || numeric <= 0) return 0;
  return Math.floor(numeric / 60_000);
}

/** Build the grounded CuratorPanelContext for the currently playing Watch session. */
export function buildWatchCuratorContext(
  session: Record<string, any> | null | undefined,
  nowMs = 0,
): CuratorPanelContext | null {
  const id = String(session?.rating_key ?? "").trim();
  if (!id) return null;

  const isEpisode =
    session?.media_type === "episode" || Boolean(String(session?.show_title ?? "").trim());
  const rawTitle = String(session?.title ?? "").trim();
  const showTitle = String(session?.show_title ?? "").trim();
  const season = session?.season != null ? Number(session.season) : Number.NaN;
  const episode = session?.episode != null ? Number(session.episode) : Number.NaN;
  const hasEpisodeNumber = Number.isFinite(season) && Number.isFinite(episode);

  let title = rawTitle;
  if (isEpisode) {
    const code = hasEpisodeNumber ? `S${season} E${episode}` : "";
    const parts = [showTitle, code, rawTitle].filter(Boolean);
    title = parts.join(" · ") || rawTitle || showTitle;
  }

  const numericMs = Number(nowMs);
  const position_s =
    Number.isFinite(numericMs) && numericMs >= 0 ? Math.floor(numericMs / 1000) : 0;

  return {
    type: isEpisode ? "episode" : "title",
    id,
    title: title || undefined,
    year: !isEpisode && session?.year != null ? session.year : undefined,
    position_s,
  };
}

/**
 * Format the subtle context pill shown inside the Watch curator panel,
 * e.g. `"[Movie title] (1949) · 42:10"` or `"[Show title] · S2 E5 · [Episode] · 0:42"`.
 */
export function formatWatchCuratorContextPill(
  context: CuratorPanelContext | null | undefined,
  nowMs?: number | null,
): string {
  const label = curatorContextLabel(context);
  const ms =
    typeof nowMs === "number" && Number.isFinite(nowMs) && nowMs >= 0
      ? nowMs
      : typeof context?.position_s === "number" && Number.isFinite(context.position_s)
        ? Math.max(0, context.position_s) * 1000
        : null;
  const clock = ms != null ? formatClockMs(ms) : "";
  if (label && clock) return `${label} · ${clock}`;
  return label || clock;
}

const WATCH_DEFAULT_SUGGESTIONS = {
  title: ["Who's in this scene?", "Who directed this?", "More like this"],
  episode: ["Who's in this scene?", "Recap before this", "More like this"],
} as const;

/** Starter prompts for Watch: prefer latest assistant follow-ups when present. */
export function watchCuratorSuggestions(
  context: CuratorPanelContext | null | undefined,
  messages: ChatMessage[] = [],
): string[] {
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    const msg = messages[i];
    if (msg?.role !== "assistant") continue;
    const blocks = Array.isArray(msg.blocks) ? msg.blocks : [];
    for (const block of blocks) {
      const rawItems =
        block?.type === "suggested_replies"
          ? Array.isArray(block.items)
            ? block.items
            : Array.isArray(block.payload?.replies)
              ? block.payload.replies
              : []
          : [];
      if (rawItems.length) {
        const cleaned: string[] = rawItems
          .map((item: JsParam): string =>
            typeof item === "string" ? item.trim() : String(item?.label || item?.text || "").trim(),
          )
          .filter(Boolean);
        if (cleaned.length) {
          return [...new Set(cleaned)].slice(0, 3);
        }
      }
    }
    break;
  }
  return context?.type === "episode"
    ? [...WATCH_DEFAULT_SUGGESTIONS.episode]
    : [...WATCH_DEFAULT_SUGGESTIONS.title];
}

/**
 * True when an href points to an in-app title, library, or watch destination
 * (`/title/...`, `/library/...`, `/watch/...`). Rejects protocol-relative `//` URLs.
 */
export function isWatchTitleLinkHref(href: string | null | undefined): boolean {
  const raw = String(href ?? "").trim();
  if (!raw || raw.startsWith("//")) return false;
  return raw.startsWith("/title/") || raw.startsWith("/library/") || raw.startsWith("/watch/");
}

/**
 * Decide how a link inside a curator answer behaves while watching:
 * - Desktop: title/library links open in a new tab so playback continues uninterrupted.
 * - Phone: title/library links prompt for confirmation first so the film isn't lost.
 */
export function resolveWatchTitleLinkAction(
  href: string | null | undefined,
  isSheet: boolean,
): WatchTitleLinkAction {
  if (!isWatchTitleLinkHref(href)) return "default";
  return isSheet ? "confirm" : "new-tab";
}

/**
 * Playback transition when opening or closing the Watch curator panel:
 * - Desktop: film keeps playing while open and stays unchanged on close.
 * - Phone sheet: opening pauses active playback and remembers it; closing resumes cleanly.
 */
export function watchCuratorPlaybackDecision({
  opening,
  isSheet,
  wasPlaying,
}: {
  opening: boolean;
  isSheet: boolean;
  wasPlaying: boolean;
}): WatchCuratorPlaybackDecision {
  if (opening) {
    if (!isSheet) {
      return { action: "keep", rememberPlaying: false };
    }
    return wasPlaying
      ? { action: "pause", rememberPlaying: true }
      : { action: "keep", rememberPlaying: false };
  }
  if (wasPlaying) {
    return { action: "resume", rememberPlaying: false };
  }
  return { action: "keep", rememberPlaying: false };
}
