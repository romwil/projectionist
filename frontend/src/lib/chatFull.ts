/**
 * Pure helpers for the full-page Ask the curator screen
 * (design/specs/lists-and-more.md, design/boards/more/chat-full.html).
 */

import type { MyCuratorContext } from "../api/curatorPrefs";
import type {
  ChatActionResult,
  ChatMessage,
  ChatThread,
  JsParam,
  LibraryItem,
} from "../api/types";
import { curatorDisplayName } from "./curatorName";
import { curatorPanelIdentity } from "./curatorPanel";
import { pickTitlePath, warnUnlinkedPickOnce } from "./titleLinks";

export { pickTitlePath, warnUnlinkedPickOnce };

export const CHAT_SYNC_EVENT = "projectionist:chat-sync";

export interface ChatSyncDetail {
  sessionId?: string;
  source?: "full" | "panel";
}

export function emitChatSync(sessionId?: string, source?: "full" | "panel"): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(
    new CustomEvent<ChatSyncDetail>(CHAT_SYNC_EVENT, {
      detail: { sessionId, source },
    }),
  );
}

export function threadDisplayTitle(thread: ChatThread | null | undefined): string {
  const raw = String(thread?.title || thread?.thread_title || "").trim();
  return raw || "New conversation";
}

function toTimestampMs(value: string | number | null | undefined): number | null {
  if (value == null || value === "") return null;
  if (typeof value === "number") {
    if (!Number.isFinite(value) || value <= 0) return null;
    // Unix seconds vs milliseconds
    return value < 1e12 ? value * 1000 : value;
  }
  const numeric = Number(value);
  if (Number.isFinite(numeric) && numeric > 0) {
    return numeric < 1e12 ? numeric * 1000 : numeric;
  }
  const parsed = Date.parse(String(value));
  return Number.isNaN(parsed) ? null : parsed;
}

/**
 * Relative calendar label matching design/boards/more/chat-full.html:
 * "Today", "Yesterday", short weekday ("Mon") within 6 days, else "Nov 28".
 */
