import type {JsonObject, JsParam} from "../api/types";
/** Pure helpers for Projectionist's one subtitle model (Live + Play). */

export const SUBTITLE_PREPARING_NOTE =
  "Reading these subtitles from the video file. A large film can take a few minutes.";
export const SUBTITLE_FETCH_FAILED = "No usable captions for this track. Off stays Off.";
export const SUBTITLE_EMPTY_TRACKS = "No subtitle tracks are attached to this title in Plex.";
export const SUBTITLE_NO_TEXT_TRACKS = "No text captions we can draw. Off stays Off.";
export const SUBTITLE_DELAY_STEP_SEC = 0.1;
export const SUBTITLE_DELAY_MAX_SEC = 30;
export const SUBTITLE_DELAY_HOLD_DELAY_MS = 400;
export const SUBTITLE_DELAY_HOLD_INTERVAL_MS = 80;
export const SUBTITLE_DELAY_KEY_PREFIX = "projectionist.subtitle_delay.";
export const SUBTITLE_BURN_IN_NOTE = "Plex captions restart playback. Timing is overlay-only.";
export const SUBTITLE_ORIGIN_SLOP_MS = 1500;
export const LIVE_SUBTITLE_ELAPSED_MAX_SEC = 6 * 3600;

export type SubtitleSourceKind = "embedded" | "sidecar" | "opensubtitles" | "plex";

export const SUBTITLE_SOURCE_LABELS: Readonly<Record<SubtitleSourceKind, string>> = {
  embedded: "In the file",
  sidecar: "Next to the file",
  opensubtitles: "OpenSubtitles",
  plex: "Plex",
};

export function normalizeSubtitleSource(raw: unknown): SubtitleSourceKind | "" {
  const value = String(raw || "").trim().toLowerCase();
  if (!value) return "";
  if (value === "embedded" || value === "container" || value === "internal") return "embedded";
  if (value === "sidecar" || value === "local" || value === "external_file" || value === "file") {
    return "sidecar";
  }
  if (value === "opensubtitles" || value.includes("opensubtitles")) return "opensubtitles";
  if (value === "plex") return "plex";
  return "";
}

export function normalizeSubtitleFpsAdjusted(raw: unknown): number | null {
  if (raw == null || typeof raw === "boolean" || raw === "") return null;
  const parsed = Number(raw);
  if (!Number.isFinite(parsed) || parsed <= 0) return null;
  return parsed;
}

export function formatSubtitleFpsNote(raw: unknown): string {
  const fps = normalizeSubtitleFpsAdjusted(raw);
  if (fps == null) return "";
  const text = Number.isInteger(fps) ? String(fps) : String(Number(fps.toFixed(3)));
  return `Adjusted for ${text} fps`;
}

export type FormattedSubtitleSource = {
  primary: string;
  secondary: string;
  fpsNote: string;
  label: string;
  title: string;
};

/**
 * Plain-language right-column provenance label for a subtitle track.
 * embedded → "In the file", sidecar → "Next to the file", opensubtitles → "OpenSubtitles",
 * plex → "Plex". Adds "Matched to your file" when hash_match is true and an FPS note when
 * fps_adjusted is present.
 */
