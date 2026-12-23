/**
 * Weather Channel stage geometry (design/specs/weather.md, boards in
 * design/boards/weather/). The TV boards are drawn on a fixed 1920×1080 stage
 * and the iPad boards on 1194×834; the app scales the whole stage to fit. These
 * helpers turn the forecast payload into the boards' stage-pixel positions.
 */

type Row = Record<string, any>;

export const TV_STAGE = { width: 1920, height: 1080 } as const;
export const IPAD_STAGE = { width: 1194, height: 834 } as const;

/** Uniform scale that fits a stage inside the viewport (letterboxed). */
export function stageScale(
  viewportWidth: number,
  viewportHeight: number,
  stage: { width: number; height: number } = TV_STAGE,
): number {
  const w = Number(viewportWidth);
  const h = Number(viewportHeight);
  if (!(w > 0) || !(h > 0)) return 1;
  return Math.min(w / stage.width, h / stage.height);
}

function num(value: unknown): number | null {
  if (value == null || value === "") return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

export function degrees(value: unknown): string {
  const n = num(value);
  return n == null ? "—" : `${Math.round(n)}°`;
}

/** "4 PM" → "4P", "12 AM" → "12A" (the hourly axis). */
export function shortHourLabel(label: unknown): string {
  const text = String(label || "").trim();
  const match = text.match(/^(\d{1,2})(?::\d{2})?\s*([AP])\.?M\.?$/i);
  if (!match) return text;
  return `${Number(match[1])}${match[2].toUpperCase()}`;
}

/** "2026-11-04T06:21" or "6:21 AM" → "6:21 AM". */
export function clockLabel(value: unknown): string {
  const text = String(value || "");
  const iso = text.match(/T(\d{2}):(\d{2})/);
  if (iso) {
    const hour = Number(iso[1]);
    return `${hour % 12 || 12}:${iso[2]} ${hour >= 12 ? "PM" : "AM"}`;
  }
  return text;
}

/** Minutes after midnight for an ISO local time or a "6:21 AM" clock. */
export function minutesOfDay(value: unknown): number | null {
  const text = String(value || "");
  const iso = text.match(/T(\d{2}):(\d{2})/);
  if (iso) return Number(iso[1]) * 60 + Number(iso[2]);
  const clock = text.match(/(\d{1,2}):(\d{2})\s*(AM|PM)/i);
  if (!clock) return null;
  let hour = Number(clock[1]) % 12;
  if (clock[3].toUpperCase() === "PM") hour += 12;
  return hour * 60 + Number(clock[2]);
}

export type HourPoint = {
  x: number;
  y: number;
  temp: number | null;
  label: string;
  precip: number;
  barY: number;
  barHeight: number;
};

/**
 * The 12-hour board (tv-hourly): points 140 → 1780 px, the warmest at y 317 and
 * the coolest at y 567; rain bars on a baseline at y 860, 3.2 px per percent.
 */
export function hourlyChart(
  hours: Row[],
  {
    x0 = 140,
    x1 = 1780,
    top = 317,
    bottom = 567,
    base = 860,
    perPct = 3.2,
  }: {
    x0?: number;
    x1?: number;
    top?: number;
    bottom?: number;
    base?: number;
    perPct?: number;
  } = {},
): HourPoint[] {
  const rows = (Array.isArray(hours) ? hours : []).slice(0, 12);
  const temps = rows.map((h) => num(h?.temp)).filter((n): n is number => n != null);
  const max = temps.length ? Math.max(...temps) : 0;
  const min = temps.length ? Math.min(...temps) : 0;
  const span = max - min;
  const step = rows.length > 1 ? (x1 - x0) / (rows.length - 1) : 0;
  return rows.map((row, index) => {
    const temp = num(row?.temp);
    const y =
      temp == null
        ? bottom
        : span
          ? top + ((max - temp) / span) * (bottom - top)
          : (top + bottom) / 2;
    const precip = Math.max(0, Math.min(100, num(row?.precip) ?? 0));
    const barHeight = Math.round(precip * perPct);
    return {
      x: Math.round(x0 + index * step),
      y: Math.round(y),
      temp,
      label: shortHourLabel(row?.label),
      precip,
      barY: base - barHeight,
      barHeight,
    };
  });
}

/** Index of the first warmest hour, or -1. */
export function warmestIndex(hours: Row[]): number {
  let best = -1;
  let bestTemp = -Infinity;
  (hours || []).forEach((row, index) => {
    const t = num(row?.temp);
    if (t != null && t > bestTemp) {
      bestTemp = t;
      best = index;
    }
  });
  return best;
}

/** Index of the first wettest hour with any chance of rain, or -1. */
export function peakRainIndex(hours: Row[]): number {
  let best = -1;
  let bestPct = 0;
  (hours || []).forEach((row, index) => {
    const p = num(row?.precip) ?? 0;
    if (p > bestPct) {
      bestPct = p;
      best = index;
    }
  });
  return best;
}

function hourOf(row: Row | undefined): number | null {
  const m =
    minutesOfDay(row?.time) ??
    minutesOfDay(row?.label?.replace?.(/^(\d{1,2})\s*([AP]M)$/i, "$1:00 $2"));
  return m == null ? null : Math.floor(m / 60);
}

/** The hourly board's headline: "Warmest at 6 PM, then a cool, damp night." */
export function hourlyHeadline(hours: Row[]): string {
  const rows = (Array.isArray(hours) ? hours : []).slice(0, 12);
  if (rows.length < 2) return "";
  const warm = warmestIndex(rows);
  if (warm < 0) return "";
  const peak = rows[warm];
  const peakTemp = num(peak.temp) ?? 0;
  if (warm === rows.length - 1) return `Warming to ${Math.round(peakTemp)}° by ${peak.label}.`;
  const after = rows
    .slice(warm)
    .map((r) => num(r?.temp))
    .filter((n): n is number => n != null);
  const drop = peakTemp - Math.min(...after);
  const rain = Math.max(0, ...rows.map((r) => num(r?.precip) ?? 0));
  const adjectives: string[] = [];
  if (drop >= 8) adjectives.push("cool");
  if (rain >= 30) adjectives.push("damp");
  const endHour = hourOf(rows[rows.length - 1]);
  const period =
    endHour == null
      ? "stretch"
      : endHour >= 20 || endHour < 6
        ? "night"
        : endHour >= 17
          ? "evening"
          : "afternoon";
  const lead = warm === 0 ? "Warmest now" : `Warmest at ${peak.label}`;
  if (!adjectives.length) return `${lead}, then steady.`;
  return `${lead}, then a ${adjectives.join(", ")} ${period}.`;
}

export type DayColumn = {
  name: string;
  rain: string;
  high: string;
  low: string;
  highTop: number;
  barTop: number;
  barHeight: number;
  lowTop: number;
  today: boolean;
};

function titleCase(text: string): string {
  const t = String(text || "").toLowerCase();
  return t ? t[0].toUpperCase() + t.slice(1) : "";
}

/**
 * The 5-day board (tv-five-day): every day on one temperature scale. The
 * warmest high sits at y 133 and the coolest low at y 385 of each card's
 * 520 px plot; highs are labelled 70 px above the bar, lows 14 px below.
 */
export function fiveDayColumns(
  days: Row[],
  { top = 133, span = 252 }: { top?: number; span?: number } = {},
): DayColumn[] {
  const rows = (Array.isArray(days) ? days : []).slice(0, 5);
  const highs = rows.map((d) => num(d?.high)).filter((n): n is number => n != null);
  const lows = rows.map((d) => num(d?.low)).filter((n): n is number => n != null);
  const max = highs.length ? Math.max(...highs) : 0;
  const min = lows.length ? Math.min(...lows) : 0;
  const k = max > min ? span / (max - min) : 0;
  return rows.map((day, index) => {
    const hi = num(day?.high) ?? max;
    const lo = num(day?.low) ?? hi;
    const barTop = Math.round(top + (max - hi) * k);
    const barHeight = Math.max(8, Math.round((hi - lo) * k));
    const precip = num(day?.precip);
    return {
      name:
        index === 0
          ? "Today"
          : titleCase(day?.weekday || String(day?.weekday_name || "").slice(0, 3)),
      rain: precip == null ? "" : `${Math.round(precip)}% rain`,
      high: degrees(day?.high),
      low: degrees(day?.low),
      highTop: barTop - 70,
      barTop,
      barHeight,
      lowTop: barTop + barHeight + 14,
      today: index === 0,
    };
  });
}

/** Phone 5-day range bars, as percentages of the row's track. */
export function rangeBars(days: Row[]): Array<{ left: number; width: number }> {
  const rows = (Array.isArray(days) ? days : []).slice(0, 5);
  const highs = rows.map((d) => num(d?.high)).filter((n): n is number => n != null);
  const lows = rows.map((d) => num(d?.low)).filter((n): n is number => n != null);
  const max = highs.length ? Math.max(...highs) : 0;
  const min = lows.length ? Math.min(...lows) : 0;
  const span = max - min || 1;
  return rows.map((day) => {
    const hi = num(day?.high) ?? max;
    const lo = num(day?.low) ?? hi;
    return {
      left: Math.round(((lo - min) / span) * 1000) / 10,
      width: Math.max(4, Math.round(((hi - lo) / span) * 1000) / 10),
    };
  });
}

export function firstSentence(text: unknown): string {
  const t = String(text || "").trim();
  const match = t.match(/^.*?[.!?](?=\s|$)/);
  return match ? match[0] : t;
}

const COMPASS = [
  "N",
  "NNE",
  "NE",
  "ENE",
  "E",
  "ESE",
  "SE",
  "SSE",
  "S",
  "SSW",
  "SW",
  "WSW",
  "W",
  "WNW",
  "NW",
  "NNW",
];

/** Compass point → degrees clockwise from north (NW → 315). */
export function compassDegrees(dir: unknown): number | null {
  const i = COMPASS.indexOf(
    String(dir || "")
      .toUpperCase()
      .trim(),
  );
  return i < 0 ? null : i * 22.5;
}

export function pressureNote(trend: unknown, short = false): string {
  const t = String(trend || "").toLowerCase();
  if (t === "rising") return short ? "↑ rising" : "↑ rising — fair weather holding";
  if (t === "falling") return short ? "↓ falling" : "↓ falling — change on the way";
  if (t === "steady") return short ? "→ steady" : "→ steady — little change";
  return "";
}

export function visibilityNote(miles: unknown, short = false): string {
  const v = num(miles);
  if (v == null) return "";
  if (v >= 10) return short ? "clear" : "clear to the horizon";
  if (v >= 5) return short ? "light haze" : "a little haze";
  if (v >= 1) return "hazy";
  return "fog";
}

/** The daylight arc: M10 130 Q210 -50 410 130, so x = 10 + 400t. */
export function sunOnArc(fraction: number): { x: number; y: number } {
  const t = Math.max(0, Math.min(1, fraction));
  return { x: Math.round(10 + 400 * t), y: Math.round(130 - 360 * t + 360 * t * t) };
}

export type Daylight = {
  rise: string;
  set: string;
  fraction: number;
  note: string;
  shortNote: string;
};

export function daylight(
  sunrise: unknown,
  sunset: unknown,
  now: Date = new Date(),
): Daylight | null {
  const start = minutesOfDay(sunrise);
  const end = minutesOfDay(sunset);
  if (start == null || end == null || end <= start) return null;
  const minute = now.getHours() * 60 + now.getMinutes();
  const fraction = (minute - start) / (end - start);
  const rise = clockLabel(sunrise);
  const set = clockLabel(sunset);
  let note: string;
  let shortNote: string;
  if (minute < start) {
    note = `Sunrise in ${start - minute} minutes`;
    shortNote = `sunrise in ${start - minute} min`;
  } else if (minute >= end) {
    note = `The sun set at ${set}`;
    shortNote = `sun set at ${set.replace(/ [AP]M$/, "")}`;
  } else {
    const left = end - minute;
    note = `${left} minute${left === 1 ? "" : "s"} of sun left`;
    shortNote = `${left} min of sun left`;
  }
  return { rise, set, fraction: Math.max(0, Math.min(1, fraction)), note, shortNote };
}

const MONTHS = [
  "JANUARY",
  "FEBRUARY",
  "MARCH",
  "APRIL",
  "MAY",
  "JUNE",
  "JULY",
  "AUGUST",
  "SEPTEMBER",
  "OCTOBER",
  "NOVEMBER",
  "DECEMBER",
];

/** "2026-11-20" → "NOVEMBER 20". */
export function almanacDate(isoDate: unknown): string {
  const m = String(isoDate || "").match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (!m) return "";
  return `${MONTHS[Number(m[2]) - 1]} ${Number(m[3])}`;
}

/** 589 → "9 h 49 m". */
export function dayLength(minutes: unknown): string {
  const n = num(minutes);
  if (n == null) return "";
  return `${Math.floor(n / 60)} h ${Math.round(n % 60)} m`;
}

/** -120 → "2 minutes less than yesterday". */
export function dayLengthDelta(seconds: unknown): string {
  const n = num(seconds);
  if (n == null || n === 0) return "";
  const abs = Math.abs(n);
  const word = n < 0 ? "less" : "more";
  if (abs < 60) return `${Math.round(abs)} seconds ${word} than yesterday`;
  const minutes = Math.round(abs / 60);
  return `${minutes} minute${minutes === 1 ? "" : "s"} ${word} than yesterday`;
}

const SYNODIC = 29.53;

/** "New moon in 4 days" / "Full moon in 3 days" from the moon's age. */
export function nextMoon(ageDays: unknown): string {
  const age = num(ageDays);
  if (age == null) return "";
  const toFull = SYNODIC / 2 - age;
  if (toFull > 0.5) {
    const d = Math.round(toFull);
    return `Full moon in ${d} day${d === 1 ? "" : "s"}`;
  }
  if (toFull > -0.5) return "Full moon tonight";
  const toNew = Math.round(SYNODIC - age);
  if (toNew <= 0) return "New moon tonight";
  return `New moon in ${toNew} day${toNew === 1 ? "" : "s"}`;
}

/**
 * The almanac moon is a lit disc with a shadow disc over it. The shadow slides
 * off as the moon fills: 90 px at a thin crescent (the board), clear at full.
 * Waxing moons are lit on the right, so the shadow sits to the left.
 */
export function moonShadowOffset(illumination: unknown, ageDays: unknown): number {
  const lit = Math.max(0, Math.min(100, num(illumination) ?? 0));
  const offset = Math.round(60 + lit * 2.6);
  const waxing = (num(ageDays) ?? 20) < SYNODIC / 2;
  return waxing ? -offset : offset;
}

/* ------------------------------------------------ segment boards (2026-12-04) */

export type SkyIcon = "sun" | "partly" | "cloud" | "rain" | "snow" | "moon";

/** WMO weather code (Open-Meteo) → the boards' small sky pictures. */
export function skyIcon(code: unknown, night = false): SkyIcon {
  const n = num(code);
  if (n == null) return night ? "moon" : "sun";
  if ((n >= 71 && n <= 77) || n === 85 || n === 86) return "snow";
  if (n >= 51) return "rain";
  if (n >= 3) return "cloud";
  if (n === 2) return night ? "moon" : "partly";
  return night ? "moon" : "sun";
}

export type DayPart = {
  key: string;
  name: string;
  temp: number | null;
  sky: string;
  precip: number;
  icon: SkyIcon;
};

const PART_NAMES = { morning: "Morning", afternoon: "Afternoon", tonight: "Tonight" } as const;

function partOf(hour: number): keyof typeof PART_NAMES {
  if (hour >= 5 && hour < 12) return "morning";
  if (hour >= 12 && hour < 18) return "afternoon";
  return "tonight";
}

function mostCommon(values: string[]): string {
  const counts = new Map<string, number>();
  for (const v of values) if (v) counts.set(v, (counts.get(v) || 0) + 1);
  let best = "";
  let top = 0;
  for (const [v, c] of counts) {
    if (c > top) {
      best = v;
      top = c;
    }
  }
  return best;
}

/**
 * The day-ahead board (tv-overview): three cards, Morning / Afternoon / Tonight,
 * from the next 12 hours in order; when those hours cover fewer than three
 * parts, the next day's forecast fills the last card as "Tomorrow".
 */
export function dayParts(hours: Row[], days: Row[] = []): DayPart[] {
  const groups: Array<{ key: keyof typeof PART_NAMES; date: string; rows: Row[] }> = [];
  for (const row of hours || []) {
    const time = String(row?.time || "");
    const m = time.match(/^(\d{4}-\d{2}-\d{2})T(\d{2})/);
    if (!m) continue;
    const key = partOf(Number(m[2]));
    const last = groups[groups.length - 1];
    if (last && last.key === key) last.rows.push(row);
    else groups.push({ key, date: m[1], rows: [row] });
  }
  const parts: DayPart[] = groups.slice(0, 3).map((g, i) => {
    const temps = g.rows.map((r) => num(r.temp)).filter((t): t is number => t != null);
    const night = g.key === "tonight";
    const temp = temps.length ? (night ? Math.min(...temps) : Math.max(...temps)) : null;
    const codes = g.rows.map((r) => num(r.code)).filter((c): c is number => c != null);
    const worst = codes.length ? Math.max(...codes) : null;
    const repeat = groups.findIndex((other) => other.key === g.key) !== i;
    return {
      key: `${g.key}-${g.date}`,
      name: repeat && g.key === "morning" ? "Tomorrow morning" : PART_NAMES[g.key],
      temp,
      sky: mostCommon(g.rows.map((r) => String(r.sky || ""))),
      precip: Math.max(0, ...g.rows.map((r) => num(r.precip) ?? 0)),
      icon: skyIcon(worst, night),
    };
  });
  const tomorrow = (days || [])[1];
  if (parts.length < 3 && tomorrow) {
    parts.push({
      key: `tomorrow-${tomorrow.date}`,
      name: "Tomorrow",
      temp: num(tomorrow.high),
      sky: String(tomorrow.sky || ""),
      precip: num(tomorrow.precip) ?? 0,
      icon: skyIcon(tomorrow.code),
    });
  }
  return parts;
}

export type AlertKind = "warning" | "watch" | "advisory" | "statement" | "alert";

export function alertKind(alert: Row): AlertKind {
  const event = String(alert?.event || "").toLowerCase();
  if (alert?.is_warning || /\bwarning\b/.test(event)) return "warning";
  if (/\bwatch\b/.test(event)) return "watch";
  if (/\badvisory\b/.test(event)) return "advisory";
  if (/\bstatement\b/.test(event)) return "statement";
  return "alert";
}

const COUNT_WORDS = [
  "no",
  "one",
  "two",
  "three",
  "four",
  "five",
  "six",
  "seven",
  "eight",
  "nine",
  "ten",
];

export function countWord(n: number): string {
  return COUNT_WORDS[n] ?? String(n);
}

function counted(n: number, singular: string, plural = `${singular}s`): string {
  return `${countWord(n)} ${n === 1 ? singular : plural}`;
}

/** "One warning and two advisories for your area." */
export function alertsHeadline(items: Row[]): string {
  const order: AlertKind[] = ["warning", "watch", "advisory", "statement", "alert"];
  const plural: Record<AlertKind, string> = {
    warning: "warnings",
    watch: "watches",
    advisory: "advisories",
    statement: "statements",
    alert: "alerts",
  };
  const counts = new Map<AlertKind, number>();
  for (const item of items || [])
    counts.set(alertKind(item), (counts.get(alertKind(item)) || 0) + 1);
  const parts = order
    .filter((k) => counts.get(k))
    .map((k) => counted(counts.get(k)!, k, plural[k]));
  if (!parts.length) return "";
  const list =
    parts.length === 1
      ? parts[0]
      : `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}`;
  return `${list.charAt(0).toUpperCase()}${list.slice(1)} for your area.`;
}

/**
 * The first one or two sentences of an alert, for the board. NWS text comes as
 * "* WHAT...", "* WHERE..." sections; the WHAT section leads, without its label.
 */
export function alertSummary(alert: Row, sentences = 2): string {
  const raw = String(alert?.description || alert?.headline || "");
  const what = raw.match(/\*?\s*WHAT\.{3}([\s\S]*?)(?=\n\s*\*|\n\n|$)/);
  const text = (what ? what[1] : raw)
    .replace(/\*\s*[A-Z][A-Z ]+\.{3}\s*/g, "")
    .replace(/\s+/g, " ")
    .trim();
  const found = text.split(/(?<=[^.][.!?])\s+/).filter(Boolean);
  return found.slice(0, sentences).join(" ").trim();
}

export type MapChip = {
  name: string;
  temp: number | null;
  icon: SkyIcon;
  x: number;
  y: number;
  home: boolean;
};

/** The regional board's map: the area the chips sit in (stage px). */
export const REGION_BOX = {
  left: 200,
  right: 1300,
  top: 400,
  bottom: 780,
  homeX: 745,
  homeY: 630,
} as const;
const CHIP_W = 250;
const CHIP_H = 58;

/**
 * Place the regional cities around home on the tv-regional map: an
 * equirectangular projection centred on home, scaled so the farthest city sits
 * inside REGION_BOX, then chips nudged apart so none overlap.
 */
export function regionalChips(
  cities: Row[],
  home: {
    latitude: unknown;
    longitude: unknown;
    name: string;
    temp: unknown;
    code: unknown;
    night?: boolean;
  },
  limit = 4,
): MapChip[] {
  const lat0 = num(home.latitude);
  const lon0 = num(home.longitude);
  const placed = (cities || [])
    .filter((c) => num(c.latitude) != null && num(c.longitude) != null)
    .slice(0, limit);
  const chips: MapChip[] = [
    {
      name: home.name,
      temp: num(home.temp),
      icon: skyIcon(home.code, home.night),
      x: REGION_BOX.homeX - CHIP_W / 2,
      y: REGION_BOX.homeY - CHIP_H / 2,
      home: true,
    },
  ];
  if (lat0 == null || lon0 == null) return chips;
  const cos = Math.cos((lat0 * Math.PI) / 180);
  const offsets = placed.map((c) => ({
    c,
    dx: (Number(c.longitude) - lon0) * cos,
    dy: -(Number(c.latitude) - lat0),
  }));
  const spanX =
    Math.max(REGION_BOX.homeX - REGION_BOX.left, REGION_BOX.right - REGION_BOX.homeX) - CHIP_W / 2;
  const spanY =
    Math.max(REGION_BOX.homeY - REGION_BOX.top, REGION_BOX.bottom - REGION_BOX.homeY) - CHIP_H / 2;
  const maxX = Math.max(1e-6, ...offsets.map((o) => Math.abs(o.dx)));
  const maxY = Math.max(1e-6, ...offsets.map((o) => Math.abs(o.dy)));
  const scale = Math.min(spanX / maxX, spanY / maxY);
  const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));
  for (const { c, dx, dy } of offsets) {
    let x = clamp(
      REGION_BOX.homeX + dx * scale - CHIP_W / 2,
      REGION_BOX.left - CHIP_W / 2,
      REGION_BOX.right - CHIP_W / 2,
    );
    let y = clamp(
      REGION_BOX.homeY + dy * scale - CHIP_H / 2,
      REGION_BOX.top - CHIP_H / 2,
      REGION_BOX.bottom - CHIP_H / 2,
    );
    for (let tries = 0; tries < 12; tries++) {
      const hit = chips.find(
        (o) => Math.abs(o.x - x) < CHIP_W + 12 && Math.abs(o.y - y) < CHIP_H + 12,
      );
      if (!hit) break;
      y = y <= hit.y ? hit.y - CHIP_H - 14 : hit.y + CHIP_H + 14;
      if (y < REGION_BOX.top - 60 || y > REGION_BOX.bottom) {
        y = clamp(y, REGION_BOX.top - 60, REGION_BOX.bottom);
        x += x < REGION_BOX.homeX ? -(CHIP_W / 2) : CHIP_W / 2;
      }
    }
    chips.push({
      name: String(c.name || ""),
      temp: num(c.temp),
      icon: skyIcon(c.code),
      x: Math.round(x),
      y: Math.round(y),
      home: false,
    });
  }
  return chips;
}

