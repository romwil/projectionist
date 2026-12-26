/** Subtitle search for the player. Kept out of client.ts so it loads with the player, not on every page. */
import { api } from "./client";
import type { SubtitleChoiceResponse, SubtitleSearchResponse } from "./types";

export async function searchLibraryItemSubtitles(ratingKey: string): Promise<SubtitleSearchResponse> {
  return api(`/library/items/${encodeURIComponent(ratingKey)}/subtitles/search`);
}

export async function chooseLibraryItemSubtitle(
  ratingKey: string,
  resultId: string,
): Promise<SubtitleChoiceResponse> {
  return api(`/library/items/${encodeURIComponent(ratingKey)}/subtitles/choose`, {
    method: "POST",
    body: JSON.stringify({ result_id: resultId }),
  });
}
