import type { TmdbData } from "../api/client";

export function tmdbDataLines(data: TmdbData): string[] {
  return data.kinds
    .filter((kind) => kind.count > 0)
    .map((kind) => `${kind.label}: ${kind.count.toLocaleString("en-US")}`);
}

/** TMDB allows its data to be kept for six months, so the oldest sets the last day. */
export function tmdbDataSummary(data: TmdbData): string {
  if (!tmdbDataLines(data).length) return "Nothing from TMDB is left.";
  if (!data.needs_owner)
    return "You agreed to delete this. What is left goes by itself, as your media server describes each title again.";
  const why = "Earlier versions kept this from TMDB, which allows six months.";
  if (!data.oldest) return why;
  const last = new Date(data.oldest * 1000);
  last.setMonth(last.getMonth() + 6);
  const day = last.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
  return `${why} The oldest has to go by ${day}.`;
}
