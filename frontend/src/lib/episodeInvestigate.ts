import type {JsonObject, JsParam} from "../api/types";
/** Selection defaults and copy for Admin → Libraries Investigate (v1.36.0). */

/** Match projectionist.library.episode_investigate.ffmpeg.STILL_COUNT / vision.VISION_STILL_LIMIT. */
export const VISION_STILL_COUNT = 5;

const STILL_COUNT_WORDS: Record<string, any> = {
  1: "one",
  2: "two",
  3: "three",
  4: "four",
  5: "five",
  6: "six",
};

function stillCountWord(count = VISION_STILL_COUNT) {
  return STILL_COUNT_WORDS[count] || String(count);
}

export const STILLS_LEAVE_LAN =
  `When vision is on, ${stillCountWord(VISION_STILL_COUNT)} stills leave the LAN so the chat LLM can look at them.`;

/** Match projectionist.library.episode_investigate.ffmpeg.IDENTIFY_CLIP_SECONDS. */
export const IDENTIFY_CLIP_SECONDS = 12;

export const IDENTIFY_LEAVES_LAN =
  `When Identify is on, a ${IDENTIFY_CLIP_SECONDS}-second clip leaves the LAN so ACRCloud can listen. A miss does not rename files.`;

export const IDENTIFY_TEST_NO_RENAME = "This test does not rename files.";

export const VISION_CATALOG_TRUNCATED =
  "Vision only saw a truncated episode catalog — pick a season for long series so stills can vote on SxxExx.";

export function identifyTestRenamed(result: JsParam) {
  void result;
  return false;
}

export function identifyTestHonestyLine(result: JsParam) {
  void result;
  return IDENTIFY_TEST_NO_RENAME;
}

export const SCENE_NAMES_NOT_EVIDENCE =
  "Scene names and SxxEyy in the filename are a claim, not evidence.";

export const FFMPEG_MISSING =
  "This running container cannot find ffmpeg on PATH. The Projectionist image should include it — that is a bad image or PATH, not a host install. Set FFMPEG_PATH and FFPROBE_PATH only to override.";

export const UNREADABLE_MEDIA =
  "Sonarr's files are not visible inside this container after mapping configured TV/Sonarr roots and Plex library locations.";

/** Short legend above the Investigate review table. */
export const REVIEW_GUIDANCE_INTRO =
  "Filename SxxEyy is a claim. Fusion ranks rows from independent evidence only.";

export const REVIEW_GUIDANCE_CERTAIN =
  "Certain — two independent signals agree (runtime, OpenSubtitles hash, and/or vision episode). Safe default for Apply.";

export const REVIEW_GUIDANCE_LIKELY =
  "Likely — one strong signal (OpenSubtitles hash or confident vision). Starts selected unless it is runtime-only.";

export const REVIEW_GUIDANCE_UNCERTAIN =
  "Uncertain — not enough evidence. Stays off; expand Open stills and compare to TVmaze before checking Apply.";

export const REVIEW_GUIDANCE_APPLY =
  "Apply remaps the same show only. Deselect any row you do not trust.";

export const RUNTIME_ONLY_LIKELY_BANNER =
  "Runtime-only Likely — verify stills before Apply (docu series often share runtimes). These rows start unchecked.";

export const ALL_UNCERTAIN_NEXT_STEPS =
  "Next steps: confirm an OpenSubtitles API key, leave vision on with a chat LLM that accepts images, expand Open stills and compare to TVmaze, and do not Apply blindly.";

export const OPEN_STILLS_LABEL = "Open stills";

export const VISION_SERIES_ONLY_TIP =
  "Vision confirmed the show but not the episode — stills alone aren’t enough; try OpenSubtitles or manual stills vs TVmaze.";

export function isVisionSeriesOnly(row: JsParam) {
  if (!row) return false;
  const signals = row.signals && typeof row.signals === "object" ? row.signals : null;
  if (signals && typeof signals.vision_series_only === "boolean") {
    return signals.vision_series_only;
  }
  const vision = row.vision && typeof row.vision === "object" ? row.vision : null;
  if (!vision) return false;
  if (String(vision.scope || "").toLowerCase() !== "this_series") return false;
  return vision.season == null || vision.episode == null;
}

