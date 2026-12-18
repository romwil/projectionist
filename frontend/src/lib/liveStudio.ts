/**
 * Live Studio (design/boards/live-studio): pure helpers shared by the Board and the Studio.
 */
import type {
  StudioAiring,
  StudioAiringAction,
  StudioBlock,
  StudioChannel,
  StudioHealth,
  StudioPattern,
  StudioSourceKind,
} from "../api/liveStudio";

export const SOURCE_COLOURS = 6;

/** A stable 1…6 colour for a channel: its saved `look.colour`, else one picked from its id. */
export function channelColour(channel: Pick<StudioChannel, "id" | "look">): number {
  const saved = Number(channel.look?.colour);
  if (Number.isInteger(saved) && saved >= 1 && saved <= SOURCE_COLOURS) return saved;
  let hash = 0;
  for (const ch of String(channel.id || "")) hash = (hash * 31 + ch.charCodeAt(0)) >>> 0;
  return (hash % SOURCE_COLOURS) + 1;
}

export function sourceColourVar(index: number): string {
  return `var(--pj-src-${(((index % SOURCE_COLOURS) + SOURCE_COLOURS) % SOURCE_COLOURS) + 1})`;
}

/** Logo text: the saved one, else the initials of the first two words ("Friday Noir" → "FN"). */
export function logoText(channel: Pick<StudioChannel, "name" | "look">): string {
  const saved = String(channel.look?.logo_text || "").trim();
  if (saved) return saved.slice(0, 4).toUpperCase();
  const words = String(channel.name || "")
    .replace(/[^\p{L}\p{N}\s]/gu, " ")
    .split(/\s+/)
    .filter(Boolean);
  if (words.length === 0) return "CH";
  if (words.length === 1) return words[0].slice(0, 2).toUpperCase();
  return (words[0][0] + words[1][0]).toUpperCase();
}

export const PATTERN_LABEL: Record<StudioPattern, string> = {
  mix: "Mix",
  marathon: "Marathon",
  pairs: "Pairs",
  feature: "Feature",
};

const KIND_LABEL: Record<StudioSourceKind, string> = {
  list: "List",
  collection: "Collection",
  show: "Show",
  filter: "Movies",
  items: "Titles",
  holiday: "Holiday",
  recently_added: "Recently added",
};

export function sourcePhrase(source: { kind: StudioSourceKind; label: string }): string {
  if (source.kind === "recently_added") return source.label || "Recently added";
  if (source.kind === "holiday") return `Holiday · ${source.label || "seasonal"}`;
  return source.label
    ? `${KIND_LABEL[source.kind] || "Source"}: ${source.label}`
    : KIND_LABEL[source.kind] || "Source";
}

/** The line under a channel's name on the Board ("5 sources · 2 blocks", "3 shows · Pairs"). */
export function channelBlurb(
  channel: Pick<StudioChannel, "source_count" | "sources_brief" | "block_count" | "block_patterns">,
): string {
  const count = Number(channel.source_count || 0);
  const brief = channel.sources_brief || [];
  let head: string;
  if (count === 0) head = "No sources yet";
  else if (count === 1 && brief[0]) head = sourcePhrase(brief[0]);
  else if (count === 2 && brief.length === 2)
    head = brief.map((s) => s.label || KIND_LABEL[s.kind]).join(" · ");
  else if (count <= 3 && brief.length === count && brief.every((s) => s.kind === "show"))
    head = `${count} shows`;
  else head = `${count} sources`;
  const blocks = Number(channel.block_count || 0);
  if (blocks === 1 && channel.block_patterns?.[0])
    return `${head} · ${PATTERN_LABEL[channel.block_patterns[0]]}`;
  if (blocks > 1) return `${head} · ${blocks} blocks`;
  return head;
}

/** "Show A S1 E9" for an episode, the title for anything else. */
export function airingTitle(
  airing: Pick<StudioAiring, "title" | "show_title" | "season" | "episode"> | null,
): string {
  if (!airing) return "";
  const show = String(airing.show_title || "").trim();
  if (show) {
    const se =
      airing.season != null && airing.episode != null
        ? ` S${airing.season} E${airing.episode}`
        : "";
    return `${show}${se}`;
  }
  return String(airing.title || "").trim() || "Untitled";
}

/** "8:15" (12-hour, no am/pm), the way the guide reads. */
export function clock(ms: number): string {
  const d = new Date(ms);
  const h = d.getHours() % 12 || 12;
  return `${h}:${String(d.getMinutes()).padStart(2, "0")}`;
}

