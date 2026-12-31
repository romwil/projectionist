/** Pure helpers for the redesigned Explore page (`ex-*`). */

import type { LibraryItem } from "../api/types";
import { formatRemainingDuration, formatRuntimeMinutes } from "./titleDetailNew";

export type NewCollectionTab = "all" | "movie" | "show" | "recent_releases";

export type ExploreHeroMode = "curated" | "no-llm" | "first-run";

export interface ExploreHeroCandidate {
  item: Record<string, any>;
  reasonSentence: string;
  seedTitle: string;
  accent?: string | null;
  backdropUrl?: string;
  posterUrl?: string;
}

export const TONIGHT_PROGRAMME_LIMIT = 6;

export interface ExploreHeroSelection {
  mode: ExploreHeroMode;
  candidates: ExploreHeroCandidate[];
}

export interface ContinueCardItem {
  key: string;
  item: Record<string, any>;
  title: string;
  subtitle: string;
  imageUrl: string;
  playRatingKey: string;
  progressPct: number;
  isNewEpisode: boolean;
}

export interface RediscoverCardItem {
  id: "revisit" | "on_this_day" | "afterglow";
  kicker: string;
  item: Record<string, any>;
  sentence: string;
  seeAllTo: string;
}

const WEEKDAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];

export function formatTonightEyebrow(now: Date = new Date()): string {
  const day = WEEKDAYS[now.getDay()] || "Tonight";
  return `Tonight · ${day}`;
}

export function extractItemReason(item: Record<string, any> | null | undefined): {
  sentence: string;
  seedTitle: string;
} {
  if (!item || typeof item !== "object") return { sentence: "", seedTitle: "" };
  const rawReason = item.reason;
  if (rawReason && typeof rawReason === "object") {
    const sentence = String(rawReason.sentence || "").trim();
    const seedTitle = String(rawReason.seed_title || "").trim();
    if (sentence) return { sentence, seedTitle };
  }
  const bridge = item.specific_bridge;
  if (bridge && typeof bridge === "object") {
    const sentence = String(bridge.sentence || "").trim();
    const seedTitle = String(bridge.seed_title || "").trim();
    if (sentence) return { sentence, seedTitle };
  }
  const text = String(item.recommendation_reason || item.why || "").trim();
  const seedTitle = String(item.seed_title || "").trim();
  return { sentence: text, seedTitle };
}

function itemIdentityKey(item: Record<string, any> | null | undefined): string {
  if (!item) return "";
  return [
    item.media_type || "",
    item.tmdb_id ?? "",
    item.rating_key || item.plex_rating_key || "",
    String(item.title || "").toLowerCase(),
  ].join("|");
}

/**
 * Choose Tonight hero candidates and mode:
 * - Curated: top For you items with a specific reason, then Pick for me items
 * - No LLM: non-LLM pick (no reason sentence, curator line "Tonight's pick")
 * - First-run (no viewing history): highest-rated recent arrivals ("Start here", no reason)
 */