export function formatSubtitleSource(
  track:
    | {
        source?: unknown;
        hashMatch?: unknown;
        hash_match?: unknown;
        fpsAdjusted?: unknown;
        fps_adjusted?: unknown;
      }
    | null
    | undefined,
): FormattedSubtitleSource {
  const kind = normalizeSubtitleSource(track?.source);
  const primary = kind ? SUBTITLE_SOURCE_LABELS[kind] : "";
  const hashMatch = Boolean(track?.hashMatch ?? track?.hash_match);
  const secondary = hashMatch ? "Matched to your file" : "";
  const fpsNote = formatSubtitleFpsNote(track?.fpsAdjusted ?? track?.fps_adjusted);
  const parts = [primary, secondary].filter(Boolean);
  const label = parts.join(" · ");
  const titleParts = [...parts, fpsNote].filter(Boolean);
  return {
    primary,
    secondary,
    fpsNote,
    label,
    title: titleParts.join(" · "),
  };
}
export const IMAGE_SUBTITLE_FORMATS = new Set([
  "pgs",
  "pgssub",
  "pgs_subtitle",
  "hdmv_pgs",
  "hdmv_pgs_subtitle",
  "hdmv_text_subtitle",
  "vobsub",
  "dvd_subtitle",
  "dvdsub",
  "dvb_subtitle",
  "dvbsub",
  "xsub",
  "overlay",
]);
const BURN_IN_LANGUAGE_NAMES: Record<string, any> = {
  en: "English",
  eng: "English",
  es: "Spanish",
  spa: "Spanish",
  fr: "French",
  fra: "French",
  fre: "French",
  de: "German",
  ger: "German",
  deu: "German",
  ja: "Japanese",
  jpn: "Japanese",
  ko: "Korean",
  kor: "Korean",
  zh: "Chinese",
  chi: "Chinese",
  zho: "Chinese",
  pt: "Portuguese",
  por: "Portuguese",
  it: "Italian",
  ita: "Italian",
  ru: "Russian",
  rus: "Russian",
  ar: "Arabic",
  ara: "Arabic",
};

/** "00:01:02.500" | "01:02.500" | "1:02,5" → seconds (NaN when unparseable). */
export function parseCueTimestamp(raw: unknown) {
  const text = String(raw || "").trim().replace(",", ".");
  const parts = text.split(":");
  if (parts.length < 2 || parts.length > 3) return Number.NaN;
  const nums = parts.map((part) => Number(part));
  if (nums.some((n) => !Number.isFinite(n))) return Number.NaN;
  const [h, m, s] = parts.length === 3 ? nums : [0, nums[0], nums[1]];
  return h * 3600 + m * 60 + s;
}

const CUE_ENTITIES: Record<string, string> = {
  "&amp;": "&",
  "&lt;": "<",
  "&gt;": ">",
  "&quot;": '"',
  "&#39;": "'",
  "&apos;": "'",
  "&nbsp;": " ",
};

