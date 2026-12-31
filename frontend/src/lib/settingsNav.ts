/**
 * You rail: six pages, then Lists & watchlist, Help, and Sign out below a hairline.
 * Phone shows this list under Profile. iPad and desktop keep the side rail.
 */

export type SettingsNavLink = { to: string; id: string; label: string; end?: boolean };
export type SettingsNavGroup = { id: string; label: string; links: SettingsNavLink[] };

export const SETTINGS_NAV_GROUPS: SettingsNavGroup[] = [
  {
    id: "you",
    label: "You",
    links: [
      { to: "/settings/profile", id: "profile", label: "Profile" },
      { to: "/settings/watching", id: "watching", label: "Watching" },
      { to: "/settings/curator", id: "curator", label: "Your curator" },
      { to: "/settings/letters", id: "letters", label: "Letters & alerts" },
      { to: "/settings/devices", id: "devices", label: "Sign-in & devices" },
      { to: "/settings/privacy", id: "privacy", label: "Privacy & data" },
    ],
  },
];

export const SETTINGS_FOOTER_LINKS: SettingsNavLink[] = [
  { to: "/library?tab=shelves", id: "lists", label: "Lists & watchlist" },
  { to: "/help", id: "help", label: "Help" },
];

/** Every page link, in rail order. */
export const SETTINGS_NAV: SettingsNavLink[] = SETTINGS_NAV_GROUPS.flatMap((group) => group.links);

/** Old Settings paths and where they land now. */
export const SETTINGS_REDIRECTS: Record<string, string> = {
  playback: "/settings/watching",
  taste: "/settings/curator",
  voice: "/settings/curator",
  notifications: "/settings/letters",
  "apple-tv": "/settings/devices",
  rooms: "/settings/devices",
  watchlist: "/library?tab=watchlist",
  lists: "/library?tab=shelves",
  "room-approvals": "/inbox",
};
