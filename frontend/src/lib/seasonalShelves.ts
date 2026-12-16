import type {JsonObject, LibraryItem, JsParam} from "../api/types";
/** Helpers for the seasonal-shelf editor on the Live setup (same store as Holidays). */

const MONTHS = [
  "Jan",
  "Feb",
  "Mar",
  "Apr",
  "May",
  "Jun",
  "Jul",
  "Aug",
  "Sep",
  "Oct",
  "Nov",
  "Dec",
];

const MOVABLE_LABELS: Record<string, any> = {
  arbor_day: "Last Friday of April",
  labor_day: "First Monday of September",
  thanksgiving: "Fourth Thursday of November",
};

export function termsToInput(terms: JsParam) {
  return Array.isArray(terms) ? terms.join(", ") : String(terms || "");
}

export function inputToTerms(value: unknown) {
  return String(value || "")
    .split(/[\n,]+/)
    .map((part) => part.trim())
    .filter(Boolean);
}

/** "Oct 31" for fixed days, the rule for movable ones. */
export function shelfDateLabel(item: LibraryItem | null | undefined) {
  if (!item) return "";
  if (item.kind === "movable") {
    return MOVABLE_LABELS[item.movable_rule] || "Moves each year";
  }
  const month = Number(item.month);
  const day = Number(item.day);
  if (!month || !day || month < 1 || month > 12) return "";
  return `${MONTHS[month - 1]} ${day}`;
}

/** New id order after moving the row at `index` by `delta` (−1 up, +1 down). */
export function moveShelfId(ids: JsParam, index: unknown, delta: unknown) {
  const list = Array.isArray(ids) ? [...ids] : [];
  const target = (index as JsParam) + (delta as JsParam);
  if ((index as JsParam) < 0 || (index as JsParam) >= list.length || target < 0 || target >= list.length) return list;
  const [moved] = list.splice(Number(index), 1);
  list.splice(target, 0, moved);
  return list;
}

/** Ids to save when adding a title at the front of the shelf (no duplicates). */
export function addShelfIdFirst(ids: JsParam, id: string | number) {
  const next = (Array.isArray(ids) ? ids : []).filter((value) => Number(value) !== Number(id));
  return [Number(id), ...next.map(Number)];
}

/** Why a title sits where it does, in plain words. */
export function shelfRoleLabel(role?: string | number | null, { hasNote = false }: JsParam = {}) {
  if (hasNote) return "Staff pick";
  if (role === "pin") return "Picked by you";
  if (role === "include") return "Added by you";
  return "Matches the season";
}

/** Staff-pick line under a seasonal Explore poster. */
export function seasonalCardMeta(item: LibraryItem | null | undefined) {
  const note = String(item?.curator_note || item?.why || "").trim();
  if (note) return note;
  return item?.anniversary_text || item?.anniversary_context || null;
}

/**
 * Opening user message when chatting about one seasonal pick (Explore members
 * and Admin Live owner tools share the same seed shape).
 */
export function seasonalPickChatSeed(
  {
  seasonLabel,
  shelfName,
  scopeId,
  title,
  year,
  curatorNote,
  railRole,
}: JsParam = {},
) {
  const label = String(seasonLabel || shelfName || "this season").trim() || "this season";
  const name = String(title || "this title").trim() || "this title";
  const yearBit = year ? ` (${year})` : "";
  const note = String(curatorNote || "").trim();
  const role = String(railRole || "").trim();
  const scope = String(scopeId || "").trim();
  const parts = [
    `We're looking at the ${label} seasonal picks on Explore.`,
    `Focus title: "${name}"${yearBit}.`,
  ];
  if (scope) parts.push(`Season scope: ${scope}.`);
  if (note) parts.push(`Curator note: ${note}`);
  if (role) parts.push(`Shelf role: ${role}.`);
  parts.push(
    "Talk through why this belongs on the shelf this year, suggest library alternatives, or deepen the staff-pick note — keep the professor voice.",
  );
  return parts.join(" ");
}

