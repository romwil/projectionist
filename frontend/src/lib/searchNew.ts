import type { LibraryItem } from "../api/types";
import { titleDetailPath } from "./titleLinks";

export const SEARCH_DEBOUNCE_MS = 220;
export const MAX_RECENT_SEARCHES = 8;

export const DEFAULT_SEARCH_STARTERS: readonly string[] = [
  "Something sharp under 100 minutes",
  "A rainy-night mystery",
  "A great film we haven't watched yet",
];

export type SearchScopeId = "all" | "titles" | "plot" | "beyond";

export interface SearchScopeTab {
  id: SearchScopeId;
  label: string;
  count: number;
}

export interface HighlightSegment {
  text: string;
  match: boolean;
}

export interface SplitSearchResult {
  topMatch: LibraryItem | null;
  titleMatches: LibraryItem[];
  plotMatches: LibraryItem[];
}

export function recentStorageKey(userId?: string | number | null): string {
  const id = userId != null && String(userId).trim() ? String(userId).trim() : "anon";
  return `projectionist.search.recent.v1:${id}`;
}

export function normalizeQuery(raw: unknown): string {
  return String(raw ?? "")
    .replace(/\s+/g, " ")
    .trim();
}

export function loadRecentSearches(
  storage: Pick<Storage, "getItem"> | null | undefined,
  userId?: string | number | null,
): string[] {
  if (!storage) return [];
  try {
    const raw = storage.getItem(recentStorageKey(userId));
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    const out: string[] = [];
    const seen = new Set<string>();
    for (const entry of parsed) {
      const clean = normalizeQuery(entry);
      if (!clean) continue;
      const key = clean.toLowerCase();
      if (seen.has(key)) continue;
      seen.add(key);
      out.push(clean);
      if (out.length >= MAX_RECENT_SEARCHES) break;
    }
    return out;
  } catch {
    return [];
  }
}

export function saveRecentSearches(
  storage: Pick<Storage, "setItem"> | null | undefined,
  userId: string | number | null | undefined,
  queries: string[],
): void {
  if (!storage) return;
  try {
    storage.setItem(
      recentStorageKey(userId),
      JSON.stringify(queries.slice(0, MAX_RECENT_SEARCHES)),
    );
  } catch {
    // Ignore storage quota / private-mode failures.
  }
}

export function recordRecentSearch(list: readonly string[], rawQuery: string): string[] {
  const clean = normalizeQuery(rawQuery);
  if (!clean) return [...list];
  const key = clean.toLowerCase();
  const next = [clean, ...list.filter((entry) => entry.toLowerCase() !== key)];
  return next.slice(0, MAX_RECENT_SEARCHES);
}

export function removeRecentSearch(list: readonly string[], rawQuery: string): string[] {
  const key = normalizeQuery(rawQuery).toLowerCase();
  if (!key) return [...list];
  return list.filter((entry) => entry.toLowerCase() !== key);
}

/**
 * Extract safe alphanumeric tokens from a user query for FTS5 MATCH.
 * Each token is double-quoted so FTS5 operators (AND/OR/NOT/NEAR/:/*)
 * and punctuation can never produce a syntax error.
 */
export function extractSearchTokens(rawQuery: string): string[] {
  const clean = normalizeQuery(rawQuery);
  if (!clean) return [];
  const matches = clean.match(/[\p{L}\p{N}]+/gu) || [];
  const tokens: string[] = [];
  const seen = new Set<string>();
  for (const token of matches) {
    const lower = token.toLowerCase();
    if (lower.length < 2 || seen.has(lower)) continue;
    seen.add(lower);
    tokens.push(lower);
    if (tokens.length >= 6) break;
  }
  return tokens;
}

export function buildSafeFtsPlotQuery(rawQuery: string): string {
  const tokens = extractSearchTokens(rawQuery);
  if (!tokens.length) return "";
  return tokens.map((token) => `"${token}"`).join(" ");
}

export function searchItemKey(item: LibraryItem | null | undefined): string {
  if (!item) return "";
  const rk = String(item.rating_key ?? item.plex_rating_key ?? "").trim();
  if (rk) return `rk:${rk}`;
  if (item.id != null && String(item.id).trim()) return `id:${String(item.id).trim()}`;
  const tmdb = item.tmdb_id != null ? `tmdb:${item.tmdb_id}` : "";
  const tvdb = item.tvdb_id != null ? `tvdb:${item.tvdb_id}` : "";
  if (tmdb || tvdb) return `${item.media_type || "movie"}:${tmdb}:${tvdb}`;
  return `t:${String(item.title || "")
    .trim()
    .toLowerCase()}:${String(item.year || "")}`;
}

