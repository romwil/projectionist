import type {JsonObject, JsParam} from "../api/types";
/** Pure helpers for Year in Review cinema reel. */

export const YIR_DEFAULT_DURATION_MS = 5500;
export const YIR_POSTER_PREVIEW_DEFAULT = 4;
export const YIR_BINGE_POSTER_PREVIEW_DEFAULT = 6;

/**
 * How many posters to show before expand, matching chapter kind defaults.
 * @param {{ kind?: string, posters_preview?: number }|null|undefined} chapter
 */
export function posterPreviewCount(chapter: JsParam) {
  const raw = Number(chapter?.posters_preview);
  if (Number.isFinite(raw) && raw >= 1) return Math.floor(raw);
  if (String(chapter?.kind || "") === "tv_depth") return YIR_BINGE_POSTER_PREVIEW_DEFAULT;
  return YIR_POSTER_PREVIEW_DEFAULT;
}

/**
 * Slice posters for the collapsed strip; expand reveals the full chapter set.
 * @param {unknown} posters
 * @param {number} preview
 * @param {boolean} expanded
 */
export function visiblePosters(posters: JsParam, preview: number, expanded: boolean) {
  const rows = Array.isArray(posters) ? posters.filter((item) => item && (item.title || item.poster_url)) : [];
  if (expanded || preview >= rows.length) return rows;
  return rows.slice(0, Math.max(0, preview));
}

/**
 * @param {Array<{ duration_ms?: number }>} chapters
 * @param {number} index
 */
export function chapterDurationMs(chapters: JsParam, index: number) {
  const chapter = Array.isArray(chapters) ? chapters[index] : null;
  const raw = Number(chapter?.duration_ms);
  if (Number.isFinite(raw) && raw >= 2000) return raw;
  return YIR_DEFAULT_DURATION_MS;
}

/**
 * @param {number} index
 * @param {number} total
 */
export function nextChapterIndex(index: number, total: number) {
  if (!total || total < 1) return 0;
  return Math.min(Math.max(0, index) + 1, total - 1);
}

/**
 * @param {number} index
 * @param {number} total
 */
export function prevChapterIndex(index: number, total: number) {
  if (!total || total < 1) return 0;
  return Math.max(0, Math.min(total - 1, index) - 1);
}

/**
 * Share-card text for a chapter (clipboard fallback when image copy unsupported).
 * @param {{ title?: string, body?: string }} chapter
 * @param {number} year
 */
export function shareCardText(chapter: JsParam, year: number) {
  const title = String(chapter?.title || "Year in Review").trim();
  const body = String(chapter?.body || "").trim();
  return [`Projectionist · ${year}`, title, body].filter(Boolean).join("\n\n");
}

/**
 * Whether auto-advance should run given pause + reduced-motion prefs.
 */
export function shouldAutoAdvance({ paused, prefersReducedMotion }: JsParam) {
  if (paused) return false;
  if (prefersReducedMotion) return false;
  return true;
}

export function yirPath(year: number) {
  return `/year-in-review/${Number(year) || ""}`;
}

/**
 * Recap share text — the screenshot-in-words beat.
 * @param {object|null|undefined} recap
 * @param {number} year
 */
export function recapShareText(recap: JsParam, year: number) {
  if (!recap || typeof recap !== "object") return `Projectionist · ${year}`;
  const lines = [`Projectionist · ${year}`];
  if (recap.headline) lines.push(String(recap.headline));
  const hero = Array.isArray(recap.hero) ? recap.hero : [];
  for (const item of hero) {
    const value = String(item?.value || "").trim();
    const label = String(item?.label || "").trim();
    if (value && label) lines.push(`${value} ${label}`);
  }
  if (recap.movie_genre?.name) {
    lines.push(`Movies: ${recap.movie_genre.name}`);
  }
  if (recap.tv_genre?.name) {
    lines.push(`TV: ${recap.tv_genre.name}`);
  }
  return lines.filter(Boolean).join("\n");
}

/**
 * Whether the linger recap sheet should render (ready reels only).
 */
export function recapIsReady(reel: JsParam) {
  return Boolean(reel?.recap) && String(reel?.status || "") === "ready";
}

/**
 * Month bars for the recap chart. Values 0–1 relative to the peak month.
 * @param {Record<string, number>|null|undefined} monthlyCounts
 */