export function selectTonightHeroCandidates({
  forYou = [],
  pickForMe = [],
  recentlyAdded = [],
  llmConfigured = true,
}: {
  forYou?: Array<Record<string, any>>;
  pickForMe?: Array<Record<string, any>>;
  recentlyAdded?: Array<Record<string, any>>;
  llmConfigured?: boolean;
}): ExploreHeroSelection {
  const seen = new Set<string>();
  const pushUnique = (
    list: ExploreHeroCandidate[],
    item: Record<string, any>,
    includeReason: boolean,
  ) => {
    const key = itemIdentityKey(item);
    if (!key || seen.has(key)) return;
    seen.add(key);
    const reason = includeReason ? extractItemReason(item) : { sentence: "", seedTitle: "" };
    list.push({
      item,
      reasonSentence: reason.sentence,
      seedTitle: reason.seedTitle,
    });
  };

  if (!llmConfigured) {
    const candidates: ExploreHeroCandidate[] = [];
    for (const item of pickForMe) pushUnique(candidates, item, false);
    for (const item of forYou) pushUnique(candidates, item, false);
    if (candidates.length === 0) {
      const sorted = [...recentlyAdded].sort(
        (a, b) => Number(b?.rating || 0) - Number(a?.rating || 0),
      );
      for (const item of sorted) pushUnique(candidates, item, false);
    }
    return { mode: "no-llm", candidates };
  }

  const curated: ExploreHeroCandidate[] = [];
  // Prefer For you items that carry a specific reason
  for (const item of forYou) {
    const { sentence } = extractItemReason(item);
    if (sentence) pushUnique(curated, item, true);
  }
  for (const item of pickForMe) {
    pushUnique(curated, item, true);
  }
  for (const item of forYou) {
    pushUnique(curated, item, true);
  }
  if (curated.length > 0) {
    return { mode: "curated", candidates: curated };
  }

  // First-run: no viewing history yet -> best-rated recent arrivals
  const sortedArrivals = [...recentlyAdded].sort(
    (a, b) => Number(b?.rating || 0) - Number(a?.rating || 0),
  );
  const firstRun: ExploreHeroCandidate[] = [];
  for (const item of sortedArrivals) {
    pushUnique(firstRun, item, false);
  }
  return { mode: "first-run", candidates: firstRun };
}

function capHeroCandidates(candidates: ExploreHeroCandidate[]): ExploreHeroCandidate[] {
  return candidates.slice(0, TONIGHT_PROGRAMME_LIMIT);
}

function isTonightBlock(value: unknown): value is { mode?: unknown; items: unknown[] } {
  return Boolean(
    value && typeof value === "object" && Array.isArray((value as { items?: unknown }).items),
  );
}

function heroModeFromTonight(mode: unknown): ExploreHeroMode {
  if (mode === "curated" || mode === "no-llm" || mode === "first-run") return mode;
  return "first-run";
}

/** Map `hub.tonight` (brief 45) onto the hero's candidate list. Missing field → null. */
export function heroSelectionFromHubTonight(
  hub: Record<string, any> | null | undefined,
): ExploreHeroSelection | null {
  const tonight = hub?.tonight;
  if (!isTonightBlock(tonight)) return null;
  const candidates: ExploreHeroCandidate[] = [];
  for (const entry of tonight.items) {
    if (!entry || typeof entry !== "object") continue;
    const raw = (entry as { item?: unknown }).item;
    if (!raw || typeof raw !== "object") continue;
    const item = { ...(raw as Record<string, any>) };
    const backdropUrl = String(
      (entry as { backdrop_url?: unknown }).backdrop_url || item.backdrop_url || "",
    ).trim();
    const posterUrl = String(
      (entry as { poster_url?: unknown }).poster_url || item.poster_url || "",
    ).trim();
    if (backdropUrl) item.backdrop_url = backdropUrl;
    if (posterUrl) item.poster_url = posterUrl;
    const reason = (entry as { reason?: { sentence?: unknown; seed_title?: unknown } }).reason;
    const accentRaw = (entry as { accent?: unknown }).accent;
    const accent = typeof accentRaw === "string" && accentRaw.trim() ? accentRaw.trim() : null;
    candidates.push({
      item,
      reasonSentence: String(reason?.sentence || "").trim(),
      seedTitle: String(reason?.seed_title || "").trim(),
      accent,
      backdropUrl,
      posterUrl,
    });
  }
  return { mode: heroModeFromTonight(tonight.mode), candidates: capHeroCandidates(candidates) };
}

/** Prefer `hub.tonight`; fall back to the local chooser only when that field is missing. */
export function resolveTonightHeroSelection({
  hub,
  forYou = [],
  pickForMe = [],
  recentlyAdded = [],
  llmConfigured = true,
}: {
  hub?: Record<string, any> | null;
  forYou?: Array<Record<string, any>>;
  pickForMe?: Array<Record<string, any>>;
  recentlyAdded?: Array<Record<string, any>>;
  llmConfigured?: boolean;
}): ExploreHeroSelection {
  const fromHub = heroSelectionFromHubTonight(hub);
  if (fromHub) return fromHub;
  const local = selectTonightHeroCandidates({ forYou, pickForMe, recentlyAdded, llmConfigured });
  return { ...local, candidates: capHeroCandidates(local.candidates) };
}