/** "04:00" → "4:00 AM". */
export function rebuildAtLabel(hhmm: string): string {
  const m = /^(\d{1,2}):(\d{2})$/.exec(String(hhmm || ""));
  if (!m) return String(hhmm || "");
  const hour = Number(m[1]);
  return `${hour % 12 || 12}:${m[2]} ${hour < 12 ? "AM" : "PM"}`;
}

/** "Wed 30 Dec". */
export function shortDate(ms: number): string {
  if (!ms) return "";
  const d = new Date(ms);
  const day = d.toLocaleDateString("en-GB", { weekday: "short" });
  const month = d.toLocaleDateString("en-GB", { month: "short" });
  return `${day} ${d.getDate()} ${month}`;
}

export function upNextLine(channel: Pick<StudioChannel, "up_next">): string {
  const next = channel.up_next;
  if (!next) return "";
  return `Up next · ${airingTitle(next)} · ${clock(next.starts_at_ms)}`;
}

/** The Board's "Tonight" cell. */
export function tonightLine(
  channel: Pick<StudioChannel, "enabled" | "tonight" | "youth_safe" | "rules">,
): string {
  if (!channel.enabled) return "Off air";
  const t = channel.tonight;
  if (t) {
    const feature = t.block_pattern === "feature" && !t.show_title ? "Feature: " : "";
    const special = t.kind === "special" ? "Special: " : "";
    return `${clock(t.starts_at_ms)} ${special || feature}${airingTitle(t)}`;
  }
  if (channel.youth_safe) return `Youth-safe · ${String(channel.rules?.youth_max_rating || "PG")}`;
  return "Nothing set for tonight";
}

export type PillTone = "ok" | "warn" | "err" | "mut";

export function healthTone(health: Pick<StudioHealth, "state"> | null | undefined): PillTone {
  switch (health?.state) {
    case "ok":
      return "ok";
    case "warn":
      return "warn";
    case "empty":
      return "err";
    default:
      return "mut";
  }
}

/** Move one id within an order (drag on the Board). */
export function moveId(ids: string[], from: number, to: number): string[] {
  if (from === to || from < 0 || from >= ids.length) return ids.slice();
  const next = ids.slice();
  const [item] = next.splice(from, 1);
  next.splice(Math.max(0, Math.min(to, next.length)), 0, item);
  return next;
}

/**
 * Numbers after a drag: the channels keep today's numbers as slots and take them in the
 * new order (the server's `reorder` with `renumber` and no start number does the same).
 */
export function renumbered(
  channels: Pick<StudioChannel, "id" | "number">[],
  order: string[],
): Map<string, number> {
  const slots = channels.map((c) => c.number).sort((a, b) => a - b);
  return new Map(order.map((id, index) => [id, slots[index]]));
}

// ── Pool ──────────────────────────────────────────────────────────────────

type ShareSource = { id: string; weight: number; rules?: { takeover_only?: boolean } };
type ShareBlock = { days: string; start_min: number; end_min: number; source_ids: string[] };

export const ALL_DAY_BLOCK: ShareBlock = {
  days: "1111111",
  start_min: 0,
  end_min: 1440,
  source_ids: [],
};

export function blockMinutes(block: Pick<ShareBlock, "start_min" | "end_min">): number {
  const start = block.start_min;
  const end = block.end_min % 1440 === start ? start : block.end_min;
  return end > start ? end - start : end + 1440 - start;
}

export type SourceShare = { share: number; minutes14d: number };

/**
 * Each source's share of airtime: every block (or the implicit all-day Mix) splits its minutes
 * among its sources by weight. A source no block uses gets 0. `minutes14d` is that airtime over
 * the 14-day programme.
 */
