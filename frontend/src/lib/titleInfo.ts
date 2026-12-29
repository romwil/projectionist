/** Shapes a film or an episode for the player's Title details panel. */

import { airedLabel } from "./episodeNew";
import { languageBrowseMeta } from "./titleDetailMeta.js";
import { formatTitleReleaseBadge } from "./titleDetailExtras.js";
import {
  extractCastMembers,
  extractDirectors,
  formatRuntimeMinutes,
  formatTmdbScore,
  personInitials,
} from "./titleDetailNew";

export type TitleInfoPerson = { name: string; role: string; photo: string; initials: string };

export type TitleInfo = {
  story: string;
  /** Why the curator thinks it suits you, when there is a reason. */
  reason: string;
  facts: [string, string][];
  peopleHeading: string;
  people: TitleInfoPerson[];
};

const PEOPLE = 8;

const text = (value: unknown) => String(value ?? "").trim();

const list = (value: unknown) =>
  Array.isArray(value) ? value.map(text).filter(Boolean).join(", ") : "";

const names = (value: unknown) =>
  Array.isArray(value) ? list(value.map((person) => person?.name)) : "";

function filled(rows: [string, string][]): [string, string][] {
  return rows.filter(([, value]) => value);
}

export function filmInfo(detail: Record<string, any>): TitleInfo {
  const language = text(detail.original_language);
  return {
    story: text(detail.overview),
    reason: text(detail.reason?.sentence),
    facts: filled([
      [
        "Released",
        text(
          formatTitleReleaseBadge({
            releaseDate: detail.release_date,
            year: detail.year,
            mediaType: "movie",
          }) || detail.year,
        ),
      ],
      ["Director", names(extractDirectors({ ...detail, media_type: "movie" }))],
      ["Genre", list(detail.genres)],
      ["Runs", formatRuntimeMinutes(detail.runtime_minutes)],
      ["Rated", text(detail.content_rating)],
      ["Score", formatTmdbScore(detail.rating)],
      [
        "Language",
        language ? text(languageBrowseMeta(language)?.label) || language.toUpperCase() : "",
      ],
      ["Country", list(detail.countries)],
      ["Collection", text(detail.collection_name)],
    ]),
    peopleHeading: "Cast",
    people: extractCastMembers(detail, PEOPLE).map((member) => ({
      name: member.name,
      role: member.character,
      photo: member.profileUrl,
      initials: member.initials,
    })),
  };
}

export function episodeInfo(payload: Record<string, any>): TitleInfo {
  const episode = payload?.episode || {};
  const show = payload?.show || {};
  const guests = Array.isArray(payload?.guest_stars) ? payload.guest_stars : [];
  return {
    story: text(episode.summary),
    reason: "",
    facts: filled([
      ["Show", text(show.title)],
      ["Aired", text(airedLabel(episode.air_date ?? episode.aired_at, { long: true }))],
      ["Director", names(payload?.directors)],
      ["Writer", names(payload?.writers)],
      ["Genre", list(show.genres)],
      ["Runs", formatRuntimeMinutes(episode.runtime_minutes)],
    ]),
    peopleHeading: "Guest stars",
    people: guests
      .filter((person: any) => text(person?.name))
      .slice(0, PEOPLE)
      .map((person: any) => ({
        name: text(person.name),
        role: text(person.character),
        photo: text(person.profile_url),
        initials: personInitials(text(person.name)),
      })),
  };
}