export function monthBarPercents(monthlyCounts: JsParam) {
  const counts = monthlyCounts && typeof monthlyCounts === "object" ? monthlyCounts : {};
  const values = Array.from({ length: 12 }, (_, i) => Number(counts[String(i + 1)] || counts[i + 1] || 0));
  const peak = Math.max(0, ...values);
  return values.map((n) => (peak > 0 ? n / peak : 0));
}

/**
 * Durable reel path from an admin generate response — only when the snapshot is viewable.
 * Prefer API `path`; never invent a link for empty / not-ready status.
 * @param {{ path?: string|null, year?: number, status?: string, delivered?: number }|null|undefined} result
 */
export function yirPathFromGenerateResult(result: JsParam) {
  if (!result || typeof result !== "object") return null;
  const status = result.status != null ? String(result.status) : "";
  if (status === "empty") return null;
  const explicit = result.path != null ? String(result.path).trim() : "";
  if (explicit.startsWith("/year-in-review/")) return explicit;
  if (status && status !== "ready" && status !== "tease") return null;
  const year = Number(result.year);
  if (!Number.isFinite(year) || year < 2000) return null;
  // Without a status, only trust a successful inbox delivery.
  if (!status && !(Number(result.delivered) > 0)) return null;
  return yirPath(year);
}

/** Member Settings → Generate Year in Review confirm copy (replaces window.confirm). */
export const YIR_SELF_GENERATE_CONFIRM = {
  title: "Generate Year in Review",
  body: "Generate your Year in Review reel now and send it to your inbox (and email if enabled)?",
  confirmLabel: "Generate & send",
};

/** Same payload NotificationsSettingsPage passed after the native confirm. */
export const YIR_SELF_GENERATE_PAYLOAD = { scope: "self", notify: true };

/**
 * Admin Newsletters generate confirm — notify toggle changes the body, not the API shape.
 * @param {boolean} notify
 */
export function yirAdminGenerateConfirmOptions(notify = true) {
  return {
    title: "Generate Year in Review",
    body: notify
      ? "Generate your Year in Review reel now and notify your inbox (and email if enabled)?"
      : "Generate your Year in Review reel now without sending a notification?",
    confirmLabel: "Generate",
  };
}

/**
 * Fire generateYearInReview only after the in-app modal confirms.
 * Cancel returns null and never calls `generate`.
 *
 * @param {{ confirmed: boolean, generate: Function, payload?: { scope?: string, notify?: boolean } }} args
 */
export async function runConfirmedYirGenerate(
  {
  confirmed,
  generate,
  payload = YIR_SELF_GENERATE_PAYLOAD,
}: JsParam,
) {
  if (!confirmed) return null;
  return generate(payload);
}

/** Canonical 6-card Year in Review showcase order (design/specs/lists-and-more.md). */
export const YIR_CARD_IDS = [
  "overview",
  "top_titles",
  "genre_shift",
  "live_nights",
  "household_together",
  "next_year",
] as const;

export type YearInReviewCardId = (typeof YIR_CARD_IDS)[number];

/**
 * Filter canonical cards down to those backed by real payload data so a missing
 * or empty section is skipped cleanly rather than rendering blank cards.
 */
export function getAvailableYirCardIds(cards: JsParam): YearInReviewCardId[] {
  if (!cards || typeof cards !== "object") return [];
  const available: YearInReviewCardId[] = [];
  if (cards.overview && typeof cards.overview === "object") {
    available.push("overview");
  }
  const tt = cards.top_titles;
  if (
    tt &&
    typeof tt === "object" &&
    ((Array.isArray(tt.items) && tt.items.length > 0) ||
      Number(tt.total_movies) > 0 ||
      Number(tt.total_episodes) > 0)
  ) {
    available.push("top_titles");
  }
  const gs = cards.genre_shift;
  if (
    gs &&
    typeof gs === "object" &&
    ((Array.isArray(gs.genres) && gs.genres.length > 0) || Boolean(gs.top_genre))
  ) {
    available.push("genre_shift");
  }
  const ln = cards.live_nights;
  if (
    ln &&
    typeof ln === "object" &&
    (Number(ln.live_nights) > 0 || Number(ln.live_hours) > 0 || Boolean(ln.top_channel))
  ) {
    available.push("live_nights");
  }
  const hh = cards.household_together;
  if (
    hh &&
    typeof hh === "object" &&
    (Number(hh.household_hours) > 0 ||
      Number(hh.together_nights) > 0 ||
      Number(hh.household_titles_count) > 0)
  ) {
    available.push("household_together");
  }
  const ny = cards.next_year;
  if (
    ny &&
    typeof ny === "object" &&
    Array.isArray(ny.recommendations) &&
    ny.recommendations.length > 0
  ) {
    available.push("next_year");
  }
  return available;
}