export function sourceShares(
  sources: ShareSource[],
  blocks: ShareBlock[],
): Map<string, SourceShare> {
  const known = new Set(sources.map((s) => s.id));
  const weight = new Map(sources.map((s) => [s.id, Math.max(0, Number(s.weight) || 0)]));
  const perWeek = new Map(sources.map((s) => [s.id, 0]));
  let total = 0;
  for (const block of blocks.length ? blocks : [ALL_DAY_BLOCK]) {
    const days = String(block.days || "")
      .split("")
      .filter((d) => d === "1").length;
    const minutes = blockMinutes(block) * days;
    if (!minutes) continue;
    // A takeover-only source (a holiday's lineup) never airs in the whole-pool mix.
    const ids = block.source_ids?.length
      ? block.source_ids.filter((id) => known.has(id))
      : sources.filter((s) => !s.rules?.takeover_only).map((s) => s.id);
    const sum = ids.reduce((acc, id) => acc + (weight.get(id) || 0), 0);
    total += minutes;
    if (!sum) continue;
    for (const id of ids)
      perWeek.set(id, (perWeek.get(id) || 0) + (minutes * (weight.get(id) || 0)) / sum);
  }
  return new Map(
    sources.map((s) => {
      const week = perWeek.get(s.id) || 0;
      return [s.id, { share: total ? week / total : 0, minutes14d: week * 2 }];
    }),
  );
}

export type WeightName = "low" | "normal" | "high";

export function weightName(weight: number): WeightName {
  if (weight <= 1) return "low";
  if (weight <= 2) return "normal";
  return "high";
}

/** "61 h" for long pools, "45 m" under an hour. */
export function hoursLabel(minutes: number): string {
  const m = Math.max(0, Math.round(Number(minutes) || 0));
  if (m < 60) return `${m} m`;
  return `${Math.round(m / 60)} h`;
}

/** "1h 28m". */
export function runtimeLabel(ms: number): string {
  const m = Math.max(0, Math.round((Number(ms) || 0) / 60000));
  const h = Math.floor(m / 60);
  if (!h) return `${m}m`;
  return m % 60 ? `${h}h ${m % 60}m` : `${h}h`;
}

export const ORDER_LABEL: Record<string, string> = {
  in_order: "In order",
  rotate: "Rotate",
  shuffle: "Shuffle",
  newest_first: "Newest first",
};

export const SOURCE_ICON: Record<string, string> = {
  list: "list",
  collection: "video_library",
  show: "tv",
  filter: "movie_filter",
  items: "list",
  holiday: "celebration",
  recently_added: "fiber_new",
  curator: "auto_awesome",
};

export const SOURCE_KIND_TITLE: Record<string, string> = {
  list: "List",
  collection: "Collection",
  show: "Show",
  filter: "Movies by filter",
  items: "Titles",
  holiday: "Holiday",
  recently_added: "Recently added",
  curator: "Ask the curator",
};

type PoolSource = { kind: string; rules?: Record<string, unknown>; match_count?: number };

/** A curator pick is a filter source made from a sentence (its motif); it shows as its own kind. */
export function sourceKindKey(source: PoolSource): string {
  if (source.kind === "filter" && String(source.rules?.motif || "").trim()) return "curator";
  return source.kind;
}

/** Count noun: "36 episodes", "112 matches", "38 titles". */
export function matchLabel(source: PoolSource & { match_minutes?: number }): string {
  const n = Number(source.match_count || 0);
  const kind = sourceKindKey(source);
  const noun = kind === "show" ? "episode" : kind === "filter" ? "match" : "title";
  const plural = n === 1 ? noun : noun === "match" ? "matches" : `${noun}s`;
  return `${n} ${plural} · ${hoursLabel(source.match_minutes || 0)}`;
}

/** The rules a source shows as chips (its overrides, else the channel's order). */
export function sourceRuleChips(
  source: PoolSource,
  channelRules: { order?: string; no_repeat_days?: number } = {},
): string[] {
  const rules = source.rules || {};
  const chips: string[] = [];
  if (rules.imported_order) chips.push("Today's order");
  else {
    const order = String(rules.order || channelRules.order || "shuffle");
    chips.push(
      order === "in_order" && source.kind === "show"
        ? "In order, continuing"
        : ORDER_LABEL[order] || order,
    );
  }
  const days = rules.no_repeat_days;
  if (typeof days === "number") chips.push(`Don't repeat ${days} ${days === 1 ? "day" : "days"}`);
  if (rules.skip_specials) chips.push("No specials");
  if (rules.takeover_only) chips.push("Holiday evenings only");
  return chips;
}

/** "Seasons 1–3 of 5", "All 5 seasons". */
export function seasonRangeLabel(
  from: number | undefined,
  to: number | undefined,
  total?: number,
): string {
  const of = total ? ` of ${total}` : "";
  if (from == null && to == null)
    return total ? `All ${total} ${total === 1 ? "season" : "seasons"}` : "All seasons";
  const a = from ?? 1;
  const b = to ?? total ?? a;
  return a === b ? `Season ${a}${of}` : `Seasons ${a}–${b}${of}`;
}

