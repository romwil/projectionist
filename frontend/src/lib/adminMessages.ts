/** Admin → Household → Messages helpers (design/boards/settings-admin/admin-messages). */

import type { StatusTone } from "../components/kit/StatusPill";

export const MESSAGE_MAX_BODY = 280;
export const MESSAGE_DEFAULT_DAYS = 7;
export const MESSAGE_DAY_OPTIONS = [1, 3, 7, 14, 30] as const;
export const DRAFT_STORAGE_KEY = "projectionist.admin.messages.draft.v1";

export type MessageAudience = "everyone" | "adults" | "members";
export type MessageStatus = "live" | "expired" | "withdrawn";

export type HouseholdMember = {
  id: string;
  display_name: string;
  role?: string;
  is_youth?: boolean;
  disabled?: boolean;
};

export type MessageDraft = {
  body: string;
  audience: MessageAudience;
  memberIds: string[];
  banner: boolean;
  email: boolean;
  push: boolean;
  days: number;
};

export type MessageSummaryInput = {
  audience?: string;
  member_ids?: string[];
  banner?: boolean;
  email?: boolean;
  push?: boolean;
  expires_at?: number;
  withdrawn_at?: number | null;
  status?: string;
};

const VALID_AUDIENCES = new Set<MessageAudience>(["everyone", "adults", "members"]);

export function defaultDraft(): MessageDraft {
  return {
    body: "",
    audience: "everyone",
    memberIds: [],
    banner: true,
    email: false,
    push: false,
    days: MESSAGE_DEFAULT_DAYS,
  };
}

/** Active household members other than the sender, matching server recipient eligibility. */
export function eligibleMembers(
  members: HouseholdMember[],
  currentUserId: string | null | undefined,
): HouseholdMember[] {
  return members.filter((member) => {
    if (!member || !member.id) return false;
    if (member.disabled) return false;
    if (currentUserId && member.id === currentUserId) return false;
    return true;
  });
}

/**
 * Mirrors server `resolve_recipients`:
 * - Disabled members and the sender are never included.
 * - `everyone` and `adults` skip Youth members (they only receive notes sent by name).
 * - `members` includes only explicitly chosen active non-sender members (including Youth).
 */
export function resolveRecipientCount(
  members: HouseholdMember[],
  opts: {
    audience: MessageAudience;
    memberIds: string[];
    currentUserId?: string | null;
  },
): number {
  const pool = eligibleMembers(members, opts.currentUserId);
  if (opts.audience === "members") {
    const chosen = new Set(opts.memberIds);
    return pool.filter((member) => chosen.has(member.id)).length;
  }
  return pool.filter((member) => !member.is_youth).length;
}

export function sendButtonLabel(recipientCount: number, sending = false): string {
  if (sending) return "Sending…";
  if (recipientCount <= 0) return "Send";
  return recipientCount === 1 ? "Send to 1 person" : `Send to ${recipientCount} people`;
}

export function durationHint(days: number): string {
  const span = Math.max(1, Math.min(30, Math.round(days || MESSAGE_DEFAULT_DAYS)));
  const unit = span === 1 ? "1 day" : `${span} days`;
  return `Shows for ${unit}, or until you withdraw it`;
}

export function previewBodyText(body: string): string {
  const clean = body.replace(/\s+/g, " ").trim();
  return clean || "Your note appears here as you type.";
}

export function formatMessageDate(epochSeconds: number | null | undefined): string {
  if (typeof epochSeconds !== "number" || !Number.isFinite(epochSeconds) || epochSeconds <= 0) {
    return "";
  }
  const date = new Date(epochSeconds * 1000);
  if (Number.isNaN(date.getTime())) return "";
  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "numeric",
  }).format(date);
}