/** @deprecated Prefer seasonalPickChatSeed — kept for older Admin call sites. */
export function shelfChatSeedMessage(args: JsParam = {}) {
  return seasonalPickChatSeed(args);
}

export const SHELF_PICK_ROLES = [
  "Classic",
  "Family",
  "New this year",
  "Deep cut",
  "After bedtime",
] as const;

export const DEFAULT_ROLE_MIX: Record<string, number> = {
  Classic: 3,
  Family: 3,
  "New this year": 1,
  "Deep cut": 2,
  "After bedtime": 1,
};

/** Explore rail header: "Christmas — [theme]" when the shelf has a theme. */
export function seasonalRailTitle(meta: { label?: string; theme?: string } | null | undefined) {
  const label = String(meta?.label || "Seasonal picks").trim() || "Seasonal picks";
  const theme = String(meta?.theme || "").trim();
  if (!theme) return label;
  return `${label} — ${theme}`;
}

/** Left-rail state for one observance. */
export function observanceListState(
  item: { enabled?: boolean; id?: string } | null | undefined,
  schedule: Array<{ id?: string; active_now?: boolean }> | null | undefined,
) {
  if (!item || item.enabled === false) return "Off";
  const row = (schedule || []).find((entry) => entry?.id === item.id);
  if (row?.active_now) return "On Explore now";
  return "Coming up";
}

/** "2026-12-25" → "Dec 25". */
export function shortDay(iso?: string | null) {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso || ""));
  if (!match) return "";
  const month = MONTHS[Number(match[2]) - 1];
  return month ? `${month} ${Number(match[3])}` : "";
}

