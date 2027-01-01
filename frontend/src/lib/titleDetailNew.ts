/** Pure presentation helpers for the redesigned Title detail page (`td-*`). */

import type { LibraryItem } from "../api/types";
import { personRef } from "./browseLinks.js";

export interface CuratorIdentity {
  name: string;
  accent: string;
  initial: string;
}

export interface TitleReason {
  sentence: string;
  seed_title?: string;
  kind?: string;
}

export interface TitleResume {
  plex_rating_key?: string;
  offset_ms?: number;
  total_ms?: number;
  remaining_ms?: number;
  progress_pct?: number;
  season_number?: number | null;
  episode_number?: number | null;
  episode_code?: string;
  episode_title?: string;
}

export interface TitlePlayability {
  is_4k?: boolean;
  is_hdr?: boolean;
  resolution?: string;
  hdr?: string;
}

export interface CastMemberView {
  name: string;
  character: string;
  personRef: string | number | null;
  initials: string;
  profileUrl: string;
}

export interface ReasonSegment {
  text: string;
  isSeed: boolean;
}

const HEX_COLOR_RE = /^#[0-9a-fA-F]{6}$/;

export function normalizeCurator(raw: unknown): CuratorIdentity {
  const obj = raw && typeof raw === "object" ? (raw as Record<string, unknown>) : {};
  const name = String(obj.name || "").trim() || "Projectionist";
  const rawAccent = String(obj.accent || "").trim();
  // A curator's own colour, or the theme accent token (colour comes from tokens only).
  const accent = HEX_COLOR_RE.test(rawAccent) ? rawAccent : CURATOR_ACCENT_FALLBACK;
  const rawInitial = String(obj.initial || "").trim();
  const initial = rawInitial
    ? rawInitial.slice(0, 1).toUpperCase()
    : (name.replace(/[^a-zA-Z0-9]/g, "").slice(0, 1) || "P").toUpperCase();
  return { name, accent, initial };
}

/** Monogram fill when the curator has no colour of its own. */
export const CURATOR_ACCENT_FALLBACK = "var(--accent)";

/**
 * Ink with >= 4.5:1 contrast on a curator's monogram fill, as a token: the
 * accent's own ink on the theme accent or a light fill, the on-media ink on a dark one.
 */
export function contrastInkForHex(hex: string): string {
  if (!HEX_COLOR_RE.test(hex)) return "var(--accent-text)";
  const clean = hex.slice(1);
  const r = parseInt(clean.slice(0, 2), 16) / 255;
  const g = parseInt(clean.slice(2, 4), 16) / 255;
  const b = parseInt(clean.slice(4, 6), 16) / 255;
  const lin = (c: number) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
  const lum = 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
  return lum > 0.34 ? "var(--accent-text)" : "var(--ink-on-media)";
}

/** Format remaining milliseconds as "1:02:14 left" (>= 1h) or "18 min left" (< 1h). */
export function formatRemainingDuration(remainingMs: unknown): string {
  const ms = Number(remainingMs);
  if (!Number.isFinite(ms) || ms <= 0) return "";
  const totalSec = Math.max(1, Math.round(ms / 1000));
  if (totalSec >= 3600) {
    const h = Math.floor(totalSec / 3600);
    const m = Math.floor((totalSec % 3600) / 60);
    const s = totalSec % 60;
    return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")} left`;
  }
  const mins = Math.max(1, Math.round(totalSec / 60));
  return `${mins} min left`;
}

/** Label for the primary Resume button (movie or TV). */
export function formatResumeButtonLabel(
  resume: TitleResume | null | undefined,
  mediaType: string = "movie",
): string {
  if (!resume) return "Play";
  const left = formatRemainingDuration(resume.remaining_ms);
  if (mediaType === "show") {
    const s = resume.season_number;
    const e = resume.episode_number;
    const epTag =
      s != null && e != null
        ? `S${s} E${e}`
        : String(resume.episode_code || "").replace(/(\d)(E)/, "$1 $2");
    if (epTag && Number(resume.offset_ms || 0) > 0) {
      return left ? `Resume ${epTag} · ${left}` : `Resume ${epTag}`;
    }
    if (epTag) {
      return `Play ${epTag}`;
    }
  }
  return left ? `Resume · ${left}` : "Resume";
}

/**
 * Round millisecond duration to the nearest minute (single rounding rule across
 * episode rows, title detail, and the player). Falls back to `fallbackMinutes`.
 */