export function messageStatus(message: MessageSummaryInput, nowSeconds = Date.now() / 1000): MessageStatus {
  if (message.status === "withdrawn" || message.withdrawn_at) return "withdrawn";
  if (message.status === "expired") return "expired";
  if (typeof message.expires_at === "number" && message.expires_at <= nowSeconds) return "expired";
  return "live";
}

export function statusTone(status: MessageStatus): StatusTone {
  return status === "live" ? "ok" : "mut";
}

export function statusLabel(status: MessageStatus): string {
  if (status === "live") return "Live";
  if (status === "withdrawn") return "Withdrawn";
  return "Expired";
}

export function formatAudienceSummary(message: MessageSummaryInput): string {
  if (message.audience === "adults") return "Adults";
  if (message.audience === "members") {
    const count = Array.isArray(message.member_ids) ? message.member_ids.length : 0;
    if (count === 1) return "1 member";
    return count > 1 ? `${count} members` : "Chosen members";
  }
  return "Everyone";
}

export function formatChannelSummary(message: MessageSummaryInput): string {
  const parts = ["Bell"];
  if (message.banner) parts.push("Banner");
  if (message.email) parts.push("Email");
  if (message.push) parts.push("Push");
  return parts.join(" · ");
}

export function formatExpirySummary(
  message: MessageSummaryInput,
  nowSeconds = Date.now() / 1000,
): string {
  const status = messageStatus(message, nowSeconds);
  if (status === "withdrawn") return "Withdrawn";
  if (status === "expired") return "Expired";
  if (typeof message.expires_at !== "number" || !Number.isFinite(message.expires_at)) {
    return "Live";
  }
  const remainingDays = Math.ceil((message.expires_at - nowSeconds) / 86400);
  if (remainingDays <= 0) return "Expires soon";
  if (remainingDays === 1) return "Expires in 1 day";
  return `Expires in ${remainingDays} days`;
}

export function loadDraft(storage?: Pick<Storage, "getItem"> | null): MessageDraft | null {
  const store = storage ?? (typeof window !== "undefined" ? window.localStorage : null);
  if (!store) return null;
  try {
    const raw = store.getItem(DRAFT_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<MessageDraft>;
    if (!parsed || typeof parsed !== "object") return null;
    const audience: MessageAudience = VALID_AUDIENCES.has(parsed.audience as MessageAudience)
      ? (parsed.audience as MessageAudience)
      : "everyone";
    const daysRaw = Number(parsed.days);
    const days =
      Number.isFinite(daysRaw) && daysRaw >= 1 && daysRaw <= 30
        ? Math.round(daysRaw)
        : MESSAGE_DEFAULT_DAYS;
    return {
      body: String(parsed.body || "").slice(0, MESSAGE_MAX_BODY),
      audience,
      memberIds: Array.isArray(parsed.memberIds)
        ? parsed.memberIds.map((id) => String(id)).filter(Boolean)
        : [],
      banner: parsed.banner !== false,
      email: Boolean(parsed.email),
      push: Boolean(parsed.push),
      days,
    };
  } catch {
    return null;
  }
}

export function saveDraft(
  draft: MessageDraft,
  storage?: Pick<Storage, "setItem"> | null,
): boolean {
  const store = storage ?? (typeof window !== "undefined" ? window.localStorage : null);
  if (!store) return false;
  try {
    store.setItem(
      DRAFT_STORAGE_KEY,
      JSON.stringify({
        body: draft.body.slice(0, MESSAGE_MAX_BODY),
        audience: draft.audience,
        memberIds: draft.memberIds,
        banner: draft.banner,
        email: draft.email,
        push: draft.push,
        days: draft.days,
      }),
    );
    return true;
  } catch {
    return false;
  }
}

export function clearDraft(storage?: Pick<Storage, "removeItem"> | null): void {
  const store = storage ?? (typeof window !== "undefined" ? window.localStorage : null);
  if (!store) return;
  try {
    store.removeItem(DRAFT_STORAGE_KEY);
  } catch {
    // Ignore storage failures (private mode / quota).
  }
}
