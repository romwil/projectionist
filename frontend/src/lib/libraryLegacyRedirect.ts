/** Old Libraries hub hashes and the new Library sub-page each one opens. */

const HASH_HOMES: Record<string, string> = {
  sync: "/admin/library/plex",
  "library-sync": "/admin/library/plex",
  "sync-library": "/admin/library/plex",
  plex: "/admin/library/plex",
  "plex-library-mapping": "/admin/library/plex",
  arrivals: "/admin/library/arrivals",
  "library-arrivals": "/admin/library/arrivals",
  arr: "/admin/library/requests",
  "arr-jobs": "/admin/library/requests",
  radarr: "/admin/library/requests",
  sonarr: "/admin/library/requests",
  repair: "/admin/library/fix-ups",
  rematch: "/admin/library/fix-ups",
  "rematch-studio": "/admin/library/fix-ups",
  identify: "/admin/library/fix-ups",
  investigate: "/admin/library/fix-ups",
  "episode-investigate": "/admin/library/fix-ups",
  collections: "/admin/library/knowledge",
};

export function libraryLegacyDestination(hash: unknown): string {
  const value = String(hash || "")
    .replace(/^#/, "")
    .trim()
    .toLowerCase();
  if (!value) return "/admin/library/plex";
  if (HASH_HOMES[value]) return HASH_HOMES[value];
  if (value.includes("arrival")) return "/admin/library/arrivals";
  if (value.includes("radarr") || value.includes("sonarr") || value.includes("arr")) {
    return "/admin/library/requests";
  }
  if (
    value.includes("identify") ||
    value.includes("investigate") ||
    value.includes("repair") ||
    value.includes("rematch") ||
    value.includes("path")
  ) {
    return "/admin/library/fix-ups";
  }
  if (value.includes("collection")) return "/admin/library/knowledge";
  if (value.includes("plex") || value.includes("sync")) return "/admin/library/plex";
  return "/admin/library/plex";
}
