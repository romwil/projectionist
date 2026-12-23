/**
 * Live Studio owner API (`/api/admin/live-studio`, behind `features.live_studio`).
 * Field names follow `projectionist/web/live_studio_routes.py`.
 */
import { api } from "./client";

const BASE = "/admin/live-studio";

export type StudioOrder = "in_order" | "rotate" | "shuffle" | "newest_first";
export type StudioPattern = "mix" | "marathon" | "pairs" | "feature";
export type StudioSourceKind =
  "list" | "collection" | "show" | "filter" | "items" | "holiday" | "recently_added";
export type StudioWeight = "low" | "normal" | "high";

export type StudioRules = {
  order?: StudioOrder;
  no_repeat_days?: number;
  skip_watched_days?: number;
  youth_max_rating?: string;
  /** null in a patch puts it back to the default (quarter-hour padding on). */
  pad_max_ms?: number | null;
  rebuild_at?: string;
  /** The owner's sentence the channel was drafted from (phase 3). */
  intent?: string;
  /** Curator restock when the channel runs thin: off, suggest (bell card) or auto (adds them). */
  restock?: StudioRestockMode;
  /** Between programmes (phase 4). null in a patch turns it off / back to the default. */
  station_ids?: { enabled: boolean; every: "programme" | "hour" } | null;
  filler?: { mode: "clips" | "card"; folders: string[] | null; trailers: boolean } | null;
  breaks?: "light" | "classic" | null;
  /** Who can watch: chosen members; null in a patch means everyone. */
  audience?: { user_ids: string[] } | null;
  [key: string]: unknown;
};

export type StudioRestockMode = "off" | "suggest" | "auto";

export type StudioLook = {
  colour?: number;
  logo_text?: string;
  [key: string]: unknown;
};

export type StudioAiring = {
  id: string;
  starts_at_ms: number;
  ends_at_ms: number;
  kind: "content" | "flex" | "special";
  rating_key: string | null;
  title: string | null;
  show_title: string | null;
  season: number | null;
  episode: number | null;
  media_type: string | null;
  content_rating: string | null;
  year: number | null;
  summary: string | null;
  source_id: string | null;
  block_id: string | null;
  pinned: boolean;
  why: string | null;
  block_pattern?: StudioPattern | null;
};

export type StudioHealthNote = { tone: "warn" | "err"; text: string };

export type StudioHealth = {
  state: "ok" | "warn" | "off" | "empty";
  label: string;
  notes: StudioHealthNote[];
  thinnest_day: { day: string; date: string; new_ms: number; day_ms: number; thin: boolean } | null;
  repeats: {
    airings: number;
    repeats: number;
    repeat_rate: number;
    repeated_titles: number;
    min_gap_days: number | null;
  };
  runtime: { fit: number; filler_min_per_hour: number };
  checked_at_ms: number;
};

export type StudioJob = {
  state?: string;
  kind?: string;
  error?: string | null;
  [key: string]: unknown;
};

export type StudioChannel = {
  id: string;
  number: number;
  name: string;
  icon_url: string;
  enabled: boolean;
  youth_safe: boolean;
  sort_order: number;
  rules: StudioRules;
  look: StudioLook;
  source_count: number;
  sources_brief: { kind: StudioSourceKind; label: string }[];
  block_count: number;
  block_patterns: StudioPattern[];
  programme_until_ms: number;
  on_now: StudioAiring | null;
  up_next: StudioAiring | null;
  tonight: StudioAiring | null;
  health: StudioHealth;
  job: StudioJob | null;
};

export type StudioBoardSummary = {
  on_air: number;
  total: number;
  built_to_ms: number;
  next_rebuild_at: string;
  needs_a_look: StudioHealthNote[];
};

export type StudioChannelList = {
  channels: StudioChannel[];
  count: number;
  board: StudioBoardSummary;
};

export function listStudioChannels(): Promise<StudioChannelList> {
  return api<StudioChannelList>(`${BASE}/channels`);
}

export function importStudioChannels(): Promise<{
  imported: unknown[];
  skipped: unknown[];
  built: number;
}> {
  return api(`${BASE}/import`, { method: "POST" });
}

export type StudioChannelCreate = {
  name: string;
  number?: number;
  enabled?: boolean;
  youth_safe?: boolean;
  rules?: StudioRules;
  look?: StudioLook;
  sources?: StudioSourceInput[];
  /** Blocks name the new sources by position: "#0" is the first. */
  blocks?: StudioBlockInput[];
};

