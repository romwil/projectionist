/** Admin destinations: seven areas, each with routed sub-pages. */

import { ROUTES } from "./backNav.js";
import type { JsParam } from "../api/types";

export type AdminSubPage = {
  id: string;
  to: string;
  label: string;
  subtitle?: string;
  badge?: string;
  /** Hide on a solo install (`multi_user_enabled=false`). */
  multiUserOnly?: boolean;
  /** Show on a solo install only when Seerr is on. */
  seerrOnly?: boolean;
};

export type AdminArea = {
  id: string;
  label: string;
  to: string;
  subtitle?: string;
  pages: AdminSubPage[];
};

export const ADMIN_AREAS: AdminArea[] = [
  {
    id: "home",
    label: "Home",
    to: "/admin/home",
    pages: [{ id: "home", to: "/admin/home", label: "Home" }],
  },
  {
    id: "watching",
    label: "Watching",
    to: "/admin/watching/how-it-plays",
    pages: [
      { id: "how-it-plays", to: "/admin/watching/how-it-plays", label: "How it plays" },
      { id: "before-the-film", to: "/admin/watching/before-the-film", label: "Before the film" },
      { id: "copies", to: "/admin/watching/copies", label: "Copies made ahead" },
      { id: "playability", to: "/admin/watching/playability", label: "Playability" },
    ],
  },
  {
    id: "library",
    label: "Library",
    to: "/admin/library/plex",
    pages: [
      { id: "plex", to: "/admin/library/plex", label: "Plex libraries & sync" },
      { id: "arrivals", to: "/admin/library/arrivals", label: "Arrivals" },
      { id: "fix-ups", to: "/admin/library/fix-ups", label: "Fix-ups" },
      { id: "requests", to: "/admin/library/requests", label: "Requests" },
      { id: "knowledge", to: "/admin/library/knowledge", label: "Collections & knowledge" },
      { id: "cleanup", to: "/admin/library/cleanup", label: "Clean-up" },
    ],
  },
  {
    id: "live",
    label: "Live & Lobby",
    to: "/admin/live/channels",
    subtitle: "On the wall — lobby kiosk & live TV. See Help → Living room.",
    pages: [
      { id: "channels", to: "/admin/live/channels", label: "Channels" },
      { id: "antenna", to: "/admin/live/antenna", label: "Antenna" },
      { id: "filler", to: "/admin/live/filler", label: "Filler & station IDs" },
      { id: "weather", to: "/admin/live/weather", label: "Weather Channel" },
      { id: "lobby", to: "/admin/live/lobby", label: "Lobby screen" },
      { id: "holidays", to: "/admin/live/holidays", label: "Holidays & seasons" },
    ],
  },
  {
    id: "people",
    label: "People",
    to: "/admin/people/members",
    pages: [
      { id: "members", to: "/admin/people/members", label: "Members", multiUserOnly: true },
      {
        id: "invites",
        to: "/admin/people/invites",
        label: "Invites & requests",
        multiUserOnly: true,
      },
      { id: "sign-in", to: "/admin/people/sign-in", label: "Sign-in" },
      { id: "youth", to: "/admin/people/youth", label: "Youth", multiUserOnly: true },
      { id: "curators", to: "/admin/people/curators", label: "Curators" },
      { id: "messages", to: "/admin/people/messages", label: "Messages", multiUserOnly: true },
    ],
  },
  {
    id: "letters",
    label: "Letters & alerts",
    to: "/admin/letters/email",
    pages: [
      { id: "email", to: "/admin/letters/email", label: "Email & push", multiUserOnly: true },
      {
        id: "owner-alerts",
        to: "/admin/letters/owner-alerts",
        label: "Owner alerts",
        multiUserOnly: true,
      },
      { id: "letters", to: "/admin/letters/letters", label: "Letters", multiUserOnly: true },
      { id: "year-in-review", to: "/admin/letters/year-in-review", label: "Year in review" },
    ],
  },
  {
    id: "system",
    label: "System",
    to: "/admin/system/connections",
    pages: [
      { id: "connections", to: "/admin/system/connections", label: "Connections" },
      { id: "health", to: "/admin/system/health", label: "Health", badge: "openIssues" },
      { id: "tasks", to: "/admin/system/tasks", label: "Tasks" },
      { id: "logs", to: "/admin/system/logs", label: "Logs" },
      { id: "network", to: "/admin/system/network", label: "Network" },
      {
        id: "advanced",
        to: "/admin/system/advanced",
        label: "Advanced",
        subtitle: "Integrations & keys",
      },
    ],
  },
];

/** Old `/admin/*` addresses and the new home each one redirects to. */
export const ADMIN_LEGACY_REDIRECTS: Record<string, string> = {
  "/admin": "/admin/home",
  "/admin/overview": "/admin/home",
  "/admin/playback": "/admin/watching/how-it-plays",
  "/admin/libraries": "/admin/library/plex",
  "/admin/sync": "/admin/library/plex",
  "/admin/seerr": "/admin/library/requests",
  "/admin/taxonomy": "/admin/library/knowledge",
  "/admin/live-channels": "/admin/live/channels",
  "/admin/live": "/admin/live/channels",
  "/admin/lobby": "/admin/live/lobby",
  "/admin/holidays": "/admin/live/holidays",
  "/admin/seasonal-shelves": "/admin/live/holidays",
  "/admin/live-channels/shelves": "/admin/live/holidays",
  "/admin/household": "/admin/people/members",
  "/admin/members": "/admin/people/members",
  "/admin/access": "/admin/people/invites",
  "/admin/youth": "/admin/people/youth",
  "/admin/persona": "/admin/people/curators",
  "/admin/messages": "/admin/people/messages",
  "/admin/mail": "/admin/letters/email",
  "/admin/newsletters": "/admin/letters/letters",
  "/admin/connections": "/admin/system/connections",
  "/admin/health": "/admin/system/health",
  "/admin/dashboard": "/admin/library/cleanup",
  "/admin/usage": "/admin/system/health?tab=usage",
  "/admin/issues": "/admin/library/fix-ups",
  "/admin/tasks": "/admin/system/tasks",
  "/admin/scheduled-tasks": "/admin/system/tasks",
  "/admin/logs": "/admin/system/logs",
  "/admin/advanced": "/admin/system/advanced",
};