function decodeCueEntities(value: string): string {
  return value.replace(/&(?:amp|lt|gt|quot|#39|apos|nbsp);/gi, (m) => CUE_ENTITIES[m.toLowerCase()] ?? m);
}

function escapeCueText(value: string): string {
  return value.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

/** Formatting that carries meaning (italics often mark an off-screen speaker). */
const CUE_FORMAT_TAGS: Record<string, "i" | "b" | "u"> = {
  i: "i",
  em: "i",
  b: "b",
  strong: "b",
  u: "u",
};

/**
 * Normalize WebVTT/SRT/ASS cue text to safe cue markup: plain text with
 * ``&amp;``/``&lt;``/``&gt;`` escaped and only ``<i>``, ``<b>``, ``<u>`` kept.
 * ASS toggles (``{\i1}``) and escaped formatting tags from older proxies
 * (``&lt;i&gt;``) become real formatting; positioning, colours, voices and
 * timestamps are dropped. Render with {@link parseSubtitleCueSpans}; never as HTML.
 */
export function cleanCueText(raw: unknown) {
  const source = String(raw || "")
    .replace(/\r\n?/g, "\n")
    .replace(/\{\\([ibu])1\}/gi, (_m, tag) => `<${String(tag).toLowerCase()}>`)
    .replace(/\{\\([ibu])0\}/gi, (_m, tag) => `</${String(tag).toLowerCase()}>`)
    .replace(/\{\\[^}]*\}/g, "")
    .replace(/\\N/g, "\n")
    .replace(/&lt;(\/?)(i|b|u|em|strong)&gt;/gi, "<$1$2>");
  let out = "";
  const tokenRe = /<(\/?)([a-zA-Z][a-zA-Z0-9]*|\d[^>]*)[^>]*>/g;
  let last = 0;
  let match: RegExpExecArray | null;
  while ((match = tokenRe.exec(source)) !== null) {
    out += escapeCueText(decodeCueEntities(source.slice(last, match.index)));
    const tag = String(match[2] || "").toLowerCase();
    const mapped = CUE_FORMAT_TAGS[tag];
    if (mapped) out += `<${match[1] ? "/" : ""}${mapped}>`;
    else if (tag === "br") out += "\n";
    last = tokenRe.lastIndex;
  }
  out += escapeCueText(decodeCueEntities(source.slice(last)));
  return out
    .split("\n")
    .map((line) => line.trim())
    .filter((line) => line.replace(/<\/?[ibu]>/g, "").trim() !== "")
    .join("\n");
}

export type SubtitleCueSpan = {
  text: string;
  italic?: boolean;
  bold?: boolean;
  underline?: boolean;
  lineBreak?: boolean;
};

/**
 * Cue markup from {@link cleanCueText} as styled spans for React to render
 * (no innerHTML). Unbalanced tags are tolerated; formatting carries across
 * line breaks, as in multi-line italic cues.
 */
export function parseSubtitleCueSpans(markup: unknown): SubtitleCueSpan[] {
  const input = String(markup ?? "");
  const spans: SubtitleCueSpan[] = [];
  let italic = 0;
  let bold = 0;
  let underline = 0;
  const tokenRe = /<(\/?)([ibu])>|\n/g;
  let last = 0;
  const pushText = (chunk: string) => {
    const text = decodeCueEntities(chunk);
    if (!text) return;
    spans.push({ text, italic: italic > 0, bold: bold > 0, underline: underline > 0 });
  };
  let match: RegExpExecArray | null;
  while ((match = tokenRe.exec(input)) !== null) {
    pushText(input.slice(last, match.index));
    if (match[0] === "\n") {
      spans.push({ text: "", lineBreak: true });
    } else {
      const delta = match[1] ? -1 : 1;
      if (match[2] === "i") italic = Math.max(0, italic + delta);
      else if (match[2] === "b") bold = Math.max(0, bold + delta);
      else underline = Math.max(0, underline + delta);
    }
    last = tokenRe.lastIndex;
  }
  pushText(input.slice(last));
  return spans;
}

/** Plain text of cue markup (for copy, search and accessibility). */
export function cuePlainText(markup: unknown): string {
  return parseSubtitleCueSpans(markup)
    .map((span) => (span.lineBreak ? "\n" : span.text))
    .join("");
}

/**
 * Parse WebVTT (the proxy always returns WebVTT) into sorted cues.
 * @returns {{ start: number, end: number, text: string }[]}
 */
export function parseVtt(source: JsParam) {
  const lines = String(source || "").replace(/\r\n?/g, "\n").replace(/^\ufeff/, "").split("\n");
  const cues: JsParam[] = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.includes("-->")) {
      i += 1;
      continue;
    }
    const [startRaw, endRaw] = line.split("-->");
    const start = parseCueTimestamp(startRaw);
    const end = parseCueTimestamp(String(endRaw || "").trim().split(/\s+/)[0]);
    i += 1;
    const body: JsParam[] = [];
    while (i < lines.length && lines[i].trim() !== "") {
      body.push(lines[i]);
      i += 1;
    }
    const text = cleanCueText(body.join("\n"));
    if (Number.isFinite(start) && Number.isFinite(end) && end > start && text) {
      cues.push({ start, end, text });
    }
  }
  cues.sort((a, b) => (a as JsParam).start - (b as JsParam).start);
  return cues;
}

/**
 * Media seconds used to look up soft-subtitle cues.
 * Adds seek-origin (0-based Plex restart timeline) then applies sync delay:
 * positive delaySec = show cues later; negative = earlier.
 */
