import { api } from "./client";
import type { LibraryItem } from "./types";

export type ExploreTagKind = "mood" | "genre" | "decade" | "studio" | "person";
export type ExploreTagMediaType = "all" | "movie" | "show";
export type ExploreTagSort = "popular" | "rating" | "year" | "runtime" | "added" | "title";

export interface ExploreTagCounts {
  all: number;
  movie: number;
  show: number;
  under_100: number;
  unseen: number;
}

export interface ExploreTagNearby {
  kind: ExploreTagKind;
  slug: string;
  title: string;
  count: number;
}

export interface ExploreTagItem extends LibraryItem {
  kind?: string;
  runtime_min?: number | null;
  watched?: boolean;
}

export interface ExploreTagResponse {
  kind: ExploreTagKind;
  slug: string;
  title: string;
  description: string;
  counts: ExploreTagCounts;
  items: ExploreTagItem[];
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
  nearby: ExploreTagNearby[];
}

export interface ExploreTagParams {
  type?: ExploreTagMediaType;
  max_runtime?: number | null;
  unseen?: boolean;
  sort?: ExploreTagSort;
  limit?: number;
  offset?: number;
}

export const EXPLORE_TAG_SORT_OPTIONS: ReadonlyArray<{
  value: ExploreTagSort;
  label: string;
}> = [
  { value: "popular", label: "Best match" },
  { value: "rating", label: "Highest rated" },
  { value: "year", label: "Newest" },
  { value: "runtime", label: "Shortest" },
  { value: "added", label: "Recently added" },
  { value: "title", label: "Title A–Z" },
];

const VALID_KINDS = new Set<string>(["mood", "genre", "decade", "studio", "person"]);
const VALID_TYPES = new Set<string>(["all", "movie", "show"]);
const VALID_SORTS = new Set<string>(["popular", "rating", "year", "runtime", "added", "title"]);

export function isExploreTagKind(value: unknown): value is ExploreTagKind {
  return typeof value === "string" && VALID_KINDS.has(value.toLowerCase());
}

export function tagKindEyebrow(kind: string): string {
  switch (kind.toLowerCase()) {
    case "mood":
      return "Mood";
    case "genre":
      return "Genre";
    case "decade":
      return "Decade";
    case "studio":
      return "Studio";
    case "person":
      return "Person";
    default:
      return "Tag";
  }
}

export function nearbyHeadingForKind(kind: string): string {
  switch (kind.toLowerCase()) {
    case "mood":
      return "Nearby moods";
    case "genre":
      return "Nearby genres";
    case "decade":
      return "Nearby decades";
    case "studio":
      return "Nearby studios";
    case "person":
      return "Nearby people";
    default:
      return "Nearby tags";
  }
}

export interface ExploreTagFilterState {
  type: ExploreTagMediaType;
  maxRuntime: number | null;
  unseen: boolean;
  sort: ExploreTagSort;
}

export function parseExploreTagSearchParams(
  params: URLSearchParams,
): ExploreTagFilterState {
  const rawType = (params.get("type") || "all").trim().toLowerCase();
  const type: ExploreTagMediaType = VALID_TYPES.has(rawType)
    ? (rawType as ExploreTagMediaType)
    : "all";

  const rawMax = params.get("max_runtime");
  const parsedMax = rawMax ? Number.parseInt(rawMax, 10) : NaN;
  const maxRuntime = Number.isFinite(parsedMax) && parsedMax > 0 ? parsedMax : null;

  const rawUnseen = (params.get("unseen") || "").trim().toLowerCase();
  const unseen = rawUnseen === "1" || rawUnseen === "true";

  const rawSort = (params.get("sort") || "popular").trim().toLowerCase();
  const sort: ExploreTagSort = VALID_SORTS.has(rawSort)
    ? (rawSort as ExploreTagSort)
    : "popular";

  return { type, maxRuntime, unseen, sort };
}

export function serializeExploreTagSearchParams(
  state: ExploreTagFilterState,
): URLSearchParams {
  const next = new URLSearchParams();
  if (state.type !== "all") next.set("type", state.type);
  if (state.maxRuntime != null && state.maxRuntime > 0) {
    next.set("max_runtime", String(state.maxRuntime));
  }
  if (state.unseen) next.set("unseen", "true");
  if (state.sort !== "popular") next.set("sort", state.sort);
  return next;
}

export function buildExploreTagQueryString(params: ExploreTagParams = {}): string {
  const qs = new URLSearchParams();
  if (params.type && params.type !== "all") qs.set("type", params.type);
  if (params.max_runtime != null && params.max_runtime > 0) {
    qs.set("max_runtime", String(params.max_runtime));
  }
  if (params.unseen) qs.set("unseen", "true");
  if (params.sort && params.sort !== "popular") qs.set("sort", params.sort);
  if (params.limit != null && params.limit > 0) qs.set("limit", String(params.limit));
  if (params.offset != null && params.offset > 0) qs.set("offset", String(params.offset));
  const rendered = qs.toString();
  return rendered ? `?${rendered}` : "";
}

export async function getExploreTag(
  kind: string,
  slug: string,
  params: ExploreTagParams = {},
  signal?: AbortSignal,
): Promise<ExploreTagResponse> {
  const qs = buildExploreTagQueryString(params);
  return api<ExploreTagResponse>(
    `/explore/tags/${encodeURIComponent(kind)}/${encodeURIComponent(slug)}${qs}`,
    signal ? { signal } : {},
  );
}
