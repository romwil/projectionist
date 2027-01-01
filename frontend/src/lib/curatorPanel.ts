/**
 * Pure helpers for the Ask the curator side panel (design/specs/system.md §7,
 * design/boards/system/curator-panel).
 */

import type {
  ChatMessage,
  ChatPageContext,
  ChatPageContextType,
  JsParam,
  LibraryItem,
} from "../api/types";
import { activeVoice, curatorDisplayName, memberCuratorName } from "./curatorName";

export type CuratorPanelContext = ChatPageContext & {
  year?: string | number | null;
};

const VALID_TYPES = new Set<ChatPageContextType>([
  "title",
  "person",
  "channel",
  "episode",
  "page",
]);

/** Clean wire payload for POST /api/chat and POST /api/chat/stream. */
export function serializeCuratorContext(
  ctx: CuratorPanelContext | null | undefined,
): ChatPageContext | undefined {
  if (!ctx || !VALID_TYPES.has(ctx.type)) return undefined;
  const id = String(ctx.id || "").trim();
  if (!id) return undefined;
  const out: ChatPageContext = { type: ctx.type, id: id.slice(0, 200) };
  const label = curatorContextLabel(ctx);
  if (label) out.title = label.slice(0, 200);
  if (typeof ctx.position_s === "number" && Number.isFinite(ctx.position_s) && ctx.position_s >= 0) {
    out.position_s = Math.floor(ctx.position_s);
  }
  return out;
}

/** Human-readable label shown inside the panel's context chip ("About ..."). */
export function curatorContextLabel(ctx: CuratorPanelContext | null | undefined): string {
  if (!ctx) return "";
  const base = String(ctx.title || "").trim();
  const year = ctx.year != null ? String(ctx.year).trim() : "";
  if (base) {
    if (year && !base.includes(`(${year})`)) {
      return `${base} (${year})`;
    }
    return base;
  }
  return String(ctx.id || "").trim();
}

/** Material Symbols icon ligature (from shipped subset) for the context chip. */
export function curatorContextIcon(type: ChatPageContextType | string | undefined): string {
  switch (type) {
    case "title":
      return "movie";
    case "episode":
      return "tv";
    case "channel":
      return "live_tv";
    case "person":
      return "group";
    default:
      return "explore";
  }
}

export type CuratorPanelIdentity = {
  name: string;
  initial: string;
  tagline: string;
  placeholder: string;
};

/** Resolve header avatar initial, name, tagline, and input placeholder. */
export function curatorPanelIdentity(
  persona: JsParam | null | undefined,
  voices: JsParam[] | null | undefined,
  activePersonaId?: string | null,
  chosen?: Parameters<typeof memberCuratorName>[0],
): CuratorPanelIdentity {
  const voice = activeVoice(voices, activePersonaId);
  // A conversation held with another voice keeps that voice's name, as in Chat.
  const another =
    voice?.id === activePersonaId && !voice?.is_default && voice?.id !== chosen?.activeCuratorId;
  const name =
    chosen && voice && another
      ? curatorDisplayName(null, voice)
      : memberCuratorName(chosen, persona, voice);
  const initialSource = name.replace(/[^a-zA-Z0-9]/g, "");
  const initial = (initialSource.slice(0, 1) || "C").toUpperCase();
  const descriptor = String(
    voice?.tagline ||
      voice?.archetype ||
      voice?.description ||
      persona?.tagline ||
      persona?.archetype ||
      "",
  )
    .trim()
    .split(/[.!?\n]/)[0]
    .trim();
  const tagline = descriptor ? `Your curator · ${descriptor}` : "Your curator";
  const placeholder = name === "Your curator" ? "Ask your curator…" : `Ask ${name}…`;
  return { name, initial, tagline, placeholder };
}

const DEFAULT_SUGGESTIONS: Record<ChatPageContextType | "default", string[]> = {
  title: ["Who's in it?", "Something shorter", "More like this"],
  person: ["Where should I start?", "Best rated", "In my library"],
  episode: ["Recap before this", "Who directed this?", "More like this"],
  channel: ["What's on next?", "Something similar", "Why this pick?"],
  page: ["What should I watch tonight?", "Something under 90 min", "Hidden gems in my library"],
  default: ["What should I watch tonight?", "Something under 90 min", "Hidden gems in my library"],
};