/** Flattened rail used by existing drawer helpers. Headings are the seven areas. */
export const ADMIN_NAV = ADMIN_AREAS.flatMap((area) => [
  {
    kind: "heading" as const,
    id: `heading-${area.id}`,
    label: area.label,
    subtitle: area.subtitle,
  },
  ...area.pages.map((page) => ({
    to: page.to,
    id: page.id,
    label: page.label,
    subtitle: page.subtitle,
    badge: page.badge,
  })),
]);

function pageVisible(
  page: AdminSubPage,
  { multiUserEnabled = true, seerrEnabled = false }: JsParam = {},
) {
  if (page.multiUserOnly && multiUserEnabled === false) return false;
  if (page.seerrOnly && multiUserEnabled === false && !seerrEnabled) return false;
  return true;
}

export function resolveAdminAreas({
  multiUserEnabled = true,
  seerrEnabled = false,
}: JsParam = {}): AdminArea[] {
  return ADMIN_AREAS.map((area) => {
    const pages = area.pages.filter((page) =>
      pageVisible(page, { multiUserEnabled, seerrEnabled }),
    );
    const fallback = pages[0]?.to || area.to;
    return { ...area, to: fallback, pages };
  }).filter((area) => area.pages.length > 0);
}

type AdminNavHeading = {
  kind: "heading";
  id: string;
  label: string;
  subtitle?: string;
};

type AdminNavLinkItem = {
  kind?: undefined;
  to: string;
  id: string;
  label: string;
  subtitle?: string;
  badge?: string;
};

type AdminNavItem = AdminNavHeading | AdminNavLinkItem;

export function resolveAdminNav(opts: JsParam = {}): AdminNavItem[] {
  return resolveAdminAreas(opts).flatMap((area) => [
    {
      kind: "heading" as const,
      id: `heading-${area.id}`,
      label: area.label,
      subtitle: area.subtitle,
    },
    ...area.pages.map((page) => ({
      to: page.to,
      id: page.id,
      label: page.label,
      subtitle: page.subtitle,
      badge: page.badge,
    })),
  ]);
}

export function adminNavLinks(opts: JsParam = {}): AdminNavLinkItem[] {
  return resolveAdminNav(opts).filter((item): item is AdminNavLinkItem => item.kind !== "heading");
}

export function adminNavGroups(opts: JsParam = {}) {
  const groups: JsParam[] = [];
  let current: JsParam = null;
  for (const item of resolveAdminNav(opts)) {
    if (item.kind === "heading") {
      current = {
        id: item.id,
        label: item.label,
        subtitle: item.subtitle || null,
        hideHeading: false,
        links: [] as JsParam[],
      };
      groups.push(current);
      continue;
    }
    if (!current) continue;
    current.links.push(item);
  }
  return groups;
}

export function isAdminPath(pathname: JsParam) {
  const path = String(pathname || "");
  return path === ROUTES.admin || path.startsWith(`${ROUTES.admin}/`);
}

function pathOnly(pathname: string) {
  return (
    String(pathname || "")
      .split("?")[0]
      .split("#")[0]
      .replace(/\/+$/, "") || "/"
  );
}

/** Area and sub-page for a current Admin URL, including studio under Channels. */
export function adminMatch(pathname: string, opts: JsParam = {}) {
  const path = pathOnly(pathname);
  const areas = resolveAdminAreas(opts);
  let best: { area: AdminArea; page: AdminSubPage } | null = null;
  for (const area of areas) {
    for (const page of area.pages) {
      if (path === page.to || path.startsWith(`${page.to}/`)) {
        if (!best || page.to.length > best.page.to.length) {
          best = { area, page };
        }
      }
    }
  }
  if (best) return best;
  if (path === "/admin" || path === "/admin/home") {
    const home = areas.find((area) => area.id === "home");
    if (home) return { area: home, page: home.pages[0] };
  }
  return null;
}

export function buildAdminDrawerItems(opts: JsParam = {}) {
  return resolveAdminNav(opts).map((item) => {
    if (item.kind === "heading") {
      return {
        kind: "heading",
        id: `admin-${item.id}`,
        label: item.label,
        subtitle: item.subtitle || null,
        testId: `app-nav-admin-${item.id}`,
      };
    }
    return {
      id: `admin-${item.id}`,
      to: item.to,
      label: item.label,
      subtitle: item.subtitle || null,
      testId: `app-nav-admin-${item.id}`,
      kind: "admin",
      badge: item.badge || null,
    };
  });
}

export const SINGLE_USER_ADMIN_LINK_IDS = adminNavLinks({ multiUserEnabled: false }).map(
  (item) => item.id,
);

export const ADMIN_EXPERIENCE_SUBTITLE =
  "On the wall — lobby kiosk & live TV. See Help → Living room.";