export function createStudioChannel(
  body: StudioChannelCreate,
): Promise<{ id: string; number: number; job: StudioJob }> {
  return api(`${BASE}/channels`, { method: "POST", body: JSON.stringify(body) });
}

export type StudioChannelPatch = Partial<
  Pick<StudioChannel, "name" | "number" | "icon_url" | "enabled" | "youth_safe" | "rules" | "look">
>;

export function patchStudioChannel(
  id: string,
  patch: StudioChannelPatch,
): Promise<{ ok: boolean; job: StudioJob | null }> {
  return api(`${BASE}/channels/${encodeURIComponent(id)}`, {
    method: "PATCH",
    body: JSON.stringify(patch),
  });
}

export function deleteStudioChannel(id: string): Promise<{ ok: boolean }> {
  return api(`${BASE}/channels/${encodeURIComponent(id)}`, { method: "DELETE" });
}

export function reorderStudioChannels(ids: string[], renumber = true): Promise<{ ok: boolean }> {
  return api(`${BASE}/channels/reorder`, {
    method: "POST",
    body: JSON.stringify({ ids, renumber }),
  });
}

export function duplicateStudioChannel(
  id: string,
): Promise<{ id: string; number: number; enabled: boolean; job: StudioJob }> {
  return api(`${BASE}/channels/${encodeURIComponent(id)}/duplicate`, { method: "POST" });
}

export function rebuildStudioChannel(id: string): Promise<{ job: StudioJob }> {
  return api(`${BASE}/channels/${encodeURIComponent(id)}/rebuild`, { method: "POST" });
}

export function rebuildAllStudioChannels(): Promise<{ started: string[]; busy: string[] }> {
  return api(`${BASE}/rebuild-all`, { method: "POST" });
}

export function getStudioJob(id: string): Promise<StudioJob> {
  return api(`${BASE}/channels/${encodeURIComponent(id)}/job`);
}

// ── Sources (Pool) ─────────────────────────────────────────────────────────

export type StudioSourceInput = {
  kind: StudioSourceKind;
  ref?: string;
  label?: string;
  weight?: StudioWeight | number;
  order?: StudioOrder;
  media_scope?: "movies" | "tv" | "both";
  filters?: Record<string, unknown>;
  motif?: string;
  rating_keys?: string[];
  season_from?: number;
  season_to?: number;
  skip_specials?: boolean;
  no_repeat_days?: number;
  limit?: number;
};

export type StudioSource = {
  id: string;
  channel_id: string;
  kind: StudioSourceKind;
  ref: string;
  label: string;
  weight: number;
  position: number;
  rules: StudioSourceRules;
  match_count: number;
  match_minutes: number;
};

export type StudioSourceRules = {
  order?: StudioOrder;
  media_scope?: "movies" | "tv" | "both";
  season_from?: number;
  season_to?: number;
  skip_specials?: boolean;
  no_repeat_days?: number;
  limit?: number;
  filters?: Record<string, unknown>;
  motif?: string;
  rating_keys?: string[];
  imported_order?: boolean;
  curator_pick?: boolean;
  /** A holiday's lineup on a channel that joins holidays: airs only in its takeover block. */
  takeover_only?: boolean;
  /** The Curator restock source (phase 3). */
  restock?: boolean;
  [key: string]: unknown;
};

export type StudioBlock = {
  id: string;
  channel_id: string;
  days: string;
  start_min: number;
  end_min: number;
  pattern: StudioPattern;
  source_ids: string[];
  position: number;
  label: string;
  /** Feature pattern: the opening movie's source ("" = the block's sources). */
  feature_source_id: string;
};

export type StudioBlockInput = Omit<StudioBlock, "id" | "channel_id" | "position"> & {
  position?: number;
};

export type StudioSpecial = {
  id: string;
  channel_id: string;
  starts_at_ms: number;
  ends_at_ms: number;
  kind: "airing" | "takeover";
  payload: Record<string, unknown>;
  notify: boolean;
};

export type StudioChannelDetail = StudioChannel & {
  sources: StudioSource[];
  blocks: StudioBlock[];
  specials: StudioSpecial[];
};

const ch = (id: string) => `${BASE}/channels/${encodeURIComponent(id)}`;