export function formatContinueSubtitle(item: Record<string, any>, isNewEpisode: boolean): string {
  const s = item?.season_number;
  const e = item?.episode_number;
  const epTag = s != null && e != null ? `S${s} E${e}` : String(item?.episode_code || "").trim();

  if (isNewEpisode) {
    const epTitle = String(item?.episode_title || "").trim();
    return [epTag, epTitle].filter(Boolean).join(" · ") || "New episode";
  }

  const totalMs = Number(item?.duration_ms || item?.total_ms || 0);
  const offsetMs = Number(item?.view_offset_ms || item?.offset_ms || 0);
  const remainingMs =
    Number(item?.remaining_ms || 0) ||
    (totalMs > 0 && offsetMs > 0 ? Math.max(0, totalMs - offsetMs) : 0);
  const left = formatRemainingDuration(remainingMs);
  if (epTag && left) return `${epTag} · ${left}`;
  if (left) return left;
  if (epTag) return epTag;
  const runtime = formatRuntimeMinutes(item?.runtime_minutes);
  return runtime || "In progress";
}

export function computeContinueProgressPct(item: Record<string, any>): number {
  const explicit = Number(item?.progress_pct);
  if (Number.isFinite(explicit) && explicit > 0) {
    return Math.max(2, Math.min(99, Math.round(explicit)));
  }
  const totalMs = Number(item?.duration_ms || item?.total_ms || 0);
  const offsetMs = Number(item?.view_offset_ms || item?.offset_ms || 0);
  if (totalMs > 0 && offsetMs > 0) {
    return Math.max(2, Math.min(99, Math.round((offsetMs / totalMs) * 100)));
  }
  return 0;
}

/** Merge Continue Watching with episodes new to this member. */
export function mergeContinueItems(
  continueWatching: Array<Record<string, any>> = [],
  newEpisodes: Array<Record<string, any>> = [],
): ContinueCardItem[] {
  const out: ContinueCardItem[] = [];
  const seen = new Set<string>();

  for (const item of continueWatching) {
    if (!item || typeof item !== "object") continue;
    const playKey = String(
      item.episode_rating_key || item.plex_rating_key || item.rating_key || "",
    ).trim();
    const key = playKey || itemIdentityKey(item);
    if (!key || seen.has(key)) continue;
    seen.add(key);
    out.push({
      key,
      item,
      title: String(item.show_title || item.title || "Untitled").trim(),
      subtitle: formatContinueSubtitle(item, false),
      imageUrl: String(
        item.still_url || item.backdrop_url || item.thumb_url || item.poster_url || "",
      ).trim(),
      playRatingKey: playKey,
      progressPct: computeContinueProgressPct(item),
      isNewEpisode: false,
    });
  }

  for (const ep of newEpisodes) {
    if (!ep || typeof ep !== "object") continue;
    const playKey = String(
      ep.episode_rating_key || ep.plex_rating_key || ep.rating_key || "",
    ).trim();
    const key = playKey || itemIdentityKey(ep);
    if (!key || seen.has(key)) continue;
    seen.add(key);
    out.push({
      key,
      item: ep,
      title: String(ep.show_title || ep.title || "Untitled").trim(),
      subtitle: formatContinueSubtitle(ep, true),
      imageUrl: String(
        ep.still_url || ep.backdrop_url || ep.thumb_url || ep.poster_url || "",
      ).trim(),
      playRatingKey: playKey,
      progressPct: 0,
      isNewEpisode: true,
    });
  }

  return out;
}

