/**
 * Settings rail destinations — desktop rail + mobile drawer on `/settings/*`,
 * grouped as design/specs/settings-admin.md draws them: You · Lists · Devices ·
 * Privacy.
 */

export type SettingsNavLink = { to: string; id: string; label: string; end?: boolean };
export type SettingsNavGroup = { id: string; label: string; links: SettingsNavLink[] };

export const SETTINGS_NAV_GROUPS: SettingsNavGroup[] = [
  {
    id: "you",
    label: "You",
    links: [
      { to: "/settings/profile", id: "profile", label: "Profile" },
      { to: "/settings/playback", id: "playback", label: "Playback" },
      { to: "/settings/notifications", id: "notifications", label: "Notifications" },
      { to: "/settings/curator", id: "curator", label: "Your curator" },
      { to: "/settings/taste", id: "taste", label: "Taste" },
    ],
  },
  {
    id: "lists",
    label: "Lists",
    links: [
      { to: "/settings/watchlist", id: "watchlist", label: "Watchlist" },
      { to: "/settings/lists", id: "lists", label: "Lists" },
    ],
  },
  {
    id: "devices",
    label: "Devices",
    links: [
      { to: "/settings/apple-tv", id: "apple-tv", label: "Apple TV" },
      { to: "/settings/rooms", id: "rooms", label: "Rooms" },
      { to: "/settings/room-approvals", id: "room-approvals", label: "Room approvals" },
      { to: "/settings/voice", id: "voice", label: "Voice" },
    ],
  },
  {
    id: "privacy",
    label: "Privacy",
    links: [{ to: "/settings/privacy", id: "privacy", label: "Privacy & data" }],
  },
];

/** Every link, in rail order. */
export const SETTINGS_NAV: SettingsNavLink[] = SETTINGS_NAV_GROUPS.flatMap((group) => group.links);
