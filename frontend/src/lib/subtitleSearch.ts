import type { SubtitleSearchResult } from "../api/types";
import { resolvePlaySubtitleTracks } from "./subtitleCues";

export type SubtitleResultGroup = { heading: string; rows: SubtitleSearchResult[] };

/** What the player knows about its "Find more subtitles…" search. */
export type SubtitleSearchState = {
  state: "idle" | "loading" | "ready" | "error";
  results: SubtitleSearchResult[];
  /** Why the list is empty, or what went wrong. */
  message: string;
  /** The result being fetched. */
  choosingId: string;
  /** The result last switched to, and the track it became. */
  chosenId: string;
  chosenTrack: number | string;
  /** What happened to the last choice, when it wasn't simply switched to. */
  choiceNote: string;
  choiceFailed: boolean;
};

export const SUBTITLE_SEARCH_IDLE: SubtitleSearchState = {
  state: "idle",
  results: [],
  message: "",
  choosingId: "",
  chosenId: "",
  chosenTrack: "",
  choiceNote: "",
  choiceFailed: false,
};

export const SUBTITLE_SEARCHING = "Searching by name. This can take a few seconds.";
export const SUBTITLE_SEARCH_FAILED =
  "Couldn’t search for subtitles right now. Try again in a moment.";
export const SUBTITLE_CHOICE_FAILED = "Couldn’t get that file. Try another one.";

/** Files matched to the video first, under their own heading. Server order is kept. */
export function groupSubtitleResults(
  results: readonly (SubtitleSearchResult | null)[] | null | undefined,
): SubtitleResultGroup[] {
  const rows = (results || []).filter((row): row is SubtitleSearchResult =>
    Boolean(row?.id && row.name?.trim()),
  );
  const matched = rows.filter((row) => row.hash_match);
  const others = rows.filter((row) => !row.hash_match);
  return [
    { heading: "Matched to your file", rows: matched },
    { heading: matched.length ? "Other files" : "Files found", rows: others },
  ].filter((group) => group.rows.length > 0);
}

/** "English", or "English · SDH" for the deaf and hard of hearing. */
export function subtitleResultNote(row: SubtitleSearchResult): string {
  return [row.language, row.hearing_impaired ? "SDH" : ""].filter(Boolean).join(" · ");
}

/**
 * The track list after a choice, and the track to switch to. A chosen file can
 * replace the one on screen at the same address, so `version` makes it load again.
 */
export function chosenSubtitleTracks(
  payload: { stream_id?: string; streams?: unknown[]; preferred_languages?: string[] },
  version: number,
) {
  const { tracks, burnInTracks } = resolvePlaySubtitleTracks({
    listedStreams: payload.streams,
    preferredLanguages: payload.preferred_languages,
  });
  const chosen =
    tracks.find((track) => payload.stream_id && track.id === payload.stream_id) || null;
  if (chosen) chosen.proxyUrl = `${chosen.proxyUrl}?v=${version}`;
  return { tracks, burnInTracks, chosen };
}

/** "The.Clockwork.Machine" in pieces, so a long name breaks after a dot and not inside a word. */
export function releaseNameParts(name: string): string[] {
  return name.match(/[^._-]+[._-]*|[._-]+/g) || [];
}