export function subtitleLookupTimeSec({ currentTimeSec, originMs = 0, delaySec = 0 }: JsParam = {}) {
  const media = Number(currentTimeSec);
  if (!Number.isFinite(media)) return Number.NaN;
  const originSec = Math.max(0, (Number(originMs) || 0) / 1000);
  const delay = Number(delaySec);
  const shift = Number.isFinite(delay) ? delay : 0;
  return Math.max(0, media) + originSec - shift;
}

/**
 * One presentation path only: Plex burn-in, soft DOM overlay, native TextTrack, or none.
 * Never overlay + burn-in. Soft tracks win over native — never stack systems.
 */
export function resolveSubtitlePresentation(
  {
  softTrackSelected = false,
  softTrackReady = false,
  nativeTrackIndex = -1,
  burnInSelected = false,
}: JsParam = {},
) {
  // Burn-in is in the picture. Never overlay on top of it.
  if (burnInSelected) {
    return {
      mode: "burn",
      showOverlay: false,
      enableNativeTrack: false,
      disableAllNative: true,
    };
  }
  if (softTrackSelected) {
    return {
      mode: softTrackReady ? "soft" : "soft-loading",
      showOverlay: Boolean(softTrackReady),
      enableNativeTrack: false,
      disableAllNative: true,
    };
  }
  if (typeof nativeTrackIndex === "number" && nativeTrackIndex >= 0) {
    return {
      mode: "native",
      showOverlay: false,
      enableNativeTrack: true,
      disableAllNative: false,
      nativeTrackIndex,
    };
  }
  return {
    mode: "off",
    showOverlay: false,
    enableNativeTrack: false,
    disableAllNative: true,
  };
}

/** Disable every TextTrack on a media element (burn-in / HLS WebVTT must not stack). */
export function silenceNativeTextTracks(video: JsParam) {
  const list = video?.textTracks;
  if (!list || typeof list.length !== "number") return 0;
  let n = 0;
  for (let i = 0; i < list.length; i += 1) {
    const track = list[i];
    if (!track) continue;
    if (track.mode !== "disabled") {
      track.mode = "disabled";
      n += 1;
    }
  }
  return n;
}

/**
 * Text of the active cue at ``timeSec``.
 * Overlapping cues: keep the latest-started line so SDH stacks do not paint
 * unreadably on top of each other (multi-system doubling is handled elsewhere).
 */
export function activeCueText(cues: JsParam, timeSec: JsParam) {
  if (!Array.isArray(cues) || !cues.length || !Number.isFinite(timeSec)) return "";
  let best = null;
  for (const cue of cues) {
    if (cue.start > timeSec) break;
    if (timeSec < cue.end) best = cue;
  }
  return best?.text || "";
}

export function clampSubtitleDelay(value: unknown) {
  const n = Number(value);
  if (!Number.isFinite(n)) return 0;
  const clamped = Math.max(
    -SUBTITLE_DELAY_MAX_SEC,
    Math.min(SUBTITLE_DELAY_MAX_SEC, Math.round(n * 10) / 10),
  );
  return clamped === 0 ? 0 : clamped;
}

export function formatSubtitleDelay(value: unknown) {
  const n = clampSubtitleDelay(value);
  if (n === 0) return "0.0 s";
  return `${n > 0 ? "+" : "−"}${Math.abs(n).toFixed(1)} s`;
}

export function stepSubtitleDelay(current: number, delta = SUBTITLE_DELAY_STEP_SEC) {
  return clampSubtitleDelay((Number(current) || 0) + (Number(delta) || 0));
}

type DelayStorageLike = Pick<Storage, "getItem" | "setItem" | "removeItem"> | null | undefined;

function defaultDelayStorage(): DelayStorageLike {
  try {
    return globalThis.localStorage;
  } catch {
    return null;
  }
}

/** Local storage key scoped per member and title rating key. */
export function subtitleDelayKey(memberId: unknown, ratingKey: unknown): string {
  const title = String(ratingKey ?? "").trim();
  if (!title) return "";
  const member = String(memberId ?? "").trim() || "device";
  return `${SUBTITLE_DELAY_KEY_PREFIX}${encodeURIComponent(member)}:${encodeURIComponent(title)}`;
}