/** The Continue watching card for a pick: the same film, or the episode a picked show is at. */
export function continuingCardFor(
  item: Record<string, any> | null | undefined,
  playKey: string,
  cards: Pick<ContinueCardItem, "playRatingKey" | "item">[] = [],
): Pick<ContinueCardItem, "playRatingKey" | "item"> | null {
  const started = cards.filter(
    (card) => card.playRatingKey && Number(card.item?.view_offset_ms) > 0,
  );
  const same = playKey ? started.find((card) => card.playRatingKey === playKey) : null;
  // A pick that names an episode means that episode, not the one the member is at.
  if (same || !item?.tmdb_id || item.media_type !== "show" || item.episode_rating_key)
    return same || null;
  return (
    started.find(
      ({ item: at }) =>
        String(at.tmdb_id || "") === String(item.tmdb_id) && at.media_type !== "movie",
    ) || null
  );
}

export function filterNewCollectionItems(
  recentlyAdded: Array<Record<string, any>> = [],
  recentReleases: Array<Record<string, any>> = [],
  tab: NewCollectionTab = "all",
): Array<Record<string, any>> {
  if (tab === "recent_releases") {
    return recentReleases;
  }
  if (tab === "movie") {
    return recentlyAdded.filter((i) => String(i?.media_type || "movie") === "movie");
  }
  if (tab === "show") {
    return recentlyAdded.filter((i) => String(i?.media_type || "") === "show");
  }
  return recentlyAdded;
}

/** One page of "New in the collection" for a tab, loaded from that tab's own feed. */
export const NEW_COLLECTION_PAGE = 20;

export function collectionTabFeedRequest(tab: NewCollectionTab, offset: number) {
  const base = { offset: Math.max(0, offset || 0), limit: NEW_COLLECTION_PAGE };
  if (tab === "recent_releases") return { feed: "recent-releases" as const, days: 90, ...base };
  return {
    feed: "recently-added" as const,
    days: 30,
    ...(tab === "movie" || tab === "show" ? { mediaType: tab } : {}),
    ...base,
  };
}

export interface NewCollectionCardMeta {
  subtitle: string;
  episodeRatingKey: string;
  isSingleEpisode: boolean;
}

/**
 * Subtitle and click target metadata for "New in the collection" cards.
 * Single newly arrived episodes open the episode detail page; brand-new shows
 * and multi-episode batches open the show page.
 */
export function newCollectionCardMeta(
  item: Record<string, any> | null | undefined,
): NewCollectionCardMeta {
  if (!item || typeof item !== "object") {
    return { subtitle: "", episodeRatingKey: "", isSingleEpisode: false };
  }
  const kind = String(item.recent_arrival_kind || "")
    .trim()
    .toLowerCase();
  const epKey = String(item.episode_rating_key || item.play_rating_key || "").trim();
  const rawLabel = String(item.episode_label || "").trim();
  const s = item.season_number ?? item.continue_season;
  const e = item.episode_number ?? item.continue_episode;
  const epTitle = String(item.episode_title || item.continue_episode_title || "").trim();
  const computedLabel =
    rawLabel || [s != null && e != null ? `S${s}E${e}` : "", epTitle].filter(Boolean).join(" · ");

  if (
    epKey &&
    (kind === "episode" ||
      (kind === "" &&
        String(item.card_kind || "") === "recently_added_episode" &&
        Number(item.new_episode_count ?? 1) === 1))
  ) {
    return {
      subtitle: computedLabel || "New episode",
      episodeRatingKey: epKey,
      isSingleEpisode: true,
    };
  }

  if (kind === "episodes" || (Number(item.new_episode_count || 0) > 1 && computedLabel)) {
    const count = Number(item.new_episode_count || 0);
    return {
      subtitle: rawLabel || (count > 1 ? `${count} new episodes` : computedLabel),
      episodeRatingKey: "",
      isSingleEpisode: false,
    };
  }

  return {
    subtitle: item.year ? String(item.year) : "",
    episodeRatingKey: "",
    isSingleEpisode: false,
  };
}

function railItemKey(item: Record<string, any>): string {
  return String(item?.rating_key || item?.id || item?.tmdb_id || `${item?.title}|${item?.year}`);
}