export type RegionalFacts = { warmest: string; coldest: string; wettest: string };

export function regionalFacts(
  chips: Array<{ name: string; temp: number | null; icon: SkyIcon; sky?: string }>,
): RegionalFacts {
  const withTemp = chips.filter((c) => c.temp != null);
  const warm = withTemp.reduce<(typeof withTemp)[number] | null>(
    (a, c) => (a == null || c.temp! > a.temp! ? c : a),
    null,
  );
  const cold = withTemp.reduce<(typeof withTemp)[number] | null>(
    (a, c) => (a == null || c.temp! < a.temp! ? c : a),
    null,
  );
  const wet = chips.find((c) => c.icon === "rain" || c.icon === "snow");
  return {
    warmest: warm ? `${warm.name} ${degrees(warm.temp)}` : "—",
    coldest: cold ? `${cold.name} ${degrees(cold.temp)}` : "—",
    wettest: wet ? `${wet.name} · ${wet.icon === "snow" ? "snow" : "rain"}` : "Dry everywhere",
  };
}

/** "LIVE · 2 min ago" while a webcam still is under an hour old, else its clock time. */
export function webcamAge(time: unknown, now: Date = new Date()): { live: boolean; label: string } {
  const text = String(time || "");
  const when = new Date(/Z|[+-]\d{2}:?\d{2}$/.test(text) || !text ? text : `${text}`);
  if (!text || Number.isNaN(when.getTime())) return { live: false, label: "" };
  const minutes = Math.max(0, Math.round((now.getTime() - when.getTime()) / 60_000));
  if (minutes < 60)
    return { live: true, label: `LIVE · ${minutes < 1 ? "just now" : `${minutes} min ago`}` };
  const h = when.getHours();
  return {
    live: false,
    label: `Updated ${h % 12 || 12}:${String(when.getMinutes()).padStart(2, "0")} ${h >= 12 ? "PM" : "AM"}`,
  };
}