export const YIR_CARD_TITLES: Record<YearInReviewCardId, string> = {
  overview: "Your year at the pictures",
  top_titles: "Top titles",
  genre_shift: "Genre shift",
  live_nights: "Live nights",
  household_together: "The household together",
  next_year: "Next year, try…",
};

/**
 * Resolve the calendar year for `/year-in-review` or `/year-in-review/:year`.
 * Without an explicit `:year`, opens the current year from December 1 onward,
 * or the previous completed calendar year before December 1.
 */
export function resolveYearInReviewYear(
  yearParam?: string | number | null,
  now: Date = new Date(),
): number | null {
  if (yearParam !== undefined && yearParam !== null && String(yearParam).trim() !== "") {
    const parsed = Number(yearParam);
    if (!Number.isInteger(parsed) || parsed < 2000 || parsed > 2100) return null;
    return parsed;
  }
  const currentYear = now.getUTCFullYear();
  const currentMonth = now.getUTCMonth() + 1;
  return currentMonth >= 12 ? currentYear : currentYear - 1;
}

export function clampCardIndex(index: number, total: number = YIR_CARD_IDS.length): number {
  const safeTotal = Math.max(1, Math.floor(total));
  if (!Number.isFinite(index)) return 0;
  return Math.max(0, Math.min(safeTotal - 1, Math.floor(index)));
}

/** Detect horizontal swipe gesture (left swipe -> next card, right swipe -> prev card). */
export function detectSwipeDirection(
  dx: number,
  dy: number,
  thresholdPx: number = 48,
): "next" | "prev" | null {
  if (!Number.isFinite(dx) || !Number.isFinite(dy)) return null;
  if (Math.abs(dx) < thresholdPx) return null;
  if (Math.abs(dx) <= Math.abs(dy) * 1.2) return null;
  return dx < 0 ? "next" : "prev";
}

export type YearInReviewShareCardData = {
  cardId: YearInReviewCardId;
  cardIndex: number;
  totalCards: number;
  year: number;
  memberName: string;
  eyebrow: string;
  headline: string;
  headlineAccent: string;
  stats: Array<{ value: string; label: string }>;
  quote: string;
  attribution: string;
  footer: string;
};

/**
 * Build a strictly privacy-safe share card payload for the active card.
 * Never includes other household members' titles or names.
 */