/** Restore a remembered per-member, per-title subtitle timing offset (seconds). */
export function loadSubtitleDelay(
  memberId: unknown,
  ratingKey: unknown,
  storage: DelayStorageLike = defaultDelayStorage(),
): number {
  const key = subtitleDelayKey(memberId, ratingKey);
  if (!key) return 0;
  try {
    const raw = storage?.getItem?.(key);
    if (raw == null || raw === "") return 0;
    return clampSubtitleDelay(Number(raw));
  } catch {
    return 0;
  }
}

/** Persist a per-member, per-title subtitle timing offset; clears storage cleanly at 0. */
export function persistSubtitleDelay(
  memberId: unknown,
  ratingKey: unknown,
  value: unknown,
  storage: DelayStorageLike = defaultDelayStorage(),
): number {
  const next = clampSubtitleDelay(value);
  const key = subtitleDelayKey(memberId, ratingKey);
  if (!key) return next;
  try {
    if (next === 0) {
      storage?.removeItem?.(key);
    } else {
      storage?.setItem?.(key, next.toFixed(1));
    }
  } catch {
    // localStorage unavailable
  }
  return next;
}

type HoldRepeatTimers = {
  setTimer?: (fn: () => void, ms: number) => unknown;
  clearTimer?: (id: unknown) => void;
  setRepeat?: (fn: () => void, ms: number) => unknown;
  clearRepeat?: (id: unknown) => void;
};

/**
 * Hold-to-repeat timer controller for timing stepper buttons:
 * fires once immediately, waits `delayMs` (400 ms), then repeats every `intervalMs` (80 ms).
 */
export function createHoldRepeat({
  delayMs = SUBTITLE_DELAY_HOLD_DELAY_MS,
  intervalMs = SUBTITLE_DELAY_HOLD_INTERVAL_MS,
  onStep,
  setTimer = (fn, ms) => setTimeout(fn, ms),
  clearTimer = (id) => clearTimeout(id as ReturnType<typeof setTimeout>),
  setRepeat = (fn, ms) => setInterval(fn, ms),
  clearRepeat = (id) => clearInterval(id as ReturnType<typeof setInterval>),
}: { delayMs?: number; intervalMs?: number; onStep: () => void } & HoldRepeatTimers) {
  let delayTimer: unknown = null;
  let repeatTimer: unknown = null;
  let active = false;

  function stop() {
    if (delayTimer != null) {
      clearTimer(delayTimer);
      delayTimer = null;
    }
    if (repeatTimer != null) {
      clearRepeat(repeatTimer);
      repeatTimer = null;
    }
    active = false;
  }

  function start() {
    stop();
    active = true;
    onStep();
    delayTimer = setTimer(() => {
      delayTimer = null;
      if (!active) return;
      onStep();
      repeatTimer = setRepeat(() => {
        if (!active) return;
        onStep();
      }, intervalMs);
    }, delayMs);
  }

  return {
    start,
    stop,
    isActive: () => active,
  };
}

/** en ↔ eng, en-US → en. Empty values never match. */
export function subtitleLanguageMatches(language: JsParam, code: unknown) {
  const wanted = String(code || "")
    .trim()
    .toLowerCase()
    .split("-")[0];
  const have = String(language || "")
    .trim()
    .toLowerCase()
    .split("-")[0];
  if (!wanted || !have) return false;
  if (have === wanted) return true;
  if (have.length === 3 && wanted.length === 2 && have.startsWith(wanted)) return true;
  if (wanted.length === 3 && have.length === 2 && wanted.startsWith(have)) return true;
  return false;
}

/** True for Projectionist's cookie-authed VTT proxy — never plex:// or a PMS stream URL. */
export function isOurSubtitleProxyUrl(url: unknown) {
  return /^\/api\/library\/items\/[^/]+\/subtitles\/[^/]+\/file$/.test(String(url || "").trim());
}

