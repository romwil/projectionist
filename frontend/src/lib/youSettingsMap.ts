/** You-area homes for every member setting the server already stores.
 * AuthMeUpdatePayload and PlaybackPrefsPayload fields, plus /api/me controls. */

export type YouSettingHome =
  | { kind: "page"; page: string }
  | { kind: "moved"; to: string }
  | { kind: "internal"; reason: string };

export const YOU_PAGES = [
  "profile",
  "watching",
  "curator",
  "letters",
  "devices",
  "privacy",
] as const;

export type YouPageId = (typeof YOU_PAGES)[number];

export const YOU_SETTING_HOMES: Record<string, YouSettingHome> = {
  preferred_name: { kind: "page", page: "profile" },
  avatar: { kind: "page", page: "profile" },
  ui_theme: { kind: "page", page: "watching" },
  ui_font_size: { kind: "page", page: "watching" },
  default_page: { kind: "page", page: "watching" },
  weather_place: { kind: "page", page: "profile" },
  weather_lat: { kind: "page", page: "profile" },
  weather_lon: { kind: "page", page: "profile" },
  clear_weather_location: { kind: "page", page: "profile" },
  playback: { kind: "page", page: "watching" },
  "playback.subtitles_default": { kind: "page", page: "watching" },
  "playback.subtitle_language": { kind: "page", page: "watching" },
  "playback.subtitle_position": { kind: "page", page: "watching" },
  "playback.subtitle_size": { kind: "page", page: "watching" },
  "playback.subtitle_color": { kind: "page", page: "watching" },
  "playback.subtitle_background": { kind: "page", page: "watching" },
  "playback.audio_language": { kind: "page", page: "watching" },
  "playback.autoplay_next": { kind: "page", page: "watching" },
  "playback.autoplay_countdown_s": { kind: "page", page: "watching" },
  "playback.still_watching_after": { kind: "page", page: "watching" },
  "playback.default_quality": { kind: "page", page: "watching" },
  play_through_just_for_me: { kind: "page", page: "watching" },
  pause_when_backgrounded: { kind: "page", page: "watching" },
  play_black_frame: { kind: "page", page: "watching" },
  notification_email: { kind: "page", page: "letters" },
  notify_channel_inbox: { kind: "page", page: "letters" },
  notify_channel_email: { kind: "page", page: "letters" },
  notify_channel_apprise: { kind: "page", page: "letters" },
  apprise_urls: { kind: "page", page: "letters" },
  "notification-prefs": { kind: "page", page: "letters" },
  year_in_review_opt_in: { kind: "page", page: "letters" },
  newsletter_opt_in: { kind: "page", page: "letters" },
  nudge_opt_in: { kind: "page", page: "letters" },
  email_muted_kinds: { kind: "page", page: "letters" },
  curator_id: { kind: "page", page: "curator" },
  default_persona_id: { kind: "page", page: "curator" },
  taste: { kind: "page", page: "curator" },
  "memory.notes": { kind: "page", page: "curator" },
  voice: { kind: "page", page: "curator" },
  plex_link: { kind: "page", page: "devices" },
  password: { kind: "page", page: "devices" },
  sign_out_everywhere: { kind: "page", page: "devices" },
  devices: { kind: "page", page: "devices" },
  rooms: { kind: "page", page: "devices" },
  "sign-ins": { kind: "page", page: "devices" },
  owner_access: { kind: "page", page: "privacy" },
  taste_export: { kind: "page", page: "privacy" },
  data_erase: { kind: "page", page: "privacy" },
  data_export: { kind: "page", page: "privacy" },
  watchlist: { kind: "moved", to: "/library?tab=watchlist" },
  lists: { kind: "moved", to: "/library?tab=shelves" },
  room_approvals: { kind: "moved", to: "/inbox" },
  owner_push_manual_sends: { kind: "moved", to: "/admin/letters/email" },
  title_prefs: { kind: "page", page: "watching" },
  "push-key": { kind: "page", page: "letters" },
  "push-subscriptions": { kind: "page", page: "letters" },
};

export function youSettingKeys(): string[] {
  return Object.keys(YOU_SETTING_HOMES);
}
