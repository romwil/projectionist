/** Path helpers for person and tag browse pages. */

import { ROUTES, withReturnTo } from "./backNav.js";
import { libraryHubPath } from "./libraryTabs.js";
import type {JsonObject, JsParam} from "../api/types";

export { ROUTES, withReturnTo };

type PersonNumbers = { person_id?: unknown; tmdb_person_id?: unknown };

/** How a page names a person: `p12` is our own number, a bare one is an older TMDB id. */
export function personRef(person?: PersonNumbers | null): string | null {
  if (person?.person_id != null) return `p${String(person.person_id)}`;
  return person?.tmdb_person_id != null ? String(person.tmdb_person_id) : null;
}

export function personPath(ref?: string | number | null) {
  const id = String(ref ?? "").trim();
  return /^p?\d+$/.test(id) ? `/person/${id}` : null;
}

export function tagPath(tagName: JsParam) {
  const name = String(tagName || "").trim();
  if (!name) return null;
  return `/tag/${encodeURIComponent(name)}`;
}

export function exploreTagsPath() {
  return ROUTES.tags;
}

export function slugifyTag(value: JsParam): string {
  const raw = String(value || "").trim();
  if (!raw) return "";
  return raw
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/&/g, " and ")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
}

export function exploreTagPath(
  kind: "mood" | "genre" | "decade" | "studio" | "person",
  value: JsParam,
): string | null {
  const slug = slugifyTag(value);
  if (!slug) return null;
  return `/explore/tag/${encodeURIComponent(kind)}/${encodeURIComponent(slug)}`;
}

export function explorePlotLabPath() {
  return ROUTES.plotLab;
}

export function exploreGenrePath(genreName: JsParam) {
  const name = String(genreName || "").trim();
  if (!name) return null;
  return `/explore?genre=${encodeURIComponent(name)}`;
}

export function exploreCastPath(name: string) {
  const cleaned = String(name || "").trim();
  if (!cleaned) return null;
  return `/explore?cast=${encodeURIComponent(cleaned)}`;
}

export function exploreDirectorsPath(name: string) {
  const cleaned = String(name || "").trim();
  if (!cleaned) return null;
  return `/explore?directors=${encodeURIComponent(cleaned)}`;
}

export function exploreDecadePath(decadeLabel: JsParam) {
  const label = String(decadeLabel || "").trim();
  if (!/^\d{4}s$/.test(label)) return null;
  return `/explore?decade=${encodeURIComponent(label)}`;
}

export function exploreLanguagePath(languageCode: JsParam) {
  const code = String(languageCode || "").trim().toLowerCase().split("-")[0];
  if (!code) return null;
  return `/explore?language=${encodeURIComponent(code)}`;
}

export function exploreCountryPath(countryName: JsParam) {
  const name = String(countryName || "").trim();
  if (!name) return null;
  return `/explore?country=${encodeURIComponent(name)}`;
}

/** year_from / year_to for library query from a decade label like "2020s". */
export function decadeYearRange(decadeLabel: JsParam) {
  const label = String(decadeLabel || "").trim();
  const match = /^(\d{4})s$/.exec(label);
  if (!match) return null;
  const start = Number(match[1]);
  if (!Number.isFinite(start)) return null;
  return { year_from: start, year_to: start + 9 };
}

/**
 * Deep-link to top-level Search (library + beyond). Pass `mediaType` (movie/show)
 * and/or a free-text `q` search; omit both for the full library.
 * TV defaults to recently-added-episodes sort (fresh episode browsing).
 */
export function libraryBrowsePath({ mediaType, q, sort, sortDir }: JsParam = {}) {
  const params = new URLSearchParams();
  if (mediaType === "movie" || mediaType === "show") {
    params.set("media_type", mediaType);
  }
  if (mediaType === "show") {
    // Explicit so shared links and hub cards land on episode-fresh order.
    params.set("sort", sort || "episode_added_at");
    params.set("sort_dir", sortDir || "desc");
  } else if (sort) {
    params.set("sort", sort);
    if (sortDir) params.set("sort_dir", sortDir);
  }
  const query = String(q || "").trim();
  if (query) params.set("q", query);
  const search = params.toString();
  const base = ROUTES.search || libraryHubPath("browse");
  return search ? `${base}?${search}` : base;
}

/** Drill-down path for an Explore hub section (e.g. recently-added). */
export function exploreSectionPath(sectionId: JsParam, { mediaType, limit, offset }: JsParam = {}) {
  const id = String(sectionId || "").trim();
  if (!id) return null;
  const params = new URLSearchParams();
  if (mediaType === "movie" || mediaType === "show") {
    params.set("media_type", mediaType);
  }
  if (limit != null && limit !== "") params.set("limit", String(limit));
  if (offset != null && Number(offset) > 0) params.set("offset", String(offset));
  const query = params.toString();
  const base = `/explore/section/${encodeURIComponent(id)}`;
  return query ? `${base}?${query}` : base;
}