/**
 * Normalize server rows (`plex_streams` on Live, `streams` on library items) into picker tracks.
 * Image-based / unreadable tracks are omitted — dead “can’t draw” chips are not a choice.
 */
export function normalizeSubtitleTracks(rows: JsParam) {
  const list = Array.isArray(rows) ? rows : [];
  return list
    .filter((row) => row && typeof row === "object")
    .map((row, index) => {
      const id = String(row.id ?? index);
      const proxyUrl = String(row.proxy_url || "");
      const image = isImageSubtitleStream(row);
      const renderable = row.renderable !== false && isOurSubtitleProxyUrl(proxyUrl) && !image;
      const source = normalizeSubtitleSource(row.source);
      const hashMatch = Boolean(row.hash_match ?? row.hashMatch);
      const fpsAdjusted = normalizeSubtitleFpsAdjusted(row.fps_adjusted ?? row.fpsAdjusted);
      return {
        index: `plex-${id}`,
        id,
        label: String(row.label || row.display_title || row.language || `Track ${index + 1}`),
        language: String(row.language_code || row.language || ""),
        proxyUrl: renderable ? proxyUrl : "",
        renderable,
        unavailableReason: renderable ? "" : String(row.unavailable_reason || ""),
        selected: Boolean(row.selected),
        forced: Boolean(row.forced),
        source,
        hashMatch,
        hash_match: hashMatch,
        fpsAdjusted,
        fps_adjusted: fpsAdjusted,
      };
    })
    .filter((track) => track.renderable);
}

export function isImageSubtitleStream(row: JsParam) {
  if (!row || typeof row !== "object") return false;
  if (row.image === true) return true;
  const fmt = String(row.format || row.codec || "").trim().toLowerCase();
  if (IMAGE_SUBTITLE_FORMATS.has(fmt)) return true;
  const label = `${row.display_title || ""} ${row.label || ""} ${row.title || ""}`.toLowerCase();
  return /\b(pgs|vobsub|dvd\s*sub|hdmv|overlay)\b/.test(label);
}

export function plexBurnInLanguageLabel(row: JsParam) {
  const language = String(row?.language || "").trim();
  if (language && !/^[a-z]{2,3}$/i.test(language)) return language;
  const code = String(row?.language_code || language || "")
    .trim()
    .toLowerCase()
    .split("-")[0];
  return BURN_IN_LANGUAGE_NAMES[code] || language || (code ? code.toUpperCase() : "Captions");
}

/** Last-resort chip: language name plus “from Plex”. Never “can’t draw”. */
export function plexBurnInChipLabel(row: JsParam) {
  return `${plexBurnInLanguageLabel(row)} (from Plex)`;
}

/**
 * Bitmap streams for languages that still have no drawable overlay text.
 * One chip per language; never auto-selected. Member must pick burn-in.
 */
export function plexBurnInFallbackTracks(streams: JsParam, overlayTracks: JsParam[] = []) {
  const overlayLangs = (overlayTracks || []).filter((track) => (track as JsParam)?.renderable !== false);
  const byLang = new Map();
  const list = Array.isArray(streams) ? streams : [];
  for (const row of list) {
    if (!isImageSubtitleStream(row)) continue;
    const language = String(row.language_code || row.language || "");
    if (language && preferredPickableSubtitle(overlayLangs, [language])) continue;
    const id = String(row.id ?? "");
    if (!id) continue;
    const langKey = String(language || id)
      .trim()
      .toLowerCase()
      .split("-")[0] || id;
    const source = normalizeSubtitleSource(row.source);
    const hashMatch = Boolean(row.hash_match ?? row.hashMatch);
    const fpsAdjusted = normalizeSubtitleFpsAdjusted(row.fps_adjusted ?? row.fpsAdjusted);
    const next = {
      index: `plex-burn-${id}`,
      id,
      label: plexBurnInChipLabel(row),
      language,
      proxyUrl: "",
      renderable: false,
      burnIn: true,
      forced: Boolean(row.forced),
      source,
      hashMatch,
      hash_match: hashMatch,
      fpsAdjusted,
      fps_adjusted: fpsAdjusted,
    };
    const existing = byLang.get(langKey);
    if (!existing || (existing.forced && !next.forced)) {
      byLang.set(langKey, next);
    }
  }
  return [...byLang.values()];
}