/** Append items not already shown, keeping order. */
export function mergeRailItems(
  first: Array<Record<string, any>> = [],
  more: Array<Record<string, any>> = [],
): Array<Record<string, any>> {
  const seen = new Set(first.map(railItemKey));
  const out = [...first];
  for (const item of more) {
    const key = railItemKey(item);
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(item);
  }
  return out;
}

/** Whether a feed page says there is more after it. */
export function feedPageHasMore(
  payload: Record<string, any> | null | undefined,
  offset: number,
): boolean {
  if (typeof payload?.has_more === "boolean") return payload.has_more;
  const count = Array.isArray(payload?.items) ? payload!.items.length : 0;
  const total = Number(payload?.total);
  if (Number.isFinite(total) && total >= 0) return offset + count < total;
  return count >= NEW_COLLECTION_PAGE;
}

const COLLECTION_TAB_STORAGE_PREFIX = "projectionist:explore:new_tab:";
const VALID_TABS = new Set<NewCollectionTab>(["all", "movie", "show", "recent_releases"]);

export function loadSavedCollectionTab(userId: string | null | undefined): NewCollectionTab {
  try {
    const key = `${COLLECTION_TAB_STORAGE_PREFIX}${userId || "anon"}`;
    const raw = window.localStorage.getItem(key) as NewCollectionTab | null;
    if (raw && VALID_TABS.has(raw)) return raw;
  } catch {
    // Ignore storage failures
  }
  return "all";
}

export function saveCollectionTab(userId: string | null | undefined, tab: NewCollectionTab): void {
  try {
    const key = `${COLLECTION_TAB_STORAGE_PREFIX}${userId || "anon"}`;
    window.localStorage.setItem(key, tab);
  } catch {
    // Ignore storage failures
  }
}

export function buildRediscoverCards({
  revisit = [],
  onThisDay = [],
  afterglow = [],
}: {
  revisit?: Array<Record<string, any>>;
  onThisDay?: Array<Record<string, any>>;
  afterglow?: Array<Record<string, any>>;
}): RediscoverCardItem[] {
  const cards: RediscoverCardItem[] = [];
  if (revisit.length > 0) {
    const item = revisit[0];
    cards.push({
      id: "revisit",
      kicker: "REVISIT",
      item,
      sentence:
        String(item.why || item.recommendation_reason || "").trim() ||
        "Worth another evening from your favorites.",
      seeAllTo: "/explore/section/revisit-these",
    });
  }
  if (onThisDay.length > 0) {
    const item = onThisDay[0];
    cards.push({
      id: "on_this_day",
      kicker: "ON THIS DAY",
      item,
      sentence:
        String(item.anniversary_text || item.anniversary_context || item.why || "").trim() ||
        "Released on this day in cinema history.",
      seeAllTo: "/explore/section/on-this-day",
    });
  }
  if (afterglow.length > 0) {
    const item = afterglow[0];
    cards.push({
      id: "afterglow",
      kicker: "AFTERGLOW",
      item,
      sentence:
        String(item.why || item.recommendation_reason || "").trim() ||
        "A companion piece to what you watched recently.",
      seeAllTo: "/explore/section/afterglow",
    });
  }
  // Curator lines may carry Markdown bold; these cards show plain words.
  for (const card of cards) card.sentence = card.sentence.replaceAll("**", "");
  return cards;
}

export function formatHeroFactsLine(
  item: LibraryItem | Record<string, any> | null | undefined,
): string {
  if (!item) return "";
  const parts: string[] = [];
  if (item.year) parts.push(String(item.year));
  if (Array.isArray(item.genres) && item.genres.length > 0) {
    parts.push(item.genres.slice(0, 2).join(", "));
  }
  const rt = formatRuntimeMinutes(item.runtime_minutes);
  if (rt) parts.push(rt);
  if (item.content_rating) parts.push(String(item.content_rating));
  const score = Number(item.rating);
  if (Number.isFinite(score) && score > 0) {
    parts.push(`TMDB ${score.toFixed(1)}`);
  }
  return parts.join(" · ");
}
