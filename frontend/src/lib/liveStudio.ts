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