export function preferredPickableSubtitle(tracks: JsParam, preferredLanguages = ["en"]) {
  const pickable = (tracks || []).filter((track: JsParam) => track.renderable);
  const langs = (preferredLanguages || []).map((code) => String(code || "").trim()).filter(Boolean);
  const wanted = langs.length ? langs : ["en"];
  for (const code of wanted) {
    const hit = pickable.find((track: JsParam) => subtitleLanguageMatches(track.language, code) && !track.forced);
    if (hit) return hit;
  }
  for (const code of wanted) {
    const hit = pickable.find((track: JsParam) => subtitleLanguageMatches(track.language, code));
    if (hit) return hit;
  }
  return null;
}

/** True when the preferred language has no text track we can overlay. */
export function needsTextSubtitleFetch(tracks: JsParam, preferredLanguages = ["en"]) {
  return !preferredPickableSubtitle(tracks, preferredLanguages);
}

/**
 * Play CC list: hide undrawable rows; after a Plex text-track download, auto-select
 * the preferred language when that fetch was required.
 */
export function resolvePlaySubtitleTracks(
  {
  listedStreams = [],
  downloadedStreams = null,
  preferredLanguages = ["en"],
}: JsParam = {},
) {
  const listed = normalizeSubtitleTracks(listedStreams);
  const needsFetch = needsTextSubtitleFetch(listed, preferredLanguages);
  const source =
    needsFetch && Array.isArray(downloadedStreams)
      ? normalizeSubtitleTracks(downloadedStreams)
      : listed;
  const tracks = source.filter((track) => track.renderable);
  const auto = needsFetch ? preferredPickableSubtitle(tracks, preferredLanguages) : null;
  const burnInTracks = plexBurnInFallbackTracks(
    [...(Array.isArray(listedStreams) ? listedStreams : []), ...(Array.isArray(downloadedStreams) ? downloadedStreams : [])],
    tracks,
  );
  return {
    tracks,
    burnInTracks,
    needsFetch,
    autoSelectIndex: auto?.index ?? -1,
    empty: tracks.length === 0,
  };
}

/**
 * True / false when the title's language is known to match / differ from the
 * household language; null when either is unknown.
 */
export function titleLanguageIsHousehold(titleLanguage: unknown, householdLanguage: unknown) {
  const title = String(titleLanguage || "").trim();
  const household = String(householdLanguage || "").trim();
  if (!title || !household) return null;
  return subtitleLanguageMatches(title, household) || subtitleLanguageMatches(household, title);
}

/**
 * Play default: a title in another language starts with captions on; a title
 * in the household language stays off until the member turns captions on.
 * Unknown language keeps `resolvePlaySubtitleTracks`' auto-select-after-fetch rule.
 */
export function playCaptionsDefaultIndex(
  {
  resolved = null,
  titleLanguage = "",
  householdLanguage = "",
  preferredLanguages = ["en"],
}: JsParam = {},
) {
  const tracks = Array.isArray(resolved?.tracks) ? resolved.tracks : [];
  const household = titleLanguageIsHousehold(titleLanguage, householdLanguage || preferredLanguages?.[0]);
  if (household === true) return -1;
  if (household === false) return preferredPickableSubtitle(tracks, preferredLanguages)?.index ?? -1;
  return resolved?.autoSelectIndex ?? -1;
}

/**
 * Title page: the same drawable tracks Play's CC menu lists. A cached
 * household file is marked so the member can see it is already on the server.
 * Ask Plex stays available only when that file is not cached yet.
 */