export function runtimeMinutesFromMs(
  durationMs: unknown,
  fallbackMinutes?: unknown,
): number | null {
  const ms = Number(durationMs);
  if (Number.isFinite(ms) && ms > 0) {
    return Math.max(1, Math.round(ms / 60_000));
  }
  const mins = Number(fallbackMinutes);
  if (Number.isFinite(mins) && mins > 0) {
    return Math.max(1, Math.round(mins));
  }
  return null;
}

export function formatRuntimeMinutes(minutes: unknown, durationMs?: unknown): string {
  const rounded = runtimeMinutesFromMs(durationMs, minutes);
  if (rounded == null) return "";
  if (rounded < 60) return `${rounded} min`;
  const h = Math.floor(rounded / 60);
  const m = rounded % 60;
  return m > 0 ? `${h}h ${m}m` : `${h}h`;
}

export interface ShowSeasonEpisodeRef {
  rating_key?: string | null;
  season_number?: number | null;
  episode_number?: number | null;
  title?: string;
  unwatched?: boolean;
  view_count?: number;
  duration_ms?: number | null;
  runtime_minutes?: number | null;
  offset_ms?: number;
  progress_pct?: number;
  remaining_ms?: number;
}

export interface ShowSeasonRef {
  season_number?: number | null;
  episodes?: ShowSeasonEpisodeRef[];
}

function isEpisodeWatched(ep: ShowSeasonEpisodeRef): boolean {
  if (ep.unwatched === false) return true;
  if (ep.unwatched === true) return false;
  return Number(ep.view_count || 0) > 0;
}

function regularFirstOrder(a: ShowSeasonEpisodeRef, b: ShowSeasonEpisodeRef): number {
  const aS = a.season_number != null ? Number(a.season_number) : 0;
  const bS = b.season_number != null ? Number(b.season_number) : 0;
  const aSpecial = aS <= 0 ? 1 : 0;
  const bSpecial = bS <= 0 ? 1 : 0;
  if (aSpecial !== bSpecial) return aSpecial - bSpecial;
  if (aS !== bS) return aS - bS;
  const aE = a.episode_number != null ? Number(a.episode_number) : 0;
  const bE = b.episode_number != null ? Number(b.episode_number) : 0;
  return aE - bE;
}

/**
 * Pick the primary CTA target for a TV show:
 * 1. An active in-progress resume (`offset_ms > 0`) always wins ("Resume S5 E2 · 18 min left").
 * 2. When seasons show viewing progress (some watched episodes), pick the next
 *    unwatched episode after the highest watched episode (else first unwatched)
 *    instead of falling back to "Play S1 E1".
 * 3. With no progress anywhere, return `resume` as-is (`null` -> "Play").
 */
export function resolveShowPrimaryResume(
  resume: TitleResume | null | undefined,
  seasons: ShowSeasonRef[] | null | undefined,
): TitleResume | null {
  if (resume && Number(resume.offset_ms || 0) > 0) {
    return resume;
  }
  const allEpisodes: ShowSeasonEpisodeRef[] = [];
  if (Array.isArray(seasons)) {
    for (const season of seasons) {
      if (Array.isArray(season?.episodes)) {
        for (const ep of season.episodes) allEpisodes.push(ep);
      }
    }
  }
  if (!allEpisodes.length) {
    return resume || null;
  }

  const ordered = [...allEpisodes].sort(regularFirstOrder);

  // An episode with an active mid-episode offset in seasons beats an idle/missing resume.
  const inProgressEp = ordered.find((ep) => !isEpisodeWatched(ep) && Number(ep.offset_ms || 0) > 0);
  if (inProgressEp) {
    const s = inProgressEp.season_number != null ? Number(inProgressEp.season_number) : null;
    const e = inProgressEp.episode_number != null ? Number(inProgressEp.episode_number) : null;
    const offsetMs = Number(inProgressEp.offset_ms || 0);
    const totalMs =
      Number(inProgressEp.duration_ms || 0) ||
      (Number(inProgressEp.runtime_minutes || 0) > 0
        ? Number(inProgressEp.runtime_minutes) * 60_000
        : 0);
    const remainingMs = Number(inProgressEp.remaining_ms || 0) || Math.max(0, totalMs - offsetMs);
    const progressPct =
      Number(inProgressEp.progress_pct || 0) ||
      (totalMs > 0 ? Math.min(99, Math.max(1, Math.round((offsetMs / totalMs) * 100))) : 0);
    return {
      plex_rating_key: String(inProgressEp.rating_key || "").trim() || undefined,
      offset_ms: offsetMs,
      total_ms: totalMs,
      remaining_ms: remainingMs,
      progress_pct: progressPct,
      season_number: s,
      episode_number: e,
      episode_code: s != null && e != null ? `S${s}E${e}` : "",
      episode_title: String(inProgressEp.title || "").trim(),
    };
  }

  const watchedIndices: number[] = [];
  ordered.forEach((ep, idx) => {
    if (isEpisodeWatched(ep)) watchedIndices.push(idx);
  });

  // If the server already gave a resume pointing to an unwatched episode, honor it.
  if (resume && resume.season_number != null && resume.episode_number != null) {
    const match = ordered.find(
      (ep) =>
        (resume.plex_rating_key && ep.rating_key === resume.plex_rating_key) ||
        (Number(ep.season_number) === Number(resume.season_number) &&
          Number(ep.episode_number) === Number(resume.episode_number)),
    );
    if (!match || !isEpisodeWatched(match)) {
      return resume;
    }
  }

  if (watchedIndices.length === 0) {
    return resume || null;
  }

  const lastWatchedIdx = watchedIndices[watchedIndices.length - 1];
  const nextAfterWatched = ordered.slice(lastWatchedIdx + 1).find((ep) => !isEpisodeWatched(ep));
  const nextUnwatched = nextAfterWatched || ordered.find((ep) => !isEpisodeWatched(ep));
  if (!nextUnwatched) {
    return null;
  }

  const s = nextUnwatched.season_number != null ? Number(nextUnwatched.season_number) : null;
  const e = nextUnwatched.episode_number != null ? Number(nextUnwatched.episode_number) : null;
  const totalMs =
    Number(nextUnwatched.duration_ms || 0) ||
    (Number(nextUnwatched.runtime_minutes || 0) > 0
      ? Number(nextUnwatched.runtime_minutes) * 60_000
      : 0);
  return {
    plex_rating_key: String(nextUnwatched.rating_key || "").trim() || undefined,
    offset_ms: 0,
    total_ms: totalMs,
    remaining_ms: totalMs,
    progress_pct: 0,
    season_number: s,
    episode_number: e,
    episode_code: s != null && e != null ? `S${s}E${e}` : "",
    episode_title: String(nextUnwatched.title || "").trim(),
  };
}