function scoreTitleMatch(title: string, queryLower: string, tokens: string[]): number {
  const t = title.trim().toLowerCase();
  if (!t || !queryLower) return 0;
  if (t === queryLower) return 100;
  if (t.startsWith(queryLower)) return 85;
  if (t.includes(queryLower)) return 70;
  if (tokens.length > 0 && tokens.every((tok) => t.includes(tok))) return 55;
  return 0;
}

export function splitSearchResults(
  rawQuery: string,
  primaryItems: readonly LibraryItem[] = [],
  plotItems: readonly LibraryItem[] = [],
): SplitSearchResult {
  const queryLower = normalizeQuery(rawQuery).toLowerCase();
  if (!queryLower) {
    return { topMatch: null, titleMatches: [], plotMatches: [] };
  }
  const tokens = extractSearchTokens(rawQuery);

  const scoredTitles: Array<{ item: LibraryItem; score: number; order: number }> = [];
  const plotCandidates: LibraryItem[] = [];
  const seenKeys = new Set<string>();

  const consider = (item: LibraryItem, idx: number, fromPlotSource: boolean) => {
    if (!item || !item.title) return;
    const key = searchItemKey(item);
    if (key && seenKeys.has(key)) return;
    if (key) seenKeys.add(key);

    const score = scoreTitleMatch(String(item.title), queryLower, tokens);
    if (score > 0) {
      scoredTitles.push({ item, score, order: idx });
      return;
    }
    const summaryLower = String(item.summary || "").toLowerCase();
    const summaryHits =
      summaryLower.includes(queryLower) ||
      (tokens.length > 0 && tokens.some((tok) => summaryLower.includes(tok)));
    if (fromPlotSource || summaryHits) {
      plotCandidates.push(item);
    } else {
      // Fallback: if the server returned this item for the query (e.g. director/cast/alias),
      // surface it under titles so no matched library title is silently dropped.
      scoredTitles.push({ item, score: 25, order: idx });
    }
  };

  primaryItems.forEach((item, idx) => consider(item, idx, false));
  plotItems.forEach((item, idx) => consider(item, primaryItems.length + idx, true));

  scoredTitles.sort((a, b) => b.score - a.score || a.order - b.order);
  const titleMatches = scoredTitles.map((entry) => entry.item);
  const topMatch = titleMatches.length > 0 ? titleMatches[0] : null;

  return {
    topMatch,
    titleMatches,
    plotMatches: plotCandidates,
  };
}

export function extractSnippet(summary: string, rawQuery: string, maxLen = 190): string {
  const clean = String(summary || "")
    .replace(/\s+/g, " ")
    .trim();
  if (!clean) return "";
  if (clean.length <= maxLen) return clean;

  const lower = clean.toLowerCase();
  const queryLower = normalizeQuery(rawQuery).toLowerCase();
  const tokens = extractSearchTokens(rawQuery);

  let hitIdx = queryLower ? lower.indexOf(queryLower) : -1;
  if (hitIdx < 0) {
    for (const tok of tokens) {
      const pos = lower.indexOf(tok);
      if (pos >= 0) {
        hitIdx = pos;
        break;
      }
    }
  }

  let start = 0;
  if (hitIdx > Math.floor(maxLen * 0.45)) {
    start = Math.max(0, hitIdx - Math.floor(maxLen * 0.35));
    const spaceAfter = clean.indexOf(" ", start);
    if (spaceAfter > 0 && spaceAfter < hitIdx) {
      start = spaceAfter + 1;
    }
  }

  let end = Math.min(clean.length, start + maxLen);
  if (end < clean.length) {
    const lastSpace = clean.lastIndexOf(" ", end);
    if (lastSpace > start + Math.floor(maxLen * 0.5)) {
      end = lastSpace;
    }
  }

  const prefix = start > 0 ? "…" : "";
  const suffix = end < clean.length ? "…" : "";
  return `${prefix}${clean.slice(start, end).trim()}${suffix}`;
}