export function titleSubtitlePanelState(payload: JsParam = null) {
  const streams = Array.isArray(payload?.streams) ? payload.streams : [];
  const preferred = Array.isArray(payload?.preferred_languages) && payload.preferred_languages.length
    ? payload.preferred_languages
    : ["en"];
  const resolved = resolvePlaySubtitleTracks({ listedStreams: streams, preferredLanguages: preferred });
  const cachedIds = new Set(
    streams
      .filter((row: JsParam) => row && (row.cached === true || String(row.id || "").startsWith("cached-")))
      .map((row: JsParam) => String(row.id)),
  );
  const tracks = resolved.tracks.map((track: JsParam) => {
    const onServer = cachedIds.has(String(track.id));
    const label = String(track.label || "");
    return {
      id: String(track.id || ""),
      label: onServer ? `${label} — on this server` : label,
      onServer,
    };
  });
  const hasCached = tracks.some((track) => track.onServer);
  const hasPreferred = Boolean(payload?.has_preferred) || hasCached;
  return {
    tracks,
    hasCached,
    showAsk: payload?.ok !== false && !hasPreferred,
  };
}

/**
 * Seconds into a Live airing: wall clock minus the program's scheduled start.
 * Live encodes are cut at the schedule offset, so this tracks the movie timeline.
 */
export function liveProgramClockSec(osd: JsParam, nowMs = Date.now()) {
  const program = osd?.nowProgram;
  const start = Number(program?.started_at ?? program?.start);
  if (!Number.isFinite(start)) return null;
  return Math.max(0, nowMs / 1000 - start);
}

/**
 * Extra ms to add to `video.currentTime` so file-relative cues match a mid-title
 * Live tune. Same rule as Library Play resume: shift only when the media timeline
 * is still near 0 while the program is already in progress. Missing or wild
 * elapsed (no tune offset, copyts already at the offset, >6h) → 0 (unshifted).
 */
export function liveSubtitleOriginMs({ currentTimeSec, programElapsedSec }: JsParam = {}) {
  const media = Number(currentTimeSec);
  if (!Number.isFinite(media) || media < 0) return 0;
  const elapsed = Number(programElapsedSec);
  if (!Number.isFinite(elapsed) || elapsed < 0 || elapsed > LIVE_SUBTITLE_ELAPSED_MAX_SEC) return 0;
  const mediaMs = Math.round(media * 1000);
  const committed = Math.round(elapsed * 1000);
  if (committed > SUBTITLE_ORIGIN_SLOP_MS && mediaMs + SUBTITLE_ORIGIN_SLOP_MS < committed) {
    return committed;
  }
  return 0;
}

/**
 * File-relative seconds for Live overlay lookup: tune offset + stream time when
 * the HLS timeline is 0-based; otherwise `currentTime` unshifted.
 */
export function liveSubtitleLookupSec({ currentTimeSec, programElapsedSec, delaySec = 0 }: JsParam = {}) {
  const media = Number(currentTimeSec);
  if (!Number.isFinite(media)) return Number.NaN;
  const originMs = liveSubtitleOriginMs({ currentTimeSec: media, programElapsedSec });
  return subtitleLookupTimeSec({
    currentTimeSec: Math.max(0, media),
    originMs,
    delaySec,
  });
}

/**
 * HLS recover/Rejoin remount resets `video.currentTime` to 0 without a new tune.
 * Caption lookup is join-offset + currentTime; leaving the join offset in place
 * jumps cues back to tune-in while the picture is at live edge.
 *
 * Re-base to the last known file position (not wall-clock). No snapshot → NaN
 * so the overlay omits rather than showing opening-title cues on a 0-based timeline.
 */
export function liveCaptionElapsedSecAfterRemount(lastFilePositionSec: unknown) {
  if (lastFilePositionSec == null || lastFilePositionSec === "") return Number.NaN;
  const last = Number(lastFilePositionSec);
  if (Number.isFinite(last) && last >= 0) return last;
  return Number.NaN;
}