// ── Preview moments ───────────────────────────────────────────────────────

export type PreviewAiring = {
  starts_at_ms: number;
  ends_at_ms: number;
  kind: string;
};

export type Moment<A> = { key: "now" | "tonight" | "saturday"; label: string; airing: A | null };

function atLocal(base: Date, dayOffset: number, hour: number, minute = 0): number {
  const d = new Date(
    base.getFullYear(),
    base.getMonth(),
    base.getDate() + dayOffset,
    hour,
    minute,
    0,
    0,
  );
  return d.getTime();
}

function contentAt<A extends PreviewAiring>(airings: A[], at: number): A | null {
  const sorted = airings
    .filter((a) => a.kind !== "flex")
    .sort((x, y) => x.starts_at_ms - y.starts_at_ms);
  return (
    sorted.find((a) => a.starts_at_ms <= at && a.ends_at_ms > at) ||
    sorted.find((a) => a.starts_at_ms >= at) ||
    null
  );
}

function amPm(ms: number): string {
  const d = new Date(ms);
  return `${clock(ms)} ${d.getHours() < 12 ? "am" : "pm"}`;
}

/** The three preview moments: on now, tonight at 8 (tomorrow once it's past 11 pm), Saturday 9:00. */
export function previewMoments<A extends PreviewAiring>(airings: A[], now: number): Moment<A>[] {
  const base = new Date(now);
  const lateNight = base.getHours() >= 23;
  const eight = atLocal(base, lateNight ? 1 : 0, 20);
  const tonightAiring = airings
    .filter(
      (a) => a.kind !== "flex" && a.starts_at_ms >= eight && a.starts_at_ms < eight + 3 * 3600_000,
    )
    .sort((x, y) => x.starts_at_ms - y.starts_at_ms)[0];
  const offset = (6 - base.getDay() + 7) % 7;
  let saturday = atLocal(base, offset, 9);
  if (saturday <= now) saturday = atLocal(base, offset + 7, 9);
  return [
    { key: "now", label: `On now · ${amPm(now)}`, airing: contentAt(airings, now) },
    {
      key: "tonight",
      label: lateNight ? "Tomorrow at 8" : "Tonight at 8",
      airing: tonightAiring || contentAt(airings, eight),
    },
    { key: "saturday", label: "Saturday morning · 9:00", airing: contentAt(airings, saturday) },
  ];
}

// ── Schedule ──────────────────────────────────────────────────────────────

export const DAY_SHORT = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"] as const;
export const DAY_LONG = [
  "Monday",
  "Tuesday",
  "Wednesday",
  "Thursday",
  "Friday",
  "Saturday",
  "Sunday",
] as const;
export const DAY_LETTER = ["M", "T", "W", "T", "F", "S", "S"] as const;

export const PATTERN_HELP: Record<StudioPattern, string> = {
  mix: "Plays the block's sources by share.",
  marathon: "One show back to back, in order.",
  pairs: "Two episodes of a show, then the next show.",
  feature: "One movie at the block start, then the pool.",
};

/** Monday = 0, like the server's day mask. */
export function weekdayIndex(date: Date): number {
  return (date.getDay() + 6) % 7;
}

export function snapMinutes(minute: number, step = 15): number {
  return Math.max(0, Math.min(1440, Math.round(minute / step) * step));
}

/** 1200 → "8:00 pm"; 0 and 1440 → "12:00 am". */
export function minuteLabel(minute: number, withSuffix = true): string {
  const m = ((minute % 1440) + 1440) % 1440;
  const hour = Math.floor(m / 60);
  const text = `${hour % 12 || 12}:${String(m % 60).padStart(2, "0")}`;
  return withSuffix ? `${text} ${hour < 12 ? "am" : "pm"}` : text;
}

/** "8:00–10:00 pm", or "8:00 am–1:00 pm" across noon/midnight. */
export function minuteRangeLabel(start: number, end: number): string {
  const half = (m: number) => (((m % 1440) + 1440) % 1440 < 720 ? "am" : "pm");
  if (half(start) === half(end)) return `${minuteLabel(start, false)}–${minuteLabel(end)}`;
  return `${minuteLabel(start)}–${minuteLabel(end)}`;
}