export function getStudioChannel(id: string): Promise<StudioChannelDetail> {
  return api<StudioChannelDetail>(ch(id));
}

export function putStudioRules(
  id: string,
  rules: StudioRules,
): Promise<{ ok: boolean; job: StudioJob }> {
  return api(`${ch(id)}/rules`, { method: "PUT", body: JSON.stringify(rules) });
}

export function addStudioSource(
  id: string,
  source: StudioSourceInput,
): Promise<{ id: string; match_count: number; match_minutes: number; job: StudioJob }> {
  return api(`${ch(id)}/sources`, { method: "POST", body: JSON.stringify(source) });
}

export type StudioSourcePatch = {
  ref?: string;
  label?: string;
  weight?: StudioWeight | number;
  position?: number;
  /** Merged into the source's rules; `null` clears an override (the channel's rule applies). */
  rules?: Record<string, unknown>;
};

export function patchStudioSource(
  id: string,
  sourceId: string,
  patch: StudioSourcePatch,
): Promise<{ ok: boolean }> {
  return api(`${ch(id)}/sources/${encodeURIComponent(sourceId)}`, {
    method: "PATCH",
    body: JSON.stringify(patch),
  });
}

export function deleteStudioSource(id: string, sourceId: string): Promise<{ ok: boolean }> {
  return api(`${ch(id)}/sources/${encodeURIComponent(sourceId)}`, { method: "DELETE" });
}

export type StudioProbe = {
  match_count: number;
  match_minutes: number;
  sample: {
    title: string;
    show_title: string;
    season: number | null;
    episode: number | null;
    year: number | null;
  }[];
};

export function probeStudioSource(
  id: string,
  source: StudioSourceInput,
  signal?: AbortSignal,
): Promise<StudioProbe> {
  return api<StudioProbe>(`${ch(id)}/sources/probe`, {
    method: "POST",
    body: JSON.stringify(source),
    signal,
  });
}

export type StudioPickerShow = {
  rating_key: string;
  title: string;
  year: number | null;
  genres: string[];
  season_count: number;
  seasons: number[];
  has_specials: boolean;
  episode_count: number;
  minutes: number;
};

export function studioPickerShows(
  params: { q?: string; genre?: string },
  signal?: AbortSignal,
): Promise<{ shows: StudioPickerShow[]; genres: string[] }> {
  const qs = new URLSearchParams();
  if (params.q) qs.set("q", params.q);
  if (params.genre) qs.set("genre", params.genre);
  return api(`${BASE}/picker/shows?${qs.toString()}`, { signal });
}

export type StudioAiringAction = "pin" | "unpin" | "skip" | "swap" | "air-next";

export type StudioAiringEdit = {
  airing_id: string;
  action: StudioAiringAction;
  rating_key?: string;
};

export type StudioSpecialInput = {
  kind: "airing" | "takeover";
  starts_at_ms: number;
  ends_at_ms?: number | null;
  notify?: boolean;
  rating_key?: string;
  title?: string;
  why?: string;
  pattern?: StudioPattern;
  source_ids?: string[];
};

export type StudioPreviewEdits = {
  channel?: StudioChannelPatch;
  sources?: StudioSourceInput[];
  blocks?: StudioBlockInput[];
  hours?: number;
  /** Unsaved Programme edits: replayed on the server and rolled back. */
  airing_edits?: StudioAiringEdit[];
  specials?: StudioSpecialInput[];
};

export function previewStudioChannel(
  id: string,
  edits: StudioPreviewEdits,
  signal?: AbortSignal,
): Promise<{ airings: StudioAiring[]; hours: number }> {
  return api(`${ch(id)}/preview`, { method: "POST", body: JSON.stringify(edits), signal });
}

export function addStudioBlock(
  id: string,
  block: StudioBlockInput,
): Promise<{ id: string; job: StudioJob }> {
  return api(`${ch(id)}/blocks`, { method: "POST", body: JSON.stringify(block) });
}

export function patchStudioBlock(
  id: string,
  blockId: string,
  patch: Partial<StudioBlockInput>,
): Promise<{ ok: boolean }> {
  return api(`${ch(id)}/blocks/${encodeURIComponent(blockId)}`, {
    method: "PATCH",
    body: JSON.stringify(patch),
  });
}

export function deleteStudioBlock(id: string, blockId: string): Promise<{ ok: boolean }> {
  return api(`${ch(id)}/blocks/${encodeURIComponent(blockId)}`, { method: "DELETE" });
}

