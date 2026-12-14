/** Admin → Members helpers (design/boards/settings-admin/admin-members). */

type MemberLike = {
  role?: string;
  is_youth?: boolean;
  disabled?: boolean;
};

export function memberRoleLine(entry: MemberLike, youthRating?: string): string {
  if (entry.is_youth) return youthRating ? `Youth · up to ${youthRating}` : "Youth";
  return entry.role === "owner" ? "Owner" : "Member";
}

export function memberStatus(entry: MemberLike): { label: string; tone: "ok" | "warn" | "err" | "mut" } {
  if (entry.disabled) return { label: "Disabled", tone: "err" };
  if (entry.is_youth) return { label: "Youth-safe", tone: "mut" };
  return { label: "Active", tone: "ok" };
}

/** "Now", "2 h ago", "Yesterday", "Dec 2"; "—" when the member never signed in. */
export function formatLastSignIn(epochS: unknown, now: Date = new Date()): string {
  const value = Number(epochS);
  if (!Number.isFinite(value) || value <= 0) return "—";
  const at = new Date(value * 1000);
  const minutes = Math.floor((now.getTime() - at.getTime()) / 60000);
  if (minutes < 5) return "Now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24 && at.getDate() === now.getDate()) return `${hours} h ago`;
  const yesterday = new Date(now);
  yesterday.setDate(now.getDate() - 1);
  if (
    at.getFullYear() === yesterday.getFullYear() &&
    at.getMonth() === yesterday.getMonth() &&
    at.getDate() === yesterday.getDate()
  ) {
    return "Yesterday";
  }
  return at.toLocaleDateString([], { month: "short", day: "numeric" });
}