export function formatFileSize(bytes: unknown): string {
  const b = Number(bytes);
  if (!Number.isFinite(b) || b <= 0) return "";
  const gb = b / 1e9;
  if (gb >= 1) return `${gb >= 10 ? gb.toFixed(1) : gb.toFixed(2)} GB`;
  const mb = b / 1e6;
  return `${Math.round(mb)} MB`;
}

export function formatTmdbScore(rating: unknown): string {
  const n = Number(rating);
  if (!Number.isFinite(n) || n <= 0) return "";
  return `TMDB ${n.toFixed(1)}`;
}

/** Split a curator reason sentence so the seed title renders in `--accent-ink`. */
export function splitReasonHighlight(sentence: string, seedTitle?: string | null): ReasonSegment[] {
  const text = String(sentence || "").trim();
  if (!text) return [];
  const seed = String(seedTitle || "").trim();
  if (!seed) return [{ text, isSeed: false }];
  const idx = text.toLowerCase().indexOf(seed.toLowerCase());
  if (idx < 0) return [{ text, isSeed: false }];
  const out: ReasonSegment[] = [];
  if (idx > 0) out.push({ text: text.slice(0, idx), isSeed: false });
  out.push({ text: text.slice(idx, idx + seed.length), isSeed: true });
  if (idx + seed.length < text.length) {
    out.push({ text: text.slice(idx + seed.length), isSeed: false });
  }
  return out;
}

export function personInitials(name: string): string {
  const parts = String(name || "")
    .trim()
    .split(/\s+/)
    .filter(Boolean);
  if (parts.length === 0) return "?";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return `${parts[0][0]}${parts[parts.length - 1][0]}`.toUpperCase();
}

export function extractCastMembers(
  detail: LibraryItem | Record<string, any> | null | undefined,
  limit: number = 7,
): CastMemberView[] {
  if (!detail) return [];
  const out: CastMemberView[] = [];
  const seen = new Set<string>();
  const credits = Array.isArray(detail.credits) ? detail.credits : [];

  for (const credit of credits) {
    if (!credit || typeof credit !== "object") continue;
    const dept = String(credit.department || "").toLowerCase();
    const job = String(credit.job || "").toLowerCase();
    const isActor =
      dept === "acting" ||
      job === "actor" ||
      job === "actress" ||
      (!dept && !job && Boolean(credit.character));
    if (!isActor) continue;
    const name = String(credit.name || "").trim();
    if (!name) continue;
    const key = name.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    out.push({
      name,
      character: String(credit.character || "").trim(),
      personRef: personRef(credit),
      initials: personInitials(name),
      profileUrl: String(credit.profile_url || "").trim(),
    });
    if (out.length >= limit) return out;
  }

  const fallbackCast = Array.isArray(detail.cast) ? detail.cast : [];
  for (const raw of fallbackCast) {
    const name = String(raw || "").trim();
    if (!name) continue;
    const key = name.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    out.push({
      name,
      character: "",
      personRef: null,
      initials: personInitials(name),
      profileUrl: "",
    });
    if (out.length >= limit) break;
  }
  return out;
}

