/** /join helpers & copy (GRO-009, 11h Join onboarding). */

import type { JoinInviteInfo, PublicCurator } from "../api/client";

export type JoinMethods = { plex: boolean; oidc: boolean; local: boolean };
export type JoinStep = 1 | 2 | 3;

export function joinMethods(
  installMethods: string[],
  inviteMethods: string[] | undefined,
): JoinMethods {
  const allowed = inviteMethods || [];
  const on = (id: string) => installMethods.includes(id) && allowed.includes(id);
  return { plex: on("plex"), oidc: on("oidc"), local: on("local") };
}

/**
 * Open this household's invite in a native app.
 * Universal links cannot cover every self-hosted domain, so the link is the
 * app's custom scheme plus the server base URL and the same invite token.
 */
export function openInAppUrl(base: string, token: string): string {
  const params = new URLSearchParams();
  params.set("base", base);
  params.set("token", token);
  return `projectionist://join?${params.toString()}`;
}

/** Only a username and password: open the form right away instead of a "fallback" toggle. */
export function isLocalOnlyJoin(methods: JoinMethods): boolean {
  return methods.local && !methods.plex && !methods.oidc;
}

export function joinLede({
  loading,
  hasInvite,
  methods,
  plexMatched,
}: {
  loading: boolean;
  hasInvite: boolean;
  methods: JoinMethods;
  plexMatched?: boolean;
}): string {
  if (loading) return "Checking invite…";
  if (!hasInvite) return "This invite is not available.";
  if (plexMatched && (methods.local || methods.oidc)) {
    return "Pick how you’ll sign in. No Plex password needed.";
  }
  if (methods.plex) {
    return methods.local
      ? "Sign in with Plex to join. Username and password is a fallback on the same link."
      : "Sign in with Plex to join.";
  }
  if (methods.oidc) {
    return methods.local
      ? "Continue with your household sign-in, or choose a username and password."
      : "Continue with your household sign-in to join.";
  }
  if (methods.local) return "Choose a username and password to join.";
  return "This invite has no sign-in method turned on. Ask the person who invited you.";
}

/** Pick the initial curator ID from the invite (locked for Youth) or roster default. */
export function resolveInitialCuratorId({
  invite,
  curators,
  defaultCuratorId,
  defaultYouthCuratorId,
}: {
  invite: Pick<JoinInviteInfo, "is_youth" | "curator_id" | "curator"> | null;
  curators: Pick<PublicCurator, "id" | "youth_friendly">[];
  defaultCuratorId?: string;
  defaultYouthCuratorId?: string;
}): string {
  const fromInvite = (invite?.curator_id || invite?.curator?.id || "").trim();
  if (invite?.is_youth) {
    if (fromInvite) return fromInvite;
    if (defaultYouthCuratorId) return defaultYouthCuratorId;
    const firstYouth = curators.find((c) => c.youth_friendly);
    return firstYouth?.id || "enthusiastic-scout";
  }
  if (fromInvite && curators.some((c) => c.id === fromInvite)) {
    return fromInvite;
  }
  if (defaultCuratorId && curators.some((c) => c.id === defaultCuratorId)) {
    return defaultCuratorId;
  }
  return curators[0]?.id || defaultCuratorId || "classic-curator";
}

/** Short human-readable invite expiry date, or empty string if missing. */
export function formatInviteExpiry(expiresAt: number | null | undefined): string {
  if (typeof expiresAt !== "number" || !Number.isFinite(expiresAt) || expiresAt <= 0) {
    return "";
  }
  const date = new Date(expiresAt * 1000);
  if (Number.isNaN(date.getTime())) return "";
  try {
    return new Intl.DateTimeFormat("en-US", {
      month: "short",
      day: "numeric",
    }).format(date);
  } catch {
    return "";
  }
}

export function joinStepLabel(step: JoinStep, isYouth: boolean): string {
  if (step === 1) return isYouth ? "Your account" : "Pick your curator";
  if (step === 2) return "Sign in";
  return "Ready";
}

/** Invite heading: the invite is private, so the inviter may be named. */
export function joinSeatHeading(inviter: string): string {
  const name = String(inviter || "").trim();
  return name ? `${name} saved you a seat.` : "Someone saved you a seat.";
}

/** Youth joins wait for the inviter. */
export function joinYouthApproval(inviter: string): string {
  const name = String(inviter || "").trim() || "The owner";
  return `${name} approves it first.`;
}

/** One curator welcome line. Never library titles or counts. */
export function joinCuratorWelcome(curatorName: string): string {
  const name = String(curatorName || "").trim();
  return name ? `${name} will be here when you sit down.` : "";
}