export function isRuntimeOnlyLikely(row: JsParam) {
  if (!row) return false;
  if (String(row.confidence || "").toLowerCase() !== "likely") return false;
  const signals = row.signals && typeof row.signals === "object" ? row.signals : null;
  if (signals && typeof signals.runtime_only === "boolean") {
    return signals.runtime_only;
  }
  if (signals) {
    const hasRuntime = Boolean(signals.runtime_key);
    const hasOshash = Boolean(signals.oshash_key);
    const hasVision = Boolean(signals.vision_key);
    if (hasRuntime && !hasOshash && !hasVision) return true;
  }
  const reasons = Array.isArray(row.reasons) ? row.reasons : [];
  if (!reasons.length) return false;
  const runtimeHit = reasons.some((item: JsParam) => /runtime matches/i.test(String(item)));
  const oshashHit = reasons.some((item: JsParam) => /OpenSubtitles/i.test(String(item)));
  const visionEpisode = reasons.some((item: JsParam) => /vision says this series/i.test(String(item)));
  return runtimeHit && !oshashHit && !visionEpisode;
}

export function hasRuntimeOnlyLikelyRows(rows: JsParam) {
  return (Array.isArray(rows) ? rows : []).some(isRuntimeOnlyLikely);
}

export function isAllUncertainBatch(rows: JsParam) {
  const list = Array.isArray(rows) ? rows : [];
  if (!list.length) return false;
  return list.every((row) => confidenceLabel(row.confidence) === "Uncertain");
}

export function rowHasReviewStills(row: JsParam) {
  return Boolean((row?.stills || []).length || (row?.reference_stills || []).length);
}

export function defaultRowSelected(row: JsParam) {
  if (!row) return false;
  if (row.same_show === false) return false;
  if (isRuntimeOnlyLikely(row)) return false;
  if (typeof row.selected_default === "boolean") return row.selected_default;
  const confidence = String(row.confidence || "").toLowerCase();
  return confidence === "certain" || confidence === "likely";
}

export function selectedFileIds(rows: JsParam, selected: JsParam) {
  return (rows || [])
    .filter((row: JsParam) => selected[row.id] && row.same_show !== false)
    .map((row: JsParam) => String(row.id));
}

export function selectionMap(rows: JsParam) {
  const next: JsParam = {};
  for (const row of rows || []) {
    next[row.id] = defaultRowSelected(row);
  }
  return next;
}

export function confidenceLabel(confidence: JsParam) {
  const key = String(confidence || "").toLowerCase();
  if (key === "certain") return "Certain";
  if (key === "likely") return "Likely";
  return "Uncertain";
}

export function applyButtonClass(selectedCount: JsParam) {
  return Number(selectedCount) > 0 ? "primary" : "ghost";
}

export function rowHasStills(row: JsParam) {
  return Boolean((row?.stills || []).length);
}

export function rowUnreadable(row: JsParam) {
  return String(row?.stills_error || "") === "unreadable_path";
}

export function rowHasIdentify(row: JsParam) {
  const identify = row?.identify;
  return Boolean(identify && identify.found);
}

export function rowHasVision(row: JsParam) {
  const vision = row?.vision;
  if (!vision || typeof vision !== "object") return false;
  return Boolean(vision.scope || vision.reason || vision.season != null);
}

/** Display label for a Sonarr show row in the Investigate picker. */
export function formatInvestigateShowLabel(show: JsParam) {
  if (!show) return "";
  const title = String(show.title || "").trim();
  if (!title) return "";
  return show.year ? `${title} (${show.year})` : title;
}

/**
 * Season options for Investigate: prefer Sonarr seasons that have files.
 * `null`/`undefined` = Sonarr has not answered yet → brief Plex season_count fallback.
 * `[]` = Sonarr answered with no file seasons → do not invent empty Plex seasons.
 */
