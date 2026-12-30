/**
 * Shared primary destinations and role gating for Projectionist chrome.
 *
 * One model feeds every surface (design/specs/app-shell.md):
 * - the top bar at 900px and wider: four labelled tabs (Explore, Live, Library,
 *   Search), the "Ask the curator" pill, the Inbox bell and the account menu;
 * - the phone bottom bar below 900px: the same four tabs plus "Ask";
 * - the account menu: Profile & settings, then Admin (owner only);
 * - the AppNav drawer on leaf pages (title, person, tag): every peer, labelled.
 *
 * Fields: `presentation` is "tab", "action" (the curator) or "utility" (the
 * bell). `placement: "account"` puts an item in the account menu, not the bar.
 *
 * BD-2: My Journey is not a primary peer. It is the badges section of
 * Settings → Profile; legacy `/my-journey` links redirect there.
 */

import { ROUTES } from "./backNav.js";
import type {LibraryItem, JsParam} from "../api/types";

export type PrimaryNavItem = {
  id: string;
  to: string;
  label: string;
  youthLabel?: string;
  /** Label on the phone bottom bar, where "Ask the curator" is too long. */
  shortLabel?: string;
  icon: string;
  testId: string;
  presentation?: "tab" | "action" | "utility";
  placement?: "bar" | "account";
  kind?: "inbox";
  requiresLiveChannels?: boolean;
  ownerOnly?: boolean;
};

/** Every primary destination, in bar order, then account-menu order. */
export const PRIMARY_NAV_ITEMS: PrimaryNavItem[] = [
  {
    id: "explore",
    to: ROUTES.explore,
    label: "Explore",
    youthLabel: "Browse",
    icon: "explore",
    testId: "topbar-explore-link",
    presentation: "tab",
  },
  {
    id: "live",
    to: ROUTES.live,
    label: "Live",
    icon: "live_tv",
    testId: "topbar-live-link",
    presentation: "tab",
    requiresLiveChannels: true,
  },
  {
    id: "library",
    to: ROUTES.library,
    label: "Library",
    icon: "movie",
    testId: "topbar-library-link",
    presentation: "tab",
  },
  {
    id: "search",
    to: ROUTES.search,
    label: "Search",
    icon: "search",
    testId: "topbar-search-link",
    presentation: "tab",
  },
  {
    id: "chat",
    to: ROUTES.chat,
    label: "Ask the curator",
    youthLabel: "Ask",
    shortLabel: "Ask",
    icon: "auto_awesome",
    testId: "topbar-ask-link",
    presentation: "action",
  },
  {
    id: "inbox",
    to: ROUTES.inbox,
    label: "Inbox",
    icon: "notifications",
    testId: "topbar-inbox-button",
    presentation: "utility",
    kind: "inbox",
  },
  {
    id: "settings",
    to: ROUTES.settings,
    label: "Profile & settings",
    icon: "settings",
    testId: "account-menu-settings",
    placement: "account",
  },
  {
    id: "admin",
    to: ROUTES.admin,
    label: "Admin",
    icon: "admin_panel_settings",
    testId: "account-menu-admin",
    placement: "account",
    ownerOnly: true,
  },
];

/**
 * Public peers painted on first load. They are route links, not session data.
 * Admin is omitted until auth settles: useAuthGate defaults isOwner=true.
 */
const PUBLIC_PRIMARY_IDS = ["explore", "library", "search", "chat", "inbox", "settings"];

/**
 * Which primary peers a role may see.
 * Youth / member / guest: no Admin.
 * Owner: full set, once auth has settled.
 *
 * A slow `/api/auth/me` must not hide Explore, Search, Ask and the other
 * public peers. Live is included when this install is ready (HTML stamp or
 * cache: Live on, and at least one station). Admin waits on auth so a member
 * never sees it while the session check is in flight.
 */
export function primaryNavVisibleIds(
  {
  role = "owner",
  isOwner = false,
  isYouth = false,
  multiUserEnabled = true,
  authReady = true,
  liveChannelsReady = false,
}: JsParam = {},
) {
  const ids = [...PUBLIC_PRIMARY_IDS];
  if (liveChannelsReady) {
    // Live sits after Explore: a living-room peer.
    ids.splice(ids.indexOf("explore") + 1, 0, "live");
  }
  if (!authReady) {
    return ids;
  }
  const normalized = String(role || "owner").toLowerCase();
  const showAdmin = isOwner || (!multiUserEnabled && normalized === "owner");
  if (showAdmin && !isYouth) {
    ids.push("admin");
  }
  return ids;
}

/**
 * Build ordered primary nav items for the current viewer.
 */