/** Three clickable prompt chips: prefer latest assistant follow-ups when present. */
export function curatorPanelSuggestions(
  ctx: CuratorPanelContext | null | undefined,
  messages: ChatMessage[] = [],
): string[] {
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    const msg = messages[i];
    if (msg?.role !== "assistant") continue;
    const blocks = Array.isArray(msg.blocks) ? msg.blocks : [];
    for (const block of blocks) {
      if (block?.type === "suggested_replies" && Array.isArray(block.items)) {
        const cleaned = block.items
          .map((item: JsParam) =>
            typeof item === "string"
              ? item.trim()
              : String(item?.label || item?.text || "").trim(),
          )
          .filter(Boolean);
        if (cleaned.length) {
          return [...new Set(cleaned)].slice(0, 3);
        }
      }
    }
    break;
  }
  const key = ctx?.type && VALID_TYPES.has(ctx.type) ? ctx.type : "default";
  return DEFAULT_SUGGESTIONS[key];
}

/** Plain text content extracted from a ChatMessage's blocks (or fallback .content). */
export function extractMessageText(message: ChatMessage | null | undefined): string {
  if (!message) return "";
  const blocks = Array.isArray(message.blocks) ? message.blocks : [];
  const textParts = blocks
    .filter((b) => b?.type === "text" && typeof b.content === "string")
    .map((b) => String(b.content).trim())
    .filter(Boolean);
  if (textParts.length) return textParts.join("\n\n");
  return String(message.content || "").trim();
}

export type AnswerSource = { title: string; url: string; license: string };

/** The pages the curator read for an answer. */
export function answerSources(blocks: JsParam): AnswerSource[] {
  const list: JsParam[] = Array.isArray(blocks) ? blocks : [];
  return list
    .filter((block) => block?.type === "sources" && Array.isArray(block.items))
    .flatMap((block) => block.items)
    .filter((item: JsParam) => item?.title && String(item.url).startsWith("https://"));
}

/** True when the server flagged the reply as cut off at the model's output ceiling. */
export function isMessageTruncated(message: ChatMessage | null | undefined): boolean {
  if (!message || !Array.isArray(message.blocks)) return false;
  return message.blocks.some((b) => b?.type === "text" && b?.truncated === true);
}

/** Prompt sent when the member taps Continue on a cut-off reply. */
export const CONTINUE_PROMPT = "Please continue exactly where you left off.";

/** Inline title cards extracted from a ChatMessage's blocks. */
export function extractMessageCards(message: ChatMessage | null | undefined): LibraryItem[] {
  if (!message || !Array.isArray(message.blocks)) return [];
  const cards: LibraryItem[] = [];
  for (const block of message.blocks) {
    if (block?.type === "title_cards" && Array.isArray(block.items)) {
      for (const item of block.items) {
        if (item && typeof item === "object" && item.title) {
          cards.push(item as LibraryItem);
        }
      }
    }
  }
  return cards.slice(0, 4);
}

/** Format runtime minutes as e.g. "1h 32m" or "48m". */
export function formatShortRuntime(minutes: number | string | null | undefined): string {
  const mins = Number(minutes);
  if (!Number.isFinite(mins) || mins <= 0) return "";
  const rounded = Math.round(mins);
  const hours = Math.floor(rounded / 60);
  const rem = rounded % 60;
  if (hours && rem) return `${hours}h ${rem}m`;
  if (hours) return `${hours}h`;
  return `${rem}m`;
}

/** Card metadata line matching the board: "Comedy · 1h 32m · in your library". */
export function formatCardSubtitle(item: LibraryItem): string {
  const parts: string[] = [];
  const genres = Array.isArray(item.genres) ? item.genres : [];
  if (genres[0]) parts.push(String(genres[0]).trim());
  const runtime = formatShortRuntime(
    item.runtime_minutes ?? (item.duration_ms ? Number(item.duration_ms) / 60000 : null),
  );
  if (runtime) parts.push(runtime);
  if (item.in_library) parts.push("in your library");
  return parts.join(" · ");
}

/** Stable key for tracking Watchlist state on an inline recommendation card. */
export function cardWatchlistKey(item: LibraryItem): string {
  if (item.rating_key || item.plex_rating_key) {
    return `rk:${String(item.rating_key || item.plex_rating_key)}`;
  }
  if (item.tmdb_id) {
    return `tmdb:${String(item.media_type || "movie")}:${String(item.tmdb_id)}`;
  }
  return `title:${String(item.title || "")}:${String(item.year || "")}`;
}