export function buildHighlightSegments(text: string, rawQuery: string): HighlightSegment[] {
  if (!text) return [];
  const queryClean = normalizeQuery(rawQuery);
  const tokens = extractSearchTokens(queryClean);
  const patterns: string[] = [];
  if (queryClean.length >= 2) {
    patterns.push(queryClean);
  }
  for (const tok of tokens) {
    if (tok.toLowerCase() !== queryClean.toLowerCase()) {
      patterns.push(tok);
    }
  }
  if (!patterns.length) return [{ text, match: false }];

  const escaped = patterns
    .sort((a, b) => b.length - a.length)
    .map((p) => p.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const regex = new RegExp(`(${escaped.join("|")})`, "gi");
  const parts = text.split(regex);
  const segments: HighlightSegment[] = [];
  for (const part of parts) {
    if (!part) continue;
    const isMatch = patterns.some((p) => p.toLowerCase() === part.toLowerCase());
    segments.push({ text: part, match: isMatch });
  }
  return segments;
}

export function formatDurationCompact(durationMs: unknown): string {
  const ms = Number(durationMs);
  if (!Number.isFinite(ms) || ms <= 0) return "";
  const totalMinutes = Math.round(ms / 60000);
  if (totalMinutes < 1) return "";
  const hours = Math.floor(totalMinutes / 60);
  const mins = totalMinutes % 60;
  if (hours === 0) return `${mins}m`;
  if (mins === 0) return `${hours}h`;
  return `${hours}h ${mins}m`;
}

export function formatResultFacts(item: LibraryItem | null | undefined): string {
  if (!item) return "";
  const parts: string[] = [];
  if (item.year) parts.push(String(item.year));
  if (Array.isArray(item.genres) && item.genres.length > 0 && item.genres[0]) {
    parts.push(String(item.genres[0]));
  } else {
    parts.push(formatMediaKindLabel(item));
  }
  const runtime = formatDurationCompact(item.duration_ms);
  if (runtime) parts.push(runtime);
  return parts.join(" · ");
}

export function formatMediaKindLabel(item: LibraryItem | null | undefined): string {
  return String(item?.media_type || "").toLowerCase() === "show" ? "TV" : "Movie";
}

export function searchWatchHref(item: LibraryItem | null | undefined): string | null {
  if (!item) return null;
  const rk = String(item.rating_key ?? item.plex_rating_key ?? "").trim();
  if (rk) return `/watch/${encodeURIComponent(rk)}`;
  return titleDetailPath(item);
}

export function isItemWatched(item: LibraryItem | null | undefined): boolean {
  if (!item) return false;
  const totalEp = Number(item.total_episode_count || 0);
  if (totalEp > 0) {
    return item.unwatched_episode_count != null && Number(item.unwatched_episode_count) === 0;
  }
  return Number(item.view_count || 0) > 0;
}

export function itemProgressPercent(item: LibraryItem | null | undefined): number {
  if (!item) return 0;
  const offset = Number(item.view_offset_ms || 0);
  const dur = Number(item.duration_ms || 0);
  if (offset <= 0 || dur <= 0) return 0;
  const pct = Math.round((offset / dur) * 100);
  if (pct <= 0 || pct >= 98) return 0;
  return Math.max(4, pct);
}

export function availableSearchScopes({
  titleCount,
  plotCount,
  beyondCount,
  beyondLoaded,
}: {
  titleCount: number;
  plotCount: number;
  beyondCount: number;
  beyondLoaded: boolean;
}): SearchScopeTab[] {
  const showBeyond = beyondLoaded && beyondCount > 0;
  const total = titleCount + plotCount + (showBeyond ? beyondCount : 0);
  if (total <= 0) return [];

  const tabs: SearchScopeTab[] = [{ id: "all", label: "All", count: total }];
  if (titleCount > 0) tabs.push({ id: "titles", label: "Titles", count: titleCount });
  if (plotCount > 0) tabs.push({ id: "plot", label: "Plot", count: plotCount });
  if (showBeyond) tabs.push({ id: "beyond", label: "Beyond", count: beyondCount });
  return tabs;
}

export function isEditableEventTarget(target: EventTarget | null): boolean {
  if (!target || typeof target !== "object") return false;
  const el = target as HTMLElement;
  const tag = String(el.tagName || "").toLowerCase();
  if (tag === "input" || tag === "textarea" || tag === "select") return true;
  if (el.isContentEditable) return true;
  return false;
}

export function resolveSearchStarters(
  persona: Record<string, unknown> | null | undefined,
): string[] {
  const ui = persona?.persona_ui as Record<string, unknown> | undefined;
  const raw = Array.isArray(ui?.welcome_starters) ? ui.welcome_starters : [];
  const cleaned = raw
    .map((entry) => String(entry || "").trim())
    .filter(Boolean)
    .slice(0, 3);
  if (cleaned.length > 0) return cleaned;
  return [...DEFAULT_SEARCH_STARTERS];
}