export function formatThreadRelativeTime(
  updatedAt: string | number | null | undefined,
  nowMs: number = Date.now(),
): string {
  const ms = toTimestampMs(updatedAt);
  if (ms === null) return "";
  const date = new Date(ms);
  const now = new Date(nowMs);
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const startOfDate = new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
  const diffDays = Math.round((startOfToday - startOfDate) / 86_400_000);
  if (diffDays <= 0) return "Today";
  if (diffDays === 1) return "Yesterday";
  if (diffDays < 7) {
    return date.toLocaleDateString("en-US", { weekday: "short" });
  }
  return date.toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

function isSafeRelativeUrl(url: string | undefined): url is string {
  if (!url) return false;
  const trimmed = url.trim();
  return trimmed.startsWith("/") && !trimmed.startsWith("//");
}

/** Extract deduplicated structured action results from a chat message. */
export function extractMessageActions(msg: ChatMessage | null | undefined): ChatActionResult[] {
  if (!msg) return [];
  const raw: ChatActionResult[] = [];
  if (Array.isArray(msg.actions)) {
    for (const item of msg.actions) {
      if (item && typeof item === "object" && item.type) raw.push(item);
    }
  }
  if (msg.action && typeof msg.action === "object" && msg.action.type) {
    raw.push(msg.action);
  }
  if (Array.isArray(msg.blocks)) {
    for (const block of msg.blocks) {
      if (block?.type === "action_result" && block.action && block.action.type) {
        raw.push(block.action);
      }
    }
  }
  const seen = new Set<string>();
  const out: ChatActionResult[] = [];
  for (const item of raw) {
    const key = `${item.type}::${item.label || ""}::${item.target?.url || item.target?.id || ""}`;
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(item);
  }
  return out;
}

export interface ActionFollowUp {
  label: string;
  status: "ok" | "error";
  linkLabel: string | null;
  to: string | null;
}

export function resolveActionFollowUp(action: ChatActionResult): ActionFollowUp {
  const status: "ok" | "error" = action.status === "error" ? "error" : "ok";
  const label = String(action.label || "").trim() || defaultActionLabel(action);
  const target = action.target;
  let to: string | null = null;
  let linkLabel: string | null = target?.label ? String(target.label).trim() : null;

  if (target && isSafeRelativeUrl(target.url)) {
    to = target.url.trim();
  } else if (target?.type === "watchlist") {
    to = "/library?tab=watchlist";
    linkLabel = linkLabel || "Open list";
  } else if (target?.type === "list") {
    to = target.id ? `/library/shelves/${encodeURIComponent(target.id)}` : "/library";
    linkLabel = linkLabel || "Open list";
  } else if (target?.type === "remote") {
    to = target.id ? `/remote/${encodeURIComponent(target.id)}` : "/settings/rooms";
    linkLabel = linkLabel || "Open remote";
  } else if (target?.type === "title" && target.id) {
    to = `/title/movie/${encodeURIComponent(target.id)}`;
    linkLabel = linkLabel || "Open title";
  }

  if (to && !linkLabel) {
    linkLabel = "Open";
  }

  return { label, status, linkLabel, to };
}

function defaultActionLabel(action: ChatActionResult): string {
  switch (action.type) {
    case "add_to_watchlist":
      return "Added to Watchlist";
    case "remove_from_watchlist":
      return "Removed from Watchlist";
    case "add_to_list":
      return "Added to list";
    case "create_list":
      return "Created list";
    case "play":
      return "Playback started";
    default:
      return "Done";
  }
}

/** One-line reason string for inline poster picks in full-page chat. */
export function formatPickMeta(item: LibraryItem): string {
  const parts: string[] = [];
  if (item.year != null && String(item.year).trim() !== "") {
    parts.push(String(item.year));
  }
  const reason =
    String(
      item.explanation?.sentence ||
        (typeof item.why === "string"
          ? item.why
          : item.why?.sentence || item.why?.explanation?.sentence) ||
        item.reason ||
        "",
    ).trim();
  if (reason) {
    parts.push(reason);
  }
  return parts.join(" · ");
}

export interface ChatCuratorProfile {
  id: string | null;
  name: string;
  initial: string;
  tagline: string;
  description: string;
}

export function resolveChatCuratorProfile(
  curatorCtx: MyCuratorContext | null,
  persona: JsParam | null,
  voices: JsParam[],
  activePersonaId?: string | null,
): ChatCuratorProfile {
  const isYouth = Boolean(curatorCtx?.isYouth);
  const defaultDesc = isYouth
    ? "Knows your lists and what's in the collection for your profile. Always stays within your rating guide."
    : "Knows what you've watched, your lists and what's in the collection. Can play, queue, add to lists and request titles.";

  if (curatorCtx && curatorCtx.curators.length > 0) {
    const preferredId = activePersonaId || curatorCtx.activeCuratorId;
    const match =
      curatorCtx.curators.find((c) => c.id === preferredId) ||
      curatorCtx.curators.find((c) => c.id === curatorCtx.activeCuratorId) ||
      curatorCtx.curators[0];
    if (match) {
      // Nobody chosen: the household's name for the curator, as everywhere else.
      const unchosen = !curatorCtx.userCuratorId && match.id === curatorCtx.activeCuratorId;
      const name = unchosen
        ? curatorDisplayName(persona, match)
        : String(match.name || "").trim() || "Your curator";
      return {
        id: match.id,
        name,
        initial: name.charAt(0).toUpperCase(),
        tagline: String(match.tagline || match.voice || "Your household curator"),
        description: String(match.personality || match.sample_note || defaultDesc),
      };
    }
  }

  const fallback = curatorPanelIdentity(persona, voices, activePersonaId);
  return {
    id: activePersonaId || null,
    name: fallback.name,
    initial: fallback.initial,
    tagline: fallback.tagline,
    description: defaultDesc,
  };
}

export function chatFullSuggestions(isYouth: boolean): string[] {
  if (isYouth) {
    return [
      "What's new this week?",
      "Pick something fun under 100 minutes",
      "Why did you pick that?",
    ];
  }
  return [
    "What's new this week?",
    "Make a weekend list for tonight",
    "Design a film course",
  ];
}