export function extractDirectors(
  detail: LibraryItem | Record<string, any> | null | undefined,
): Array<{ name: string; personRef: string | number | null }> {
  if (!detail) return [];
  const isShow = detail.media_type === "show";
  const out: Array<{ name: string; personRef: string | number | null }> = [];
  const seen = new Set<string>();
  const credits = Array.isArray(detail.credits) ? detail.credits : [];

  for (const credit of credits) {
    if (!credit || typeof credit !== "object") continue;
    const job = String(credit.job || "").toLowerCase();
    const dept = String(credit.department || "").toLowerCase();
    const matches = isShow
      ? job === "creator" || job === "executive producer" || job === "director"
      : job === "director" || dept === "directing";
    if (!matches) continue;
    const name = String(credit.name || "").trim();
    if (!name || seen.has(name.toLowerCase())) continue;
    seen.add(name.toLowerCase());
    out.push({ name, personRef: personRef(credit) });
  }

  if (out.length === 0 && Array.isArray(detail.directors)) {
    for (const raw of detail.directors) {
      const name = String(raw || "").trim();
      if (!name || seen.has(name.toLowerCase())) continue;
      seen.add(name.toLowerCase());
      out.push({ name, personRef: null });
    }
  }
  return out;
}

export function extractAboutChips(detail: LibraryItem | Record<string, any> | null | undefined): {
  concepts: string[];
  keywords: string[];
} {
  if (!detail) return { concepts: [], keywords: [] };
  const pk =
    detail.plot_knowledge && typeof detail.plot_knowledge === "object"
      ? (detail.plot_knowledge as Record<string, unknown>)
      : {};
  const concepts: string[] = [];
  const seen = new Set<string>();
  const rawConcepts = [
    ...(Array.isArray(pk.motifs) ? pk.motifs : []),
    ...(Array.isArray(pk.themes) ? pk.themes : []),
  ];
  for (const item of rawConcepts) {
    const label = String(item || "").trim();
    if (!label) continue;
    const key = label.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    concepts.push(label);
    if (concepts.length >= 8) break;
  }

  const keywords: string[] = [];
  for (const item of Array.isArray(detail.keywords) ? detail.keywords : []) {
    const label = String(item || "").trim();
    if (!label) continue;
    const key = label.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    keywords.push(label);
    if (keywords.length >= 10) break;
  }
  return { concepts, keywords };
}

export function normalizeTvStatus(status: unknown): string {
  const s = String(status || "")
    .trim()
    .toLowerCase();
  if (!s) return "";
  if (s === "ended" || s === "canceled" || s === "cancelled") return "Ended";
  if (s.includes("returning")) return "Returning";
  return "";
}

export function selectInitialSeasonNumber(
  seasons: Array<{ season_number?: number | null }>,
  resume?: TitleResume | null,
): number | null {
  if (!Array.isArray(seasons) || seasons.length === 0) return null;
  if (resume && resume.season_number != null) {
    const target = Number(resume.season_number);
    if (seasons.some((s) => Number(s.season_number) === target)) {
      return target;
    }
  }
  const firstRegular = seasons.find((s) => Number(s.season_number) >= 1);
  if (firstRegular && firstRegular.season_number != null) {
    return Number(firstRegular.season_number);
  }
  return seasons[0].season_number != null ? Number(seasons[0].season_number) : null;
}

export function formatLibraryLine(
  playability: TitlePlayability | null | undefined,
  fileSizeBytes: unknown,
): string {
  const parts: string[] = [];
  if (playability) {
    if (playability.is_4k) {
      parts.push("4K");
    } else if (playability.resolution) {
      parts.push(playability.resolution);
    }
    if (playability.is_hdr) {
      parts.push(playability.hdr || "HDR");
    }
  }
  const extra = playability as TitlePlayability & {
    audio?: string;
    subtitles?: string;
    how?: string;
  };
  if (extra?.audio) parts.push(extra.audio);
  if (extra?.subtitles) parts.push(extra.subtitles);
  if (extra?.how) parts.push(extra.how);
  const size = formatFileSize(fileSizeBytes);
  if (size) parts.push(size);
  return parts.join(" · ");
}
