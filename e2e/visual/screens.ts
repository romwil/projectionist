/**
 * Every screen in the UI redo inventory (docs/roadmap/accepted/2026-11-30-ui-redo-foundations.md, Part 2).
 *
 * `name` is the file name under e2e/visual/baseline/<size>/<theme>/. Keep names stable:
 * renaming one drops its history. Routes with an id use the ids the shared API mocks know.
 */
export type Screen = {
  name: string;
  path: string;
  /** Leave the shell out of the auth mock (sign-in, join and setup render signed out). */
  signedOut?: boolean;
  /** Text the screen shows while it loads. The capture waits until it is gone. */
  loadingText?: string;
};

export const MEMBER_SCREENS: Screen[] = [
  { name: "explore", path: "/explore" },
  { name: "explore-section", path: "/explore/section/recently-added" },
  { name: "explore-tags", path: "/explore/tags" },
  { name: "tag", path: "/tag/Drama" },
  { name: "explore-related", path: "/explore/related" },
  { name: "search", path: "/search" },
  { name: "title-movie", path: "/title/movie/348" },
  { name: "title-episode", path: "/title/episode/plex-ep-1" },
  { name: "person", path: "/person/1" },
  { name: "library", path: "/library" },
  { name: "library-saved", path: "/library/saved" },
  { name: "library-shelf", path: "/library/shelves/1" },
  { name: "library-collection", path: "/library/collections/1" },
  { name: "watch", path: "/watch/plex-348" },
  { name: "live", path: "/live" },
  { name: "live-watch", path: "/live/watch" },
  { name: "remote", path: "/remote/visual-session" },
  { name: "chat", path: "/chat" },
  { name: "inbox", path: "/inbox" },
  { name: "whisper", path: "/whisper" },
  { name: "year-in-review", path: "/year-in-review/2025" },
  { name: "login", path: "/login", signedOut: true },
  { name: "join", path: "/join", signedOut: true },
  { name: "setup", path: "/setup", loadingText: "Profiling how this instance is reached" },
  { name: "help", path: "/help" },
  { name: "about", path: "/about" },
  { name: "privacy", path: "/privacy" },
  { name: "not-found", path: "/visual-baseline-not-found" },
];

export const SETTINGS_SCREENS: Screen[] = [
  "profile",
  "voice",
  "taste",
  "notifications",
  "watchlist",
  "lists",
  "privacy",
  "apple-tv",
  "rooms",
  "room-approvals",
].map((section) => ({ name: `settings-${section}`, path: `/settings/${section}` }));

export const ADMIN_SCREENS: Screen[] = [
  "overview",
  "connections",
  "libraries",
  "household",
  "playback",
  "access",
  "youth",
  "live-channels",
  "lobby",
  "holidays",
  "seerr",
  "tasks",
  "health",
  "taxonomy",
  "logs",
  "persona",
  "mail",
  "newsletters",
  "advanced",
].map((section) => ({ name: `admin-${section}`, path: `/admin/${section}` }));

export const SCREENS: Screen[] = [...MEMBER_SCREENS, ...SETTINGS_SCREENS, ...ADMIN_SCREENS];

export const THEMES = [
  { id: "lights-down", pref: "lights_down", colorScheme: "dark" },
  { id: "lights-up", pref: "lights_up", colorScheme: "light" },
] as const;