/** Minutes of daylight at a latitude on a date (sunrise equation, −0.833° for refraction). */
export function daylightMinutes(latitude: number, date: Date): number {
  const start = Date.UTC(date.getFullYear(), 0, 0);
  const day = Math.floor(
    (Date.UTC(date.getFullYear(), date.getMonth(), date.getDate()) - start) / 86_400_000,
  );
  const decl = -23.44 * Math.cos(((2 * Math.PI) / 365) * (day + 10));
  const rad = Math.PI / 180;
  const cosH =
    (Math.sin(-0.833 * rad) - Math.sin(latitude * rad) * Math.sin(decl * rad)) /
    (Math.cos(latitude * rad) * Math.cos(decl * rad));
  if (cosH <= -1) return 24 * 60;
  if (cosH >= 1) return 0;
  return ((2 * Math.acos(cosH)) / rad / 15) * 60;
}

const SHORT_MONTHS = [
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

export function shortDate(date: Date): string {
  return `${SHORT_MONTHS[date.getMonth()]} ${date.getDate()}`;
}

function addDays(date: Date, n: number): Date {
  const d = new Date(date.getFullYear(), date.getMonth(), date.getDate());
  d.setDate(d.getDate() + n);
  return d;
}

/** The next solstice (Jun 21 / Dec 21) on or after today. */
export function nextSolstice(today: Date): Date {
  const y = today.getFullYear();
  const t = addDays(today, 0).getTime();
  for (const candidate of [new Date(y, 5, 21), new Date(y, 11, 21), new Date(y + 1, 5, 21)]) {
    if (candidate.getTime() >= t) return candidate;
  }
  return new Date(y + 1, 5, 21);
}

export type DaylightBar = {
  label: string;
  height: number;
  minutes: number;
  turn: boolean;
  today: boolean;
};

/**
 * tv-seasonal's "Hours of daylight, week by week": twelve weekly bars from
 * nine weeks back to two weeks ahead, 112–389 px tall across the range shown,
 * labels on bars 1, 4, 7, 10 and 12. The bar holding the next solstice is the
 * accent one; when the solstice is further off, today's bar is.
 */
export function daylightBars(latitude: number, today: Date): DaylightBar[] {
  const solstice = nextSolstice(today);
  const dates = Array.from({ length: 12 }, (_, i) => addDays(today, (i - 9) * 7));
  const minutes = dates.map((d) => daylightMinutes(latitude, d));
  const lo = Math.min(...minutes);
  const hi = Math.max(...minutes);
  const turnIndex = dates.findIndex((d) => {
    const diff = (solstice.getTime() - d.getTime()) / 86_400_000;
    return diff >= -3 && diff < 4;
  });
  const accent = turnIndex >= 0 ? turnIndex : 9;
  return dates.map((d, i) => ({
    label: [0, 3, 6, 9, 11].includes(i) ? shortDate(d) : "",
    minutes: minutes[i],
    height: Math.round(hi - lo < 1 ? 250 : 112 + ((minutes[i] - lo) / (hi - lo)) * 277),
    turn: i === accent,
    today: i === 9,
  }));
}

/** The seasonal headline and daylight note for a latitude and date. */
export function daylightStory(latitude: number, today: Date): { headline: string; note: string } {
  const solstice = nextSolstice(today);
  const south = latitude < 0;
  const shortest = (solstice.getMonth() === 11) !== south;
  const days = Math.round((solstice.getTime() - addDays(today, 0).getTime()) / 86_400_000);
  const weeks = Math.round(days / 7);
  const after =
    (daylightMinutes(latitude, addDays(solstice, 28)) -
      daylightMinutes(latitude, addDays(solstice, 14))) /
    14;
  const perDay = Math.max(1, Math.round(Math.abs(after)));
  const word = shortest ? "shrinking" : "growing";
  let headline: string;
  if (days <= 3) headline = `The ${shortest ? "shortest" : "longest"} day of the year is here.`;
  else if (weeks <= 8)
    headline = `The days stop ${word} in ${weeks <= 1 ? `${countWord(days)} days` : `${countWord(weeks)} weeks`}.`;
  else {
    const change = Math.abs(
      daylightMinutes(latitude, addDays(today, 1)) - daylightMinutes(latitude, today),
    );
    headline = `The days are getting ${shortest ? "shorter" : "longer"}, about ${Math.max(1, Math.round(change))} minutes a day.`;
  }
  const note = `The ${shortest ? "shortest" : "longest"} day is ${shortDate(solstice)}. From then, about ${countWord(perDay)} minute${perDay === 1 ? "" : "s"} ${shortest ? "more" : "less"} each day.`;
  return { headline, note };
}
