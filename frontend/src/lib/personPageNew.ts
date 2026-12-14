/** Person page (new look): pure helpers for tabs, facts, stats and the beyond grid. */
import type { JsParam } from "../api/types";
import { creditRoleBucket, groupPersonTitles } from "./personBrowse";

export const PERSON_ROLE_TABS = [
  { id: "all", label: "All" },
  { id: "cast", label: "Acting" },
  { id: "director", label: "Directing" },
  { id: "writer", label: "Writing" },
] as const;

export type PersonRoleId = (typeof PERSON_ROLE_TABS)[number]["id"];

export const BEYOND_PREVIEW = 8;

/** Tabs to show: All, plus each role that has at least one credit. */
export function personRoleTabs(titles: JsParam) {
  const list = Array.isArray(titles) ? titles : [];
  const present = new Set(list.map((item) => creditRoleBucket(item)));
  return PERSON_ROLE_TABS.filter((tab) => tab.id === "all" || present.has(tab.id));
}

/** One card per title for the active tab, with the credit that tab is about. */
export function personGridItems(titles: JsParam, role: string) {
  const list = Array.isArray(titles) ? titles : [];
  const scoped = role === "all" ? list : list.filter((item) => creditRoleBucket(item) === role);
  return groupPersonTitles(scoped);
}

/** "1999 · Tyler" for acting, "1999 · Director" for crew. */
export function personCardRole(item: JsParam) {
  const credits: string[] = Array.isArray(item?.credits) ? item.credits : [];
  const role = credits.slice(0, 2).join(" · ");
  return [item?.year, role].filter(Boolean).join(" · ");
}

function yearOf(value: unknown) {
  const match = /^(\d{4})/.exec(String(value || ""));
  return match ? match[1] : "";
}

/** "Born 1915, City · Died 1985 · Known for acting" */
export function personFacts(person: JsParam): string[] {
  const facts: string[] = [];
  const born = yearOf(person?.birthday);
  const place = String(person?.place_of_birth || "").trim();
  if (born || place) facts.push(["Born", [born, place].filter(Boolean).join(", ")].join(" "));
  const died = yearOf(person?.deathday);
  if (died) facts.push(`Died ${died}`);
  const dept = String(person?.known_for_department || "").trim();
  if (dept) facts.push(`Known for ${dept.toLowerCase()}`);
  return facts;
}

const DEPARTMENT_LABEL: Record<string, string> = {
  cast: "Actor",
  director: "Director",
  writer: "Writer",
};

/** Eyebrow: known-for department first, then the other departments they have credits in. */
export function personDepartments(person: JsParam): string {
  const titles = Array.isArray(person?.titles) ? person.titles : [];
  const counts = new Map<string, number>();
  for (const item of titles) {
    const bucket = creditRoleBucket(item);
    if (DEPARTMENT_LABEL[bucket]) counts.set(bucket, (counts.get(bucket) || 0) + 1);
  }
  const known = String(person?.known_for_department || "").toLowerCase();
  const knownBucket =
    known === "acting"
      ? "cast"
      : known === "directing"
        ? "director"
        : known === "writing"
          ? "writer"
          : "";
  const order = [...counts.keys()].sort((a, b) => {
    if (a === knownBucket) return -1;
    if (b === knownBucket) return 1;
    return (counts.get(b) || 0) - (counts.get(a) || 0);
  });
  if (!order.length && knownBucket) order.push(knownBucket);
  return order.map((bucket) => DEPARTMENT_LABEL[bucket]).join(" · ");
}

/** The three stats under the bio. The third is the second department, when there is one. */
export function personStats(person: JsParam) {
  const titles = Array.isArray(person?.titles) ? person.titles : [];
  const grouped = groupPersonTitles(titles);
  const stats = [
    {
      id: "library",
      value: Number(person?.in_library_count ?? grouped.length) || 0,
      label: "in your library",
    },
    {
      id: "watched",
      value:
        Number(person?.watched_count ?? grouped.filter((t: JsParam) => t?.watched).length) || 0,
      label: "you've watched",
    },
  ];
  const departments = personDepartments(person).split(" · ").filter(Boolean);
  const second = departments[1];
  if (second) {
    const bucket =
      Object.keys(DEPARTMENT_LABEL).find((key) => DEPARTMENT_LABEL[key] === second) || "";
    const value = groupPersonTitles(
      titles.filter((t: JsParam) => creditRoleBucket(t) === bucket),
    ).length;
    stats.push({ id: bucket, value, label: `as ${second.toLowerCase()}` });
  }
  return stats;
}

/** Unwatched library movies to pick from for "Play something of theirs". */
export function playableUnwatched(titles: JsParam) {
  return groupPersonTitles(titles).filter(
    (item: JsParam) => item?.media_type === "movie" && item?.rating_key && !item?.watched,
  );
}

export function pickRandom<T>(items: T[], random: () => number = Math.random): T | null {
  if (!items.length) return null;
  const idx = Math.min(items.length - 1, Math.floor(random() * items.length));
  return items[idx];
}

/** "[Name] made 38 more films that aren't in your collection" */
export function beyondHeadline(name: string, count: number) {
  const who = String(name || "").trim() || "They";
  const noun = count === 1 ? "title" : "titles";
  const verb = count === 1 ? "isn't" : "aren't";
  return `${who} made ${count} more ${noun} that ${verb} in your collection`;
}