function isoDay(date: Date) {
  const y = date.getFullYear();
  const m = String(date.getMonth() + 1).padStart(2, "0");
  const d = String(date.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

type ObservanceRow = {
  id?: string;
  enabled?: boolean;
  grounding_date?: string | null;
  post_shoulder_days?: number | null;
  name?: string;
};
type ScheduleRow = { id?: string; active_now?: boolean; grounding_date?: string };

/**
 * The next time an observance comes round: this year's date, or next year's
 * once this year's window (the day plus its days after) has passed.
 */
export function nextOccurrence(item: ObservanceRow | null | undefined, today: Date = new Date()) {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(item?.grounding_date || ""));
  if (!match) return "";
  const after = Math.max(0, Number(item?.post_shoulder_days) || 0);
  const day = new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
  const end = new Date(day);
  end.setDate(end.getDate() + after);
  const start = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  while (end < start) {
    day.setFullYear(day.getFullYear() + 1);
    end.setFullYear(end.getFullYear() + 1);
  }
  return isoDay(day);
}

/**
 * The Observances list in the board's order: on Explore now, then what's
 * coming up soonest first, then the ones switched off.
 */
export function sortObservances<T extends ObservanceRow>(
  items: T[] | null | undefined,
  schedule: ScheduleRow[] | null | undefined,
  today: Date = new Date(),
) {
  const rank = (item: T) => {
    const state = observanceListState(item, schedule);
    return state === "On Explore now" ? 0 : state === "Coming up" ? 1 : 2;
  };
  return [...(items || [])]
    .map((item) => ({ item, rank: rank(item), next: nextOccurrence(item, today) }))
    .sort(
      (a, b) =>
        a.rank - b.rank ||
        (a.next || "9999").localeCompare(b.next || "9999") ||
        String(a.item.name || "").localeCompare(String(b.item.name || "")),
    )
    .map((row) => row.item);
}

/** Which observance opens first: the first one on Explore or coming up. */
export function defaultObservanceId(
  sorted: ObservanceRow[] | null | undefined,
  schedule: ScheduleRow[] | null | undefined,
) {
  const rows = sorted || [];
  const live = rows.find((item) => observanceListState(item, schedule) !== "Off");
  return (live || rows[0])?.id ?? null;
}

/** Summary under the holiday name: "On Explore Dec 4 – Dec 29 · shelf of 10 · Live block on". */
export function holidaySummary({
  item,
  schedule,
  shelfCount = 0,
}: {
  item?: { id?: string; schedule_publish?: boolean; grounding_date_label?: string } | null;
  schedule?: Array<{ id?: string; window_start?: string; window_end?: string }> | null;
  shelfCount?: number;
} = {}) {
  const row = (schedule || []).find((entry) => entry?.id === item?.id);
  const dates = row?.window_start
    ? `On Explore ${shortDay(row.window_start)} – ${shortDay(row.window_end || row.window_start)}`
    : `On Explore around ${String(item?.grounding_date_label || "its date")}`;
  const size = `shelf of ${Math.max(0, Number(shelfCount) || 0)}`;
  const live = item?.schedule_publish === false ? "Live block off" : "Live block on";
  return `${dates} · ${size} · ${live}`;
}

const MIX_WORDS: Record<string, [string, string]> = {
  Classic: ["classic", "classics"],
  Family: ["family", "family"],
  "New this year": ["new this year", "new this year"],
  "Deep cut": ["deep cut", "deep cuts"],
  "After bedtime": ["after bedtime", "after bedtime"],
};

/** "Mix: 3 classics · 3 family · 1 new this year · 2 deep cuts · 1 after bedtime" (zeros left out). */
export function mixLine(mix: Record<string, number> | null | undefined) {
  const parts = Object.keys(MIX_WORDS)
    .map((role) => {
      const count = Math.max(0, Number(mix?.[role]) || 0);
      if (!count) return "";
      const [one, many] = MIX_WORDS[role];
      return `${count} ${count === 1 ? one : many}`;
    })
    .filter(Boolean);
  return parts.length ? `Mix: ${parts.join(" · ")}` : "Mix: the curator's choice";
}

/** Chip class for a pick's role ("Deep cut" → "deepcut"). */
export function shelfRoleChip(role?: string | null) {
  const map: Record<string, string> = {
    Classic: "classic",
    Family: "family",
    "Deep cut": "deepcut",
    "New this year": "new",
    "After bedtime": "bedtime",
  };
  return map[String(role || "").trim()] || "";
}

export function shelfPickRole(role?: string | null) {
  const text = String(role || "").trim();
  return (SHELF_PICK_ROLES as readonly string[]).includes(text) ? text : "";
}

/**
 * What one click on "Ask the professor to curate" should do.
 * A failed or empty professor reply is an error the shelf must show.
 * A real proposal stays a preview until the owner applies it.
 * A pick with an empty note never ships.
 */
export function curateClickPlan({ error = null, proposal = null }: JsParam = {}) {
  if (error) {
    const message = String(error).trim() || "The professor couldn't curate this shelf.";
    return { ok: false, stage: "preview", theme: "", message, applyPicks: [] };
  }
  const picks = Array.isArray(proposal?.picks) ? proposal.picks : [];
  const theme = String(proposal?.theme || "").trim();
  const applyPicks: JsParam[] = [];
  for (const pick of picks) {
    const libraryItemId = Number(pick?.library_item_id || pick?.id);
    if (!Number.isFinite(libraryItemId) || libraryItemId < 1) continue;
    const note = String(pick?.curator_note || pick?.note || "").trim();
    if (!note) continue;
    const next: JsParam = {
      library_item_id: libraryItemId,
      curator_note: note,
    };
    const role = shelfPickRole(pick?.role || pick?.shelf_role);
    if (role) next.role = role;
    const because = String(pick?.matched_because || "").trim();
    if (because) next.matched_because = because;
    applyPicks.push(next);
  }
  if (!applyPicks.length) {
    return {
      ok: false,
      stage: "preview",
      theme,
      message: "The professor didn't return any picks for this shelf.",
      applyPicks: [],
    };
  }
  return { ok: true, stage: "preview", theme, message: "", applyPicks };
}

/**
 * Cards to show after a professor curate. Keyword/anniversary dump rows drop.
 * A hand pin (replacesMatches false) still keeps the rest of the shelf.
 */
export function visibleCuratedShelf(items: LibraryItem[] | null | undefined, { replacesMatches = false }: JsParam = {}) {
  const rows = Array.isArray(items) ? items : [];
  if (!replacesMatches) return rows;
  const kept = rows.filter((row) => row?.rail_role === "pin" || row?.rail_role === "include");
  return kept.length ? kept : rows;
}

/** Fields the owner edits per shelf (PATCH body for the existing holidays API). */
export function shelfPatchFromForm(form: JsParam, item: LibraryItem | null | undefined) {
  const patch: JsParam = {
    name: String(form.name || "").trim(),
    pre_shoulder_days: Math.max(0, Number(form.pre_shoulder_days) || 0),
    post_shoulder_days: Math.max(0, Number(form.post_shoulder_days) || 0),
    search_terms: inputToTerms(form.search_terms),
    enabled: Boolean(form.enabled),
  };
  if (item?.kind !== "movable") {
    patch.month = Number(form.month) || item?.month || 1;
    patch.day = Number(form.day) || item?.day || 1;
  }
  return patch;
}

export function shelfFormFromItem(item: LibraryItem | null | undefined) {
  return {
    name: item?.name || "",
    month: item?.month ?? 1,
    day: item?.day ?? 1,
    pre_shoulder_days: item?.pre_shoulder_days ?? 7,
    post_shoulder_days: item?.post_shoulder_days ?? 2,
    search_terms: termsToInput(item?.search_terms),
    enabled: item?.enabled !== false,
  };
}

export interface FloatingBoxRect {
  top: number;
  left: number;
  right: number;
  bottom: number;
  width: number;
  height: number;
}

export interface SeasonalWhyPosition {
  top: number;
  left: number;
  placement: "right" | "left" | "below" | "above";
}

/**
 * Compute viewport-fixed coordinates for a seasonal pick's "reasons why"
 * popover so it opens next to and on top of the poster rail without ever
 * clipping or forcing internal scrollbars.
 */
export function computeSeasonalWhyPosition({
  anchor,
  popover,
  viewport,
  gap = 10,
  margin = 12,
}: {
  anchor: FloatingBoxRect;
  popover: { width: number; height: number };
  viewport: { width: number; height: number };
  gap?: number;
  margin?: number;
}): SeasonalWhyPosition {
  const maxLeft = Math.max(margin, viewport.width - margin - popover.width);
  const maxTop = Math.max(margin, viewport.height - margin - popover.height);
  const clamp = (value: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, value));

  const fitsRight = anchor.right + gap + popover.width <= viewport.width - margin;
  const fitsLeft = anchor.left - gap - popover.width >= margin;

  if (fitsRight) {
    return {
      left: Math.round(anchor.right + gap),
      top: Math.round(clamp(anchor.top, margin, maxTop)),
      placement: "right",
    };
  }
  if (fitsLeft) {
    return {
      left: Math.round(anchor.left - gap - popover.width),
      top: Math.round(clamp(anchor.top, margin, maxTop)),
      placement: "left",
    };
  }

  // Narrow viewport: place cleanly below or above the poster, clamped horizontally.
  const centeredLeft = anchor.left + (anchor.width - popover.width) / 2;
  const left = Math.round(clamp(centeredLeft, margin, maxLeft));
  const fitsBelow = anchor.bottom + gap + popover.height <= viewport.height - margin;
  if (fitsBelow) {
    return {
      left,
      top: Math.round(anchor.bottom + gap),
      placement: "below",
    };
  }
  const fitsAbove = anchor.top - gap - popover.height >= margin;
  if (fitsAbove) {
    return {
      left,
      top: Math.round(anchor.top - gap - popover.height),
      placement: "above",
    };
  }
  return {
    left,
    top: Math.round(clamp(anchor.top, margin, maxTop)),
    placement: "below",
  };
}
