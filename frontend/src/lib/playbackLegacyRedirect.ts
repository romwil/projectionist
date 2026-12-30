/** Old Household → Playback hashes, mapped to the sub-page that now owns them. */

const HASH_HOMES: Record<string, string> = {
  "before-the-film": "/admin/watching/before-the-film",
  preroll: "/admin/watching/before-the-film",
  copies: "/admin/watching/copies",
  "copies-ahead": "/admin/watching/copies",
  "copies-overnight": "/admin/watching/copies",
  "copies-budget": "/admin/watching/copies",
  playability: "/admin/watching/playability",
  "playability-report": "/admin/watching/playability",
  away: "/admin/system/network",
  "away-address": "/admin/system/network",
  proxy: "/admin/system/network",
  "play-through": "/admin/watching/how-it-plays#play-through-projectionist",
  "play-through-projectionist": "/admin/watching/how-it-plays#play-through-projectionist",
  playback: "/admin/watching/how-it-plays",
};

export function playbackLegacyDestination(hash = ""): string {
  const raw = String(hash || "").replace(/^#/, "").split("?")[0].split("&")[0].trim().toLowerCase();
  let id = raw;
  try {
    id = decodeURIComponent(raw);
  } catch {
    id = raw;
  }
  if (!id) return "/admin/watching/how-it-plays";
  return HASH_HOMES[id] || "/admin/watching/how-it-plays";
}
