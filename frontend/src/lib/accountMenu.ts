/**
 * Account menu model (design/specs/app-shell.md): everything about you and the
 * server, behind the avatar. Pure functions so the role rules stay testable.
 */

import { ROUTES } from "./backNav.js";
import { buildShellNav } from "./primaryNav.js";
import type { JsParam } from "../api/types";

export type AccountMenuLink = {
  id: string;
  to: string;
  label: string;
  icon?: string;
  testId: string;
};

/** Help, Privacy, About: plain text rows. Youth gets Help only. */
export function accountMenuFooterLinks({ isYouth = false }: JsParam = {}): AccountMenuLink[] {
  const help = { id: "help", to: ROUTES.help, label: "Help", testId: "account-menu-help" };
  if (isYouth) return [help];
  return [
    help,
    { id: "privacy", to: ROUTES.privacy, label: "Privacy", testId: "account-menu-privacy" },
    { id: "about", to: ROUTES.about, label: "About Projectionist", testId: "account-menu-about" },
  ];
}

/**
 * Rows for the current viewer: Profile & settings, Admin (owner, after auth
 * settles), the footer links, and whether Sign out shows. Single-owner mode
 * with no login has nothing to sign out of.
 */
export function buildAccountMenu(opts: JsParam = {}) {
  const { account } = buildShellNav(opts);
  return {
    links: account.map((item) => ({
      id: item.id,
      to: item.to,
      label: item.label,
      icon: item.icon,
      testId: item.testId,
    })),
    footer: accountMenuFooterLinks(opts),
    showSignOut: Boolean(opts.multiUserEnabled),
  };
}

/** The role line under the name: Owner, Member or Guest. */
export function accountRoleLabel(role: unknown): string {
  const normalized = String(role || "").toLowerCase();
  if (normalized === "owner") return "Owner";
  if (normalized === "guest") return "Guest";
  return "Member";
}

/** One letter for the avatar when there is no picture. */
export function avatarInitial(name: unknown): string {
  const first = String(name || "").trim().charAt(0);
  return first ? first.toUpperCase() : "?";
}

/**
 * Arrow-key movement through menu items: Down and Up wrap, Home and End jump.
 * Returns the current index for any other key.
 */
export function nextMenuIndex(count: number, current: number, key: string): number {
  if (count <= 0) return -1;
  if (key === "Home") return 0;
  if (key === "End") return count - 1;
  if (key === "ArrowDown") return current < 0 ? 0 : (current + 1) % count;
  if (key === "ArrowUp") return current < 0 ? count - 1 : (current - 1 + count) % count;
  return current;
}
