/**
 * Live Studio (design/boards/live-studio): pure helpers shared by the Board and the Studio.
 */
import type {
  StudioAiring,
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

function sourcePhrase(source: { kind: StudioSourceKind; label: string }): string {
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

type ShareSource = { id: string; weight: number };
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
    const ids = block.source_ids?.length
      ? block.source_ids.filter((id) => known.has(id))
      : [...known];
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