/** "20:00" ↔ 1200, for <input type="time">. */
export function minuteToInput(minute: number): string {
  const m = ((minute % 1440) + 1440) % 1440;
  return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
}

export function inputToMinute(value: string): number | null {
  const m = /^(\d{1,2}):(\d{2})/.exec(value || "");
  if (!m) return null;
  const minute = Number(m[1]) * 60 + Number(m[2]);
  return minute >= 0 && minute < 1440 ? minute : null;
}

/** "1111000" → "Mon–Thu"; "0000100" → "Fri"; "1111111" → "Every day". */
export function daysLabel(days: string): string {
  const mask = String(days || "")
    .padEnd(7, "0")
    .slice(0, 7);
  if (mask === "1111111") return "Every day";
  if (mask === "1111100") return "Weekdays";
  if (mask === "0000011") return "Weekends";
  if (!mask.includes("1")) return "No days";
  const runs: string[] = [];
  let i = 0;
  while (i < 7) {
    if (mask[i] !== "1") {
      i += 1;
      continue;
    }
    let j = i;
    while (j + 1 < 7 && mask[j + 1] === "1") j += 1;
    if (j - i >= 2) runs.push(`${DAY_SHORT[i]}–${DAY_SHORT[j]}`);
    else for (let k = i; k <= j; k += 1) runs.push(DAY_SHORT[k]);
    i = j + 1;
  }
  return runs.join(", ");
}

export function toggleDay(days: string, index: number): string {
  const mask = String(days || "")
    .padEnd(7, "0")
    .slice(0, 7)
    .split("");
  mask[index] = mask[index] === "1" ? "0" : "1";
  return mask.join("");
}

export type BlockSegment = { day: number; start: number; end: number; continued: boolean };

/** Where a block sits in the week: one segment per day, split at midnight when it runs over. */
export function blockSegments(
  block: Pick<StudioBlock, "days" | "start_min" | "end_min">,
): BlockSegment[] {
  const mask = String(block.days || "").padEnd(7, "0");
  const start = block.start_min;
  const end = block.end_min;
  const out: BlockSegment[] = [];
  for (let day = 0; day < 7; day += 1) {
    if (mask[day] !== "1") continue;
    if (end > start) out.push({ day, start, end, continued: false });
    else {
      out.push({ day, start, end: 1440, continued: false });
      if (end > 0) out.push({ day: (day + 1) % 7, start: 0, end, continued: true });
    }
  }
  return out;
}

export function blockMinutesPerDay(block: Pick<StudioBlock, "start_min" | "end_min">): number {
  return block.end_min > block.start_min
    ? block.end_min - block.start_min
    : 1440 - block.start_min + block.end_min;
}

/** "Whole pool", "Noir films", "Noir films, then pool", "Show A & Show B". */
export function blockSourcesLabel(
  block: Pick<StudioBlock, "pattern" | "source_ids" | "feature_source_id">,
  sources: { id: string; label: string }[],
): string {
  const name = (id: string) => sources.find((s) => s.id === id)?.label || "A source";
  const listed = block.source_ids.filter((id) => sources.some((s) => s.id === id)).map(name);
  const rest = listed.length ? listed.join(block.pattern === "pairs" ? " & " : ", ") : "Whole pool";
  if (block.pattern === "feature" && block.feature_source_id) {
    return `${name(block.feature_source_id)}, then ${listed.length ? rest : "pool"}`;
  }
  return rest;
}

export function blockName(block: Pick<StudioBlock, "label" | "pattern" | "days">): string {
  const label = String(block.label || "").trim();
  if (label) return label;
  return `${daysLabel(block.days)} ${PATTERN_LABEL[block.pattern].toLowerCase()}`;
}

// ── Programme ─────────────────────────────────────────────────────────────

/** "1951 · 1h 22m", or "S2 E4 · The Pier · 47m" for an episode. */
export function airingMeta(
  airing: Pick<
    StudioAiring,
    "title" | "show_title" | "season" | "episode" | "year" | "starts_at_ms" | "ends_at_ms" | "kind"
  >,
): string {
  const run = runtimeLabel(airing.ends_at_ms - airing.starts_at_ms);
  if (airing.kind === "flex") return `Filler · ${run}`;
  if (String(airing.show_title || "").trim()) {
    const se =
      airing.season != null && airing.episode != null ? `S${airing.season} E${airing.episode}` : "";
    return [se, airing.title, run].filter(Boolean).join(" · ");
  }
  return [airing.year, run].filter(Boolean).join(" · ");
}