export function buildPrimaryNavItems(
  {
  role = "owner",
  isOwner = false,
  isYouth = false,
  multiUserEnabled = true,
  authReady = true,
  liveChannelsReady = false,
}: JsParam = {},
): PrimaryNavItem[] {
  const visible = new Set(
    primaryNavVisibleIds({
      role,
      isOwner,
      isYouth,
      multiUserEnabled,
      authReady,
      liveChannelsReady,
    }),
  );
  return PRIMARY_NAV_ITEMS.filter((item) => visible.has(item.id)).map((item) => {
    let label = item.label;
    let shortLabel = item.shortLabel;
    if (isYouth && item.youthLabel) {
      label = item.youthLabel;
      shortLabel = item.youthLabel;
    }
    return { ...item, label, shortLabel };
  });
}

/**
 * The shell's slots for the current viewer: tabs, the curator action, the
 * bell, and the account-menu rows. One call, so no surface can drift.
 */
export function buildShellNav(opts: JsParam = {}) {
  const items = buildPrimaryNavItems(opts);
  return {
    tabs: items.filter((item) => item.presentation === "tab" && item.placement !== "account"),
    action: items.find((item) => item.presentation === "action") || null,
    inbox: items.find((item) => item.kind === "inbox") || null,
    account: items.filter((item) => item.placement === "account"),
  };
}

/**
 * The same peers, shaped for the AppNav drawer on leaf pages: labelled links
 * with `app-nav-*` test ids. Role gating comes from `buildPrimaryNavItems`.
 */
export function buildPrimaryDrawerItems(opts: JsParam = {}) {
  return buildPrimaryNavItems(opts).map((item) => ({
    id: item.id,
    to: item.to,
    label: item.label,
    icon: item.icon,
    kind: "primary",
    testId: `app-nav-${item.id}`,
  }));
}

/**
 * Phone bottom bar (below 900px): the top bar's tabs, then "Ask". The bell
 * and the account menu live in the phone top bar, so this is at most five.
 */
export function buildPrimaryBottomNavItems(opts: JsParam = {}) {
  const { tabs, action } = buildShellNav(opts);
  return [...tabs, ...(action ? [action] : [])].slice(0, 5);
}

/**
 * UX-014: the bottom nav is chrome, not content — hide it over the player
 * (`/watch/*`, `/live/watch`) and while the on-screen keyboard covers it
 * on iOS (composer focused), rather than fighting either for space.
 */
export function shouldHidePrimaryBottomNav({
  pathname = "",
  composerFocused = false,
  isIos = false,
}: JsParam = {}) {
  const path = String(pathname || "");
  if (
    path.startsWith("/watch/") ||
    path === ROUTES.liveWatch ||
    path === "/year-in-review" ||
    path.startsWith("/year-in-review/")
  ) {
    return true;
  }
  if (isDoorPath(path)) return true;
  if (path === "/admin" || path.startsWith("/admin/")) return true;
  if (composerFocused && isIos) return true;
  return false;
}

/** UX-011: sign-in, join, and first-run setup are signed-out doors, never member chrome. */
const DOOR_PATHS = new Set(["/login", "/sign-in/code", "/link", "/join", "/setup"]);

export function isDoorPath(pathname: JsParam) {
  const path = String(pathname || "").replace(/\/+$/, "") || "/";
  return DOOR_PATHS.has(path) || path === "/invite" || path.startsWith("/invite/");
}

/** True when pathname is the chat workspace (including legacy `/`). */
export function isChatPath(pathname: JsParam) {
  const path = String(pathname || "");
  return path === ROUTES.chat || path === "/" || path === "";
}

/** Active match for a primary peer link. */
export function isPrimaryNavActive(item: LibraryItem | null | undefined, pathname: JsParam) {
  const path = String(pathname || "");
  if (item!.id === "chat") return isChatPath(path);
  if (item!.id === "explore") {
    return path === ROUTES.explore || path.startsWith(`${ROUTES.explore}/`);
  }
  if (item!.id === "live") {
    return (
      path === ROUTES.live ||
      path.startsWith(`${ROUTES.live}/`) ||
      path === "/remote" ||
      path.startsWith("/remote/") ||
      (path.startsWith("/rooms/") && path.endsWith("/remote"))
    );
  }
  if (item!.id === "library") {
    return path === ROUTES.library || path.startsWith(`${ROUTES.library}/`);
  }
  if (item!.id === "search") {
    return path === ROUTES.search || path.startsWith(`${ROUTES.search}?`);
  }
  if (item!.id === "inbox") return path === ROUTES.inbox;
  if (item!.id === "admin") return path === ROUTES.admin || path.startsWith(`${ROUTES.admin}/`);
  if (item!.id === "settings") {
    return path === ROUTES.settings || path.startsWith(`${ROUTES.settings}/`);
  }
  return path === item!.to || path.startsWith(`${item!.to}/`);
}
