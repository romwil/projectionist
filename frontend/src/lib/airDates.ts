/** Pure date formatting helpers for TV season and episode air dates. */

const ISO_DATE_RE = /^(\d{4})-(\d{2})-(\d{2})/;

export interface FormattedAirDate {
  text: string;
  isFuture: boolean;
  iso: string;
}

/**
 * Validate and normalize an ISO calendar date (`YYYY-MM-DD`).
 * Rejects impossible calendar dates (e.g. `2015-02-30`) and malformed strings
 * so the UI never renders `"Invalid Date"`.
 */
export function normalizeIsoDate(value: unknown): string | null {
  const raw = String(value ?? "").trim();
  if (!raw) return null;
  const match = ISO_DATE_RE.exec(raw);
  if (!match) return null;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  if (month < 1 || month > 12 || day < 1 || day > 31) return null;
  const check = new Date(Date.UTC(year, month - 1, day));
  if (
    Number.isNaN(check.getTime()) ||
    check.getUTCFullYear() !== year ||
    check.getUTCMonth() !== month - 1 ||
    check.getUTCDate() !== day
  ) {
    return null;
  }
  return `${match[1]}-${match[2]}-${match[3]}`;
}

export function todayIsoDate(now: Date = new Date()): string {
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

export function isFutureAirDate(
  iso: string | null | undefined,
  todayIso: string = todayIsoDate(),
): boolean {
  const normalized = normalizeIsoDate(iso);
  if (!normalized) return false;
  return normalized > todayIso;
}

function utcDateForIso(iso: string): Date {
  return new Date(`${iso}T12:00:00Z`);
}

/**
 * Compact episode air date for episode rows and neighbor cards:
 * - Past/today: `"5 May 2015"` (short month)
 * - Future same year: `"Airs 12 Dec"`
 * - Future later year: `"Airs 12 Dec 2027"`
 * - Missing/invalid: `null`
 */
export function formatEpisodeAirDate(
  value: unknown,
  opts: { todayIso?: string; locale?: string } = {},
): FormattedAirDate | null {
  const iso = normalizeIsoDate(value);
  if (!iso) return null;
  const today = opts.todayIso ?? todayIsoDate();
  const locale = opts.locale || "en-GB";
  const date = utcDateForIso(iso);
  const isFuture = iso > today;
  if (isFuture) {
    const sameYear = iso.slice(0, 4) === today.slice(0, 4);
    const formatted = date.toLocaleDateString(locale, {
      day: "numeric",
      month: "short",
      ...(sameYear ? {} : { year: "numeric" }),
      timeZone: "UTC",
    });
    return { text: `Airs ${formatted}`, isFuture: true, iso };
  }
  const formatted = date.toLocaleDateString(locale, {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  });
  return { text: formatted, isFuture: false, iso };
}

/**
 * Full episode air date for the Episode page header:
 * - Past/today: `"Aired Tue, 18 May 2010"` / `"Aired Tuesday, 18 May 2010"`
 * - Future: `"Airs Thursday, 10 Dec"` (includes year when beyond the current year)
 * - Missing/invalid: `null`
 */
export function formatFullEpisodeAirDate(
  value: unknown,
  opts: { todayIso?: string; locale?: string } = {},
): FormattedAirDate | null {
  const iso = normalizeIsoDate(value);
  if (!iso) return null;
  const today = opts.todayIso ?? todayIsoDate();
  const locale = opts.locale || "en-GB";
  const date = utcDateForIso(iso);
  const isFuture = iso > today;
  if (isFuture) {
    const sameYear = iso.slice(0, 4) === today.slice(0, 4);
    const formatted = date.toLocaleDateString(locale, {
      weekday: "long",
      day: "numeric",
      month: "short",
      ...(sameYear ? {} : { year: "numeric" }),
      timeZone: "UTC",
    });
    return { text: `Airs ${formatted}`, isFuture: true, iso };
  }
  const formatted = date.toLocaleDateString(locale, {
    weekday: "long",
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  });
  return { text: `Aired ${formatted}`, isFuture: false, iso };
}

/**
 * Season chip year or span: `"2015"`, `"2015–2016"`, or `""` when no valid dates exist.
 */
export function formatSeasonAirYears(firstIso: unknown, lastIso: unknown): string {
  const first = normalizeIsoDate(firstIso);
  const last = normalizeIsoDate(lastIso);
  const startYear = first ? first.slice(0, 4) : "";
  const endYear = last ? last.slice(0, 4) : "";
  if (!startYear && !endYear) return "";
  if (!startYear) return endYear;
  if (!endYear || startYear === endYear) return startYear;
  return `${startYear}–${endYear}`;
}
