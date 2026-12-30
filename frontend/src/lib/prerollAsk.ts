/** Ask for a pre-roll and keep the 204 reason the server named. */

import { beginWork } from "./working.js";

export type PrerollAskResult = {
  item: Record<string, unknown> | null;
  reason: string;
  timedOut: boolean;
};

const API = "/api";

export async function fetchPrerollAsk(context: string, timeoutMs: number): Promise<PrerollAskResult> {
  const endWork = beginWork();
  const params = new URLSearchParams({ context: String(context || "movie") });
  let timer = 0;
  try {
    const asked = fetch(`${API}/preroll/next?${params}`, { credentials: "include" }).then(async (response) => {
      if (response.status === 204) {
        return {
          item: null,
          reason: String(response.headers.get("X-Preroll-Reason") || "no_clip"),
          timedOut: false,
        } as PrerollAskResult;
      }
      if (!response.ok) {
        return { item: null, reason: "error", timedOut: false };
      }
      const item = (await response.json()) as Record<string, unknown>;
      return { item, reason: "", timedOut: false };
    });
    const timeout = new Promise<PrerollAskResult>((resolve) => {
      timer = window.setTimeout(() => resolve({ item: null, reason: "ask_timeout", timedOut: true }), timeoutMs);
    });
    return await Promise.race([asked.catch(() => ({ item: null, reason: "error", timedOut: false })), timeout]);
  } finally {
    window.clearTimeout(timer);
    endWork();
  }
}

export function prerollSkipReason(headerReason: string): string {
  const reason = String(headerReason || "").trim();
  if (reason === "ask_timeout") return "ask_timeout";
  if (reason === "error") return "error";
  if (reason === "off") return "no_clip";
  return "no_clip";
}

export function entryPointName(from: unknown): string {
  const path = String(from || "").trim();
  if (!path) return "watch";
  if (path.startsWith("/title/")) return "title";
  if (path.startsWith("/explore")) return "explore";
  if (path.startsWith("/chat")) return "chat";
  if (path.startsWith("/lists") || path.startsWith("/list")) return "lists";
  if (path.includes("curator") || path.startsWith("/")) return path.slice(0, 80);
  return "watch";
}