/** The headline: the show for an episode, else the title. */
export function airingHeadline(
  airing: Pick<StudioAiring, "title" | "show_title" | "kind">,
): string {
  if (airing.kind === "flex") return "Filler";
  return String(airing.show_title || "").trim() || String(airing.title || "") || "Untitled";
}

/** "7:05 pm". */
export function clockAmPm(ms: number): string {
  const d = new Date(ms);
  const h = d.getHours();
  return `${h % 12 || 12}:${String(d.getMinutes()).padStart(2, "0")} ${h < 12 ? "am" : "pm"}`;
}

export function startOfLocalDay(ms: number): number {
  const d = new Date(ms);
  d.setHours(0, 0, 0, 0);
  return d.getTime();
}

/** The next ``count`` local days from ``now``: start/end ms, "Thu" and the date number. */
export function programmeDays(
  now: number,
  count = 14,
): { start: number; end: number; weekday: string; date: number }[] {
  const out: { start: number; end: number; weekday: string; date: number }[] = [];
  let start = startOfLocalDay(now);
  for (let i = 0; i < count; i += 1) {
    const d = new Date(start);
    const next = new Date(start);
    next.setDate(next.getDate() + 1);
    out.push({
      start,
      end: next.getTime(),
      weekday: DAY_SHORT[weekdayIndex(d)],
      date: d.getDate(),
    });
    start = next.getTime();
  }
  return out;
}

export const AIRING_ACTION_LABEL: Record<StudioAiringAction, string> = {
  pin: "Pin",
  unpin: "Unpin",
  skip: "Skip",
  swap: "Swap",
  "air-next": "Air next",
};

/** "fits to 5:31", "pads 13 min" or "original": how a swap fits the slot. */
export function swapFitLabel(option: {
  original: boolean;
  delta_ms: number;
  ends_at_ms: number;
}): string {
  if (option.original) return "original";
  const minutes = Math.round(option.delta_ms / 60000);
  if (minutes < 0) return `pads ${-minutes} min`;
  return `fits to ${clock(option.ends_at_ms)}`;
}

/** Save-bar summary: "Swap at 3:50 am, Special at 2:00 am." */
export function editsSummary(items: { label: string; at_ms: number }[]): string {
  if (!items.length) return "";
  const sorted = [...items].sort((a, b) => a.at_ms - b.at_ms);
  return `${sorted.map((i) => `${i.label} at ${clockAmPm(i.at_ms)}`).join(", ")}.`;
}

/** Edits replay latest first, so an earlier edit's rebuild never removes a later edit's airing. */
export function replayOrder<T extends { at_ms: number }>(edits: T[]): T[] {
  return [...edits].sort((a, b) => b.at_ms - a.at_ms);
}

// ── Look & health ─────────────────────────────────────────────────────────

/** "1 to fix · 1 to watch" from health notes (err = fix, warn = watch); "" when clear. */
export function healthCounts(notes: { tone: string }[]): string {
  const fix = notes.filter((n) => n.tone === "err").length;
  const watch = notes.filter((n) => n.tone === "warn").length;
  return [fix ? `${fix} to fix` : "", watch ? `${watch} to watch` : ""].filter(Boolean).join(" · ");
}

/** 34_800_000 → "9 h 40 m". */
export function hoursMinutes(ms: number): string {
  const total = Math.max(0, Math.round((Number(ms) || 0) / 60000));
  const h = Math.floor(total / 60);
  const m = total % 60;
  if (!h) return `${m} m`;
  return m ? `${h} h ${m} m` : `${h} h`;
}

/** On “Example List” but not in Plex: A, B, C (and 4 more). */
export function missingLine(items: { source_label: string; title: string }[], show = 3): string {
  if (!items.length) return "Every title on the channel’s lists is in the library.";
  const lists = [...new Set(items.map((i) => i.source_label || "a list"))];
  const where = lists.length === 1 ? `On “${lists[0]}”` : `On ${lists.length} lists`;
  const names = items.slice(0, show).map((i) => i.title);
  const more = items.length > show ? ` and ${items.length - show} more` : "";
  return `${where} but not in Plex: ${names.join(", ")}${more}`;
}

// ── Curator draft ─────────────────────────────────────────────────────────