export function investigateSeasonOptions(seasonsWithFiles: JsParam, plexSeasonCount: JsParam) {
  if (seasonsWithFiles == null) {
    const count = Number(plexSeasonCount) || 0;
    if (count <= 0) return [];
    const out: JsParam[] = [];
    for (let n = 1; n <= count; n += 1) out.push(n);
    return out;
  }
  const withFiles = (Array.isArray(seasonsWithFiles) ? seasonsWithFiles : [])
    .map((n) => Number(n))
    .filter((n) => Number.isFinite(n) && n >= 0);
  return [...new Set(withFiles)].sort((a, b) => a - b);
}

/**
 * Filter Investigate shows by title/year substring (case-insensitive).
 * Prefers title prefix matches, then caps the list for typeahead.
 */
export function filterInvestigateShows(shows: JsParam, query: string, { limit = 50 }: JsParam = {}) {
  const list = Array.isArray(shows) ? shows : [];
  const cap = Math.max(1, Number(limit) || 50);
  const q = String(query || "").trim().toLowerCase();
  if (!q) return list.slice(0, cap);

  const scored: JsParam[] = [];
  for (const item of list) {
    const title = String(item?.title || "").toLowerCase();
    const label = formatInvestigateShowLabel(item).toLowerCase();
    if (!title.includes(q) && !label.includes(q)) continue;
    const rank = title.startsWith(q) ? 0 : label.startsWith(q) ? 1 : 2;
    scored.push({ item, rank, title });
  }
  scored.sort((a, b) => (a as JsParam).rank - (b as JsParam).rank || (a as JsParam).title.localeCompare((b as JsParam).title));
  return scored.slice(0, cap).map((entry) => (entry as JsParam).item);
}

export function reviewEvidenceSummary(rows: JsParam, options: JsParam = {}) {
  const list = Array.isArray(rows) ? rows : [];
  if (!list.length) return "";
  const ffmpegReady = options.ffmpegReady !== false;
  const visionOn = Boolean(options.visionOn);
  const identifyConfigured = options.identifyConfigured !== false;
  const opensubtitlesConfigured = options.opensubtitlesConfigured !== false;
  const uncertain = list.filter((row) => confidenceLabel(row.confidence) === "Uncertain").length;
  const noStills = list.filter((row) => !rowHasStills(row)).length;
  const noIdentify = list.filter((row) => !rowHasIdentify(row)).length;
  const noVision = list.filter((row) => !rowHasVision(row)).length;
  const seriesOnly = list.filter(isVisionSeriesOnly).length;

  if (!ffmpegReady) {
    return (
      `${list.length} file${list.length === 1 ? "" : "s"} finished with no stills, no runtime probe, and no Identify clip because ffmpeg is missing from this container. ` +
      `Vision had nothing to send. Fusion is done — not still running. ` +
      `Set FFMPEG_PATH and FFPROBE_PATH only if you need a different binary.`
    );
  }

  const systematic = uncertain === list.length || noStills === list.length;
  if (!systematic) return "";

  const bits: JsParam[] = [];
  if (uncertain === list.length) {
    bits.push(`All ${list.length} rows are Uncertain.`);
  }
  if (noStills === list.length) {
    bits.push("No stills were extracted.");
  }
  if (list.length && list.every(rowUnreadable)) {
    bits.push(UNREADABLE_MEDIA);
  }
  if (!visionOn) {
    bits.push("Vision was off.");
  } else if (noVision === list.length) {
    bits.push("Vision had nothing to look at.");
  } else if (seriesOnly === list.length) {
    bits.push("Vision confirmed the show on every row but did not pick an episode.");
  }
  if (!opensubtitlesConfigured) {
    bits.push("OpenSubtitles is not configured (hash lane skipped).");
  }
  if (!identifyConfigured) {
    bits.push("Identify is not configured.");
  } else if (noIdentify === list.length) {
    bits.push("Identify did not return a match.");
  }
  bits.push("Fusion is done — not still running.");
  if (uncertain === list.length) {
    bits.push(ALL_UNCERTAIN_NEXT_STEPS);
  }
  return bits.join(" ");
}