export function buildCardShareData(
  cardId: YearInReviewCardId,
  cards: JsParam,
  year: number,
  memberName: string,
): YearInReviewShareCardData {
  const cardIndex = Math.max(0, YIR_CARD_IDS.indexOf(cardId));
  const totalCards = YIR_CARD_IDS.length;
  const who = String(memberName || "Member").trim();
  const base = {
    cardId,
    cardIndex,
    totalCards,
    year,
    memberName: who,
    footer: `Projectionist · ${year} · ${who}`,
  };

  if (cardId === "overview") {
    const ov = cards?.overview || {};
    return {
      ...base,
      eyebrow: "Your year at the pictures",
      headline: `${ov.hours_label || "0"} hours,`,
      headlineAccent: String(ov.headline_accent || "mostly after dark."),
      stats: [
        { value: String(ov.hours_label || "0"), label: "Hours" },
        { value: String(ov.titles_finished ?? 0), label: "Titles finished" },
        { value: String(ov.favorite_year_label || "—"), label: "Favourite year" },
        ...(Number(ov.live_nights) > 0 ? [{ value: String(ov.live_nights), label: "Live nights" }] : []),
      ],
      quote: String(ov.curator_quote || ""),
      attribution: ov.curator_name ? `— ${ov.curator_name}` : "",
    };
  }

  if (cardId === "top_titles") {
    const tt = cards?.top_titles || {};
    const items = Array.isArray(tt.items) ? tt.items.slice(0, 4) : [];
    const names = items.map((item: JsParam) => String(item?.title || "").trim()).filter(Boolean);
    return {
      ...base,
      eyebrow: "Top titles",
      headline: String(tt.headline || "Top titles"),
      headlineAccent: String(tt.headline_accent || "the standouts on your screen."),
      stats: [
        { value: String(tt.total_movies ?? 0), label: "Movies finished" },
        { value: String(tt.total_episodes ?? 0), label: "Episodes watched" },
        { value: String(tt.total_shows ?? 0), label: "Shows followed" },
        { value: String(tt.rewatch_count ?? 0), label: "Revisits" },
      ],
      quote: names.length ? `Standouts: ${names.join(" · ")}` : String(tt.subtitle || ""),
      attribution: "",
    };
  }

  if (cardId === "genre_shift") {
    const gs = cards?.genre_shift || {};
    const genres = Array.isArray(gs.genres) ? gs.genres.slice(0, 4) : [];
    return {
      ...base,
      eyebrow: "Genre shift",
      headline: gs.top_genre ? `${gs.top_genre},` : "Genre shift,",
      headlineAccent: String(gs.genre_change || "your year in genres."),
      stats: genres.length
        ? genres.map((g: JsParam) => ({
            value: `${g.share_pct ?? 0}%`,
            label: String(g.name || ""),
          }))
        : [{ value: String(gs.top_genre_count ?? 0), label: "Top genre finishes" }],
      quote: gs.previous_top_genre
        ? `Last year's leader was ${gs.previous_top_genre}.`
        : "Your top genres across the year.",
      attribution: "",
    };
  }

  if (cardId === "live_nights") {
    const ln = cards?.live_nights || {};
    return {
      ...base,
      eyebrow: "Live nights",
      headline: `${ln.live_nights ?? 0} ${Number(ln.live_nights) === 1 ? "night" : "nights"},`,
      headlineAccent: String(ln.headline_accent || "on Live channels."),
      stats: [
        { value: String(ln.live_nights ?? 0), label: "Live nights" },
        ...(Number(ln.live_hours) > 0 ? [{ value: String(ln.live_hours), label: "Hours on Live" }] : []),
        { value: String(ln.top_channel || "—"), label: "Top channel" },
      ],
      quote: String(ln.note || ""),
      attribution: "",
    };
  }

  if (cardId === "household_together") {
    const hh = cards?.household_together || {};
    return {
      ...base,
      eyebrow: "The household together",
      headline: `${hh.household_hours ?? 0} hours,`,
      headlineAccent: "under one roof.",
      stats: [
        { value: String(hh.household_hours ?? 0), label: "Household hours" },
        { value: String(hh.household_titles_count ?? 0), label: "Titles finished" },
        { value: String(hh.together_nights ?? 0), label: "Together nights" },
        { value: String(hh.active_members_count ?? 1), label: "Active members" },
      ],
      quote: String(
        hh.note ||
          "Household totals combine everyone's hours and finishes while individual titles stay private.",
      ),
      attribution: "",
    };
  }

  const ny = cards?.next_year || {};
  const recs = Array.isArray(ny.recommendations) ? ny.recommendations.slice(0, 4) : [];
  const recNames = recs.map((r: JsParam) => String(r?.title || "").trim()).filter(Boolean);
  return {
    ...base,
    eyebrow: "Next year, try…",
    headline: "Waiting",
    headlineAccent: String(ny.headline_accent || "on your shelf."),
    stats: recs.map((r: JsParam) => ({
      value: r.year ? String(r.year) : "Unseen",
      label: String(r.title || ""),
    })),
    quote: recNames.length
      ? `Queued up for next year: ${recNames.join(" · ")}`
      : String(ny.subtitle || "Unseen picks waiting in your library."),
    attribution: "",
  };
}

export function formatCardShareFilename(year: number, cardIndex: number): string {
  const safeYear = Number.isInteger(year) ? year : new Date().getUTCFullYear();
  const safeIdx = clampCardIndex(cardIndex) + 1;
  return `projectionist-year-in-review-${safeYear}-card-${safeIdx}.png`;
}