/** "Mornings · Every day 6–noon · Mix · Show A" for a draft block (sources named "#0", "#1"…). */
export function draftBlockLine(
  block: {
    label?: string;
    days: string;
    start_min: number;
    end_min: number;
    pattern: StudioPattern;
    source_ids: string[];
  },
  sources: { label?: string; kind: StudioSourceKind }[],
): string {
  const names = block.source_ids
    .map((ref) => sources[Number(String(ref).replace("#", ""))])
    .filter(Boolean)
    .map((s) => s.label || KIND_LABEL[s.kind]);
  return [
    block.label || "",
    `${daysLabel(block.days)} ${minuteRangeLabel(block.start_min, block.end_min)}`,
    PATTERN_LABEL[block.pattern],
    names.length ? names.join(", ") : "Whole pool",
  ]
    .filter(Boolean)
    .join(" · ");
}

// ── Between programmes (phase 4) ────────────────────────────────────────────

export type StationIdRule = { enabled: boolean; every: "programme" | "hour" };
export type FillerRule = { mode: "clips" | "card"; folders: string[] | null; trailers: boolean };
export type BreakStyle = "none" | "light" | "classic";

export const BREAK_COPY: Record<BreakStyle, string> = {
  none: "Programmes play straight through.",
  light: "One one-minute break about every half hour.",
  classic: "A two-minute break about every 9 minutes, like broadcast TV.",
};

export function stationIdRule(rules: Record<string, unknown> | undefined | null): StationIdRule {
  const raw = rules?.station_ids as Partial<StationIdRule> | null | undefined;
  if (!raw || typeof raw !== "object") return { enabled: false, every: "programme" };
  return { enabled: raw.enabled !== false, every: raw.every === "hour" ? "hour" : "programme" };
}

export function fillerRule(rules: Record<string, unknown> | undefined | null): FillerRule {
  const raw = rules?.filler as Partial<FillerRule> | null | undefined;
  if (!raw || typeof raw !== "object") return { mode: "clips", folders: null, trailers: false };
  return {
    mode: raw.mode === "card" ? "card" : "clips",
    folders: Array.isArray(raw.folders) ? raw.folders.map(String) : null,
    trailers: Boolean(raw.trailers),
  };
}

export function breakStyle(rules: Record<string, unknown> | undefined | null): BreakStyle {
  const value = rules?.breaks;
  return value === "light" || value === "classic" ? value : "none";
}

// ── Viewing insights (phase 4) ─────────────────────────────────────────────

export function hourLabel(hour: number): string {
  const h = ((hour % 24) + 24) % 24;
  return `${h % 12 || 12} ${h < 12 ? "am" : "pm"}`;
}

/** "Busiest around 9 pm" from tunes per hour of the day. */
export function busiestHourLine(byHour: number[]): string {
  let best = -1;
  let count = 0;
  byHour.forEach((n, hour) => {
    if (n > count) {
      count = n;
      best = hour;
    }
  });
  return best < 0 ? "No tune-ins yet." : `Busiest around ${hourLabel(best)}.`;
}

/** "62% stay for the next programme", or why there's no number yet. */
export function stayedLine(stayed: { rate: number | null; counted: number }): string {
  if (stayed.rate == null || !stayed.counted)
    return "Not enough finished programmes to tell who stays yet.";
  return `${Math.round(stayed.rate * 100)}% stay for the next programme (of ${stayed.counted}).`;
}

// ── Who can watch (phase 4) ────────────────────────────────────────────────

export type HouseholdMember = {
  id: string;
  display_name?: string;
  role?: string;
  is_youth?: boolean | number;
  disabled?: boolean | number;
};

/** The chosen members, or null when everyone can watch. */
export function audienceIds(rules: Record<string, unknown> | undefined | null): string[] | null {
  const raw = rules?.audience as { user_ids?: unknown } | null | undefined;
  if (!raw || typeof raw !== "object" || !Array.isArray(raw.user_ids)) return null;
  return raw.user_ids.map(String);
}

export function audienceLine(chosen: string[] | null, members: HouseholdMember[]): string {
  if (chosen == null)
    return "Everyone in the household can watch it (youth members on youth-safe channels).";
  if (chosen.length === 0) return "Only owners can watch it until you choose members.";
  const names = members
    .filter((m) => chosen.includes(m.id))
    .map((m) => m.display_name || "A member");
  const shown = names.length ? names.join(", ") : `${chosen.length} chosen`;
  return `Owners and ${shown} can watch it. It's hidden from everyone else's guide.`;
}