export type StudioProgramme = {
  from: number;
  to: number;
  airings: StudioAiring[];
  /** Airings starting before this are locked (the guide people already saw). */
  locked_until_ms: number;
};

export function getStudioProgramme(
  id: string,
  from: number,
  to: number,
  signal?: AbortSignal,
): Promise<StudioProgramme> {
  return api<StudioProgramme>(`${ch(id)}/programme?from=${Math.floor(from)}&to=${Math.floor(to)}`, {
    signal,
  });
}

export function studioAiringAction(
  id: string,
  airingId: string,
  action: StudioAiringAction,
  ratingKey = "",
): Promise<{ ok: boolean }> {
  return api(`${ch(id)}/airings/${encodeURIComponent(airingId)}/${action}`, {
    method: "POST",
    body: JSON.stringify(ratingKey ? { rating_key: ratingKey } : {}),
  });
}

export type StudioSwapOption = {
  rating_key: string;
  title: string;
  show_title: string;
  season: number | null;
  episode: number | null;
  year: number | null;
  media_type: string;
  duration_ms: number;
  ends_at_ms: number;
  delta_ms: number;
  source_id: string | null;
  original: boolean;
  /** Why a repeat rule greys it out ("aired 6 h earlier"), or "". */
  blocked: string;
};

export function studioSwapOptions(
  id: string,
  airingId: string,
  q = "",
  signal?: AbortSignal,
): Promise<{ airing_id: string; locked: boolean; options: StudioSwapOption[] }> {
  const qs = q ? `?q=${encodeURIComponent(q)}` : "";
  return api(`${ch(id)}/airings/${encodeURIComponent(airingId)}/swap-options${qs}`, { signal });
}

export type StudioPickerTitle = {
  rating_key: string;
  title: string;
  year: number | null;
  duration_ms: number;
  content_rating: string;
};

export function studioPickerTitles(
  q: string,
  signal?: AbortSignal,
): Promise<{ titles: StudioPickerTitle[] }> {
  return api(`${BASE}/picker/titles?q=${encodeURIComponent(q)}`, { signal });
}

export function addStudioSpecial(
  id: string,
  special: StudioSpecialInput,
): Promise<{ ok?: boolean; id?: string }> {
  return api(`${ch(id)}/specials`, { method: "POST", body: JSON.stringify(special) });
}

export function deleteStudioSpecial(id: string, specialId: string): Promise<{ ok: boolean }> {
  return api(`${ch(id)}/specials/${encodeURIComponent(specialId)}`, { method: "DELETE" });
}

// ── Look & health ─────────────────────────────────────────────────────────

export type StudioMissingTitle = {
  item_id: string;
  list_id: string;
  source_id: string;
  source_label: string;
  title: string;
  media_type: string;
  tmdb_id: number | null;
  /** True when the list is the owner's own (or the household's), so the title can come off it. */
  can_remove: boolean;
};

export type StudioFillerFolder = { name: string; mounted: boolean; clips: number; minutes: number };

export type StudioLookHealth = {
  missing: StudioMissingTitle[];
  seerr: boolean;
  filler: {
    configured: boolean;
    folders: StudioFillerFolder[];
    trailers?: { available: boolean; clips: number };
  };
};

export function getStudioLookHealth(id: string): Promise<StudioLookHealth> {
  return api<StudioLookHealth>(`${ch(id)}/look-health`);
}

export type StudioInsights = {
  days: number;
  tunes: number;
  members: { user_id: string; name: string; programmes: number; last_at_ms: number }[];
  by_hour: number[];
  by_day: number[];
  stayed: { rate: number | null; counted: number };
  dayparts: { key: string; label: string; tunes: number; stayed_rate: number | null }[];
  leave_line: string | null;
  top: { title: string; viewers: number }[];
};

/** Viewing insights for Look & health: who, when, and where they leave (owner only). */
export function getStudioInsights(id: string, days = 30): Promise<StudioInsights> {
  return api<StudioInsights>(`${ch(id)}/insights?days=${days}`);
}

export function requestStudioMissing(
  id: string,
  itemIds: string[],
): Promise<{ requested: string[]; failed: string[] }> {
  return api(`${ch(id)}/missing/request`, {
    method: "POST",
    body: JSON.stringify({ item_ids: itemIds }),
  });
}

