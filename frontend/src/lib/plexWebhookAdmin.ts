import type { PlexWebhookStatus } from "../api/client";
import { formatRelativeMinutes, type ArrivalsSourceHealth } from "./healthSummary";

export type PlexWebhookRowView = {
  pillTone: "ok" | "mut";
  pillLabel: "Active" | "Registered" | "Requires Plex Pass" | "Not set up";
  metaLine: string;
  canAutoConfigure: boolean;
  isRegistered: boolean;
  primaryActionLabel: "Set up automatically" | "Re-register";
  registeredOrigin: string;
};

/** Describe the Admin → Libraries → Arrivals Plex webhook row from server status. */
export function describePlexWebhookRow(
  status: PlexWebhookStatus | null,
  webhookStat: ArrivalsSourceHealth | undefined,
  nowEpoch: number,
): PlexWebhookRowView {
  const lastSeenAt = status?.last_seen_at ?? webhookStat?.last_at ?? null;
  const registeredOrigin = (status?.registered_origin || webhookStat?.registered_origin || "").trim();
  const isRegistered = Boolean(status?.registered || webhookStat?.registered);

  if (status && status.plex_pass_webhooks === false && !isRegistered) {
    return {
      pillTone: "mut",
      pillLabel: "Requires Plex Pass",
      metaLine: "Needs Plex Pass — Plex event stream and polling already track arrivals",
      canAutoConfigure: false,
      isRegistered: false,
      primaryActionLabel: "Set up automatically",
      registeredOrigin: "",
    };
  }

  if (lastSeenAt != null) {
    return {
      pillTone: "ok",
      pillLabel: "Active",
      metaLine: `Last event ${formatRelativeMinutes(lastSeenAt, nowEpoch)}${
        registeredOrigin ? ` · ${registeredOrigin}` : ""
      }`,
      canAutoConfigure: Boolean(status?.plex_connected && status?.plex_pass_webhooks !== false),
      isRegistered,
      primaryActionLabel: isRegistered ? "Re-register" : "Set up automatically",
      registeredOrigin,
    };
  }

  if (isRegistered) {
    return {
      pillTone: "ok",
      pillLabel: "Registered",
      metaLine: registeredOrigin
        ? `Registered at ${registeredOrigin} · waiting for first event`
        : "Registered · waiting for first event",
      canAutoConfigure: Boolean(status?.plex_connected && status?.plex_pass_webhooks !== false),
      isRegistered: true,
      primaryActionLabel: "Re-register",
      registeredOrigin,
    };
  }

  if (status && !status.plex_connected) {
    return {
      pillTone: "mut",
      pillLabel: "Not set up",
      metaLine: "Needs Plex Pass · connect Plex first to set up automatically",
      canAutoConfigure: false,
      isRegistered: false,
      primaryActionLabel: "Set up automatically",
      registeredOrigin: "",
    };
  }

  if (status && status.plex_pass_webhooks === true) {
    return {
      pillTone: "mut",
      pillLabel: "Not set up",
      metaLine: "Plex Pass active · one-click setup ready",
      canAutoConfigure: true,
      isRegistered: false,
      primaryActionLabel: "Set up automatically",
      registeredOrigin: "",
    };
  }

  return {
    pillTone: "mut",
    pillLabel: "Not set up",
    metaLine: status?.error ? `Needs Plex Pass · ${status.error}` : "Needs Plex Pass; not set up",
    canAutoConfigure: Boolean(status?.plex_connected),
    isRegistered: false,
    primaryActionLabel: "Set up automatically",
    registeredOrigin: "",
  };
}

/** Build the manual fallback path preview without revealing any raw webhook secret. */
export function formatManualWebhookExample(baseUrl: string): string {
  const cleaned = String(baseUrl || "").trim().replace(/\/+$/, "");
  if (cleaned) {
    return `${cleaned}/api/webhooks/plex/<secret>`;
  }
  return "/api/webhooks/plex/<secret>";
}