export function removeStudioMissing(id: string, itemIds: string[]): Promise<{ removed: string[] }> {
  return api(`${ch(id)}/missing/remove`, {
    method: "POST",
    body: JSON.stringify({ item_ids: itemIds }),
  });
}

/** Upload a square logo (PNG, JPEG, GIF or WebP, up to 512 KB). */
export async function uploadStudioLogo(id: string, file: File): Promise<{ icon_url: string }> {
  const body = new FormData();
  body.append("file", file);
  const response = await fetch(`/api${ch(id)}/logo`, {
    method: "POST",
    credentials: "include",
    body,
  });
  if (!response.ok) {
    let detail = response.statusText || "Upload failed.";
    try {
      const parsed = (await response.json()) as { detail?: unknown };
      if (typeof parsed.detail === "string") detail = parsed.detail;
    } catch {
      /* keep the status text */
    }
    throw new Error(detail);
  }
  return (await response.json()) as { icon_url: string };
}

export function deleteStudioLogo(id: string): Promise<{ ok: boolean }> {
  return api(`${ch(id)}/logo`, { method: "DELETE" });
}

// ── Curator draft (phase 3) ─────────────────────────────────────────────────

export type StudioDraft = {
  id: string;
  sentence: string;
  channel: StudioChannelCreate & { blocks: StudioBlockInput[]; sources: StudioSourceInput[] };
  summary: string;
  warnings: string[];
  /** "curator" = the household LLM drafted it; "keywords" = no LLM, a keyword match. */
  source: "curator" | "keywords";
  airings: StudioAiring[];
};

export function draftStudioChannel(sentence: string): Promise<StudioDraft> {
  return api<StudioDraft>(`${BASE}/draft`, { method: "POST", body: JSON.stringify({ sentence }) });
}

export function getStudioDraft(id: string): Promise<StudioDraft> {
  return api<StudioDraft>(`${BASE}/draft/${encodeURIComponent(id)}`);
}

// ── Curator: restock (phase 3) ────────────────────────────────────────────

export type StudioRestockPick = {
  rating_key: string;
  title: string;
  media_type: string;
  year?: number | null;
  why: string;
};

export type StudioSuggestion = {
  id: string;
  kind: "restock" | "tuneup";
  status: "pending" | "applied" | "dismissed";
  created_at: number;
  picks?: StudioRestockPick[];
  reason?: string;
  picked_by?: "curator" | "genres";
  /** Tune-ups: the weight changes the week's watching argues for. */
  changes?: { source_id: string; label: string; from: string; to: string; why: string }[];
  lines?: string[];
  aired?: number;
  watched?: number;
  [key: string]: unknown;
};

export type StudioCuratorState = {
  restock_mode: StudioRestockMode;
  runs_thin: string | null;
  restock: StudioSuggestion | null;
  tuneup?: StudioSuggestion | null;
  /** The last 7 days: content airings, and how many someone tuned in to. */
  week?: { aired: number; watched: number };
};

export function getStudioCurator(id: string): Promise<StudioCuratorState> {
  return api(`${ch(id)}/curator`);
}

export function askStudioRestock(
  id: string,
): Promise<{ restock: StudioSuggestion | null; message?: string }> {
  return api(`${ch(id)}/restock`, { method: "POST" });
}

export function applyStudioSuggestion(
  suggestionId: string,
  ratingKeys?: string[],
): Promise<{ ok: boolean; added: number; changed?: number }> {
  return api(`${BASE}/suggestions/${encodeURIComponent(suggestionId)}/apply`, {
    method: "POST",
    body: JSON.stringify(ratingKeys ? { rating_keys: ratingKeys } : {}),
  });
}

export function dismissStudioSuggestion(suggestionId: string): Promise<{ ok: boolean }> {
  return api(`${BASE}/suggestions/${encodeURIComponent(suggestionId)}/dismiss`, { method: "POST" });
}

// ── Guide: why it's on (phase 3; anyone who can see the channel) ─────────

export type StudioAiringWhy = {
  airing_id: string;
  why: string;
  because: string;
  by: "curator" | "schedule";
};

export function getAiringWhy(channelId: string, airingId: string): Promise<StudioAiringWhy> {
  return api(
    `/live-studio/channels/${encodeURIComponent(channelId)}/airings/${encodeURIComponent(airingId)}/why`,
  );
}
