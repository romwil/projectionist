/**
 * Per-channel LLM fill: hand a defined channel to curator Chat with a seeded
 * payload so intent continues from Admin craft (R3).
 */

import type { JsParam } from "../api/types";
import { ROUTES } from "./backNav.js";
import { guideThemeLine } from "./liveGuideUx.js";

export const LIVE_LLM_FILL_SEED_KEY = "projectionist:live_llm_fill_seed";

export type LiveLlmFillChannel = {
  id?: string;
  channel_id?: string;
  name?: string;
  number?: number | string | null;
  theme?: string;
  theme_line?: string;
  motif?: string;
  craft_filters?: Record<string, unknown>;
  craftFilters?: Record<string, unknown>;
  programming_mode?: string;
  media_scope?: string;
  source?: string;
  programs?: Array<Record<string, unknown>>;
  now?: Record<string, unknown> | null;
  next?: Record<string, unknown> | null;
  llm_fill?: boolean;
  llm_fill_intent?: string;
  [key: string]: unknown;
};

/** Compact lineup sample for the curator prompt (titles only). */
export function lineupSampleFromChannel(channel: LiveLlmFillChannel, limit = 8): string[] {
  const programs = Array.isArray(channel?.programs) ? channel.programs : [];
  const titles: string[] = [];
  for (const row of programs) {
    const title = String(row?.title || "").trim();
    if (!title || row?.isFlex || row?.is_flex) continue;
    if (!titles.includes(title)) titles.push(title);
    if (titles.length >= limit) break;
  }
  if (!titles.length && channel?.now?.title) {
    titles.push(String(channel.now.title).trim());
  }
  return titles;
}

/**
 * Seeded conversation payload when LLM fill turns on for a defined channel.
 * Never discards craft fields — chat receives them as context.
 */
export function buildLiveLlmFillSeed(channel: LiveLlmFillChannel): Record<string, unknown> | null {
  const id = String(channel?.id || channel?.channel_id || "").trim();
  if (!id) return null;
  const name = String(channel?.name || "").trim() || "Channel";
  const filters = channel.craft_filters || channel.craftFilters || {};
  const theme = guideThemeLine(channel);
  const sample = lineupSampleFromChannel(channel);
  return {
    channel_id: id,
    name,
    number: channel.number ?? null,
    theme,
    motif: String(channel.motif || "").trim() || null,
    craft_filters: filters,
    programming_mode: String(channel.programming_mode || "").trim() || null,
    media_scope: String(channel.media_scope || "").trim() || null,
    source: String(channel.source || "").trim() || null,
    constraints: {
      genres: Array.isArray(filters.genres) ? filters.genres : [],
      decade: filters.decade ?? null,
      content_ratings: Array.isArray(filters.content_ratings) ? filters.content_ratings : [],
      themes: Array.isArray(filters.themes) ? filters.themes : [],
    },
    lineup_sample: sample,
    intent: String(channel.llm_fill_intent || "").trim() || null,
    publish_source: "llm_curator",
  };
}

/** Opening prompt for curator Chat. */
export function liveLlmFillPrompt(seed: Record<string, unknown>): string {
  const name = String(seed.name || "this channel").trim();
  const number = seed.number != null ? ` (channel ${seed.number})` : "";
  const theme = String(seed.theme || "").trim();
  const sample = Array.isArray(seed.lineup_sample) ? seed.lineup_sample.filter(Boolean) : [];
  const bits = [
    `Help me fill Live channel “${name}”${number} with a grounded lineup from this household library.`,
    theme ? `Theme promise: ${theme}.` : "Lock the theme, eras, tone, exclusions, and rating ceiling with me.",
    "Confirm coverage, then propose a rating-key pool I can publish (source: llm_curator). Never suggest off-theme titles.",
  ];
  if (sample.length) {
    bits.push(`Current lineup sample: ${sample.slice(0, 6).join("; ")}.`);
  }
  if (seed.intent) {
    bits.push(`Saved intent: ${String(seed.intent).trim()}`);
  }
  bits.push(`Channel payload:\n\`\`\`json\n${JSON.stringify(seed, null, 2)}\n\`\`\``);
  return bits.join("\n\n");
}

/** Persist seed for Chat to pick up, then navigate. */
export function stashLiveLlmFillSeed(seed: Record<string, unknown> | null): void {
  try {
    if (!seed) {
      sessionStorage.removeItem(LIVE_LLM_FILL_SEED_KEY);
      return;
    }
    sessionStorage.setItem(LIVE_LLM_FILL_SEED_KEY, JSON.stringify(seed));
  } catch {
    // ignore
  }
}

export function takeLiveLlmFillSeed(): Record<string, unknown> | null {
  try {
    const raw = sessionStorage.getItem(LIVE_LLM_FILL_SEED_KEY);
    if (!raw) return null;
    sessionStorage.removeItem(LIVE_LLM_FILL_SEED_KEY);
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === "object" ? parsed : null;
  } catch {
    return null;
  }
}

/** Deep-link to Chat with a live_fill flag; seed lives in sessionStorage. */
export function liveLlmFillChatHref(channelId: string): string {
  const id = String(channelId || "").trim();
  const params = new URLSearchParams();
  params.set("live_fill", "1");
  if (id) params.set("channel", id);
  return `${ROUTES.chat}?${params.toString()}`;
}

/** True when the channel is defined enough to hand off (name + id). */
export function channelIsDefinedForLlmFill(channel: JsParam): boolean {
  const id = String(channel?.id || channel?.channel_id || "").trim();
  const name = String(channel?.name || "").trim();
  return Boolean(id && name);
}

/**
 * True when the household has a configured LLM (from GET /api/settings,
 * GET /api/features, or verified connection certifications).
 */
export function isHouseholdLlmConfigured(settings: JsParam, certifications?: JsParam): boolean {
  if (settings && typeof settings === "object") {
    if (typeof settings.llm_configured === "boolean") {
      return settings.llm_configured;
    }
    if (typeof settings.features?.llm_configured === "boolean") {
      return settings.features.llm_configured;
    }
    if (typeof settings.features?.llm_enabled === "boolean") {
      return settings.features.llm_enabled;
    }
    if (typeof settings.llm?.enabled === "boolean") {
      return settings.llm.enabled;
    }
    if (typeof settings.services?.llm?.configured === "boolean") {
      return settings.services.llm.configured;
    }
    if (
      Boolean(settings.llm_api_key_set) ||
      Boolean(String(settings.llm_api_key || "").trim())
    ) {
      return true;
    }
    if (String(settings.llm_provider || "").trim().toLowerCase() === "ollama") {
      return true;
    }
  }
  return Boolean(certifications?.llm?.certified);
}

/**
 * Admin nudge when LLM fill is on but coverage looks thin (no intent and few
 * non-flex titles). Owner should reopen curator chat.
 */
export function llmFillCoverageThin(channel: LiveLlmFillChannel, minTitles = 4): boolean {
  if (!channel?.llm_fill) return false;
  const intent = String(channel.llm_fill_intent || "").trim();
  const sample = lineupSampleFromChannel(channel, minTitles + 2);
  if (intent && sample.length >= minTitles) return false;
  if (!intent && sample.length < minTitles) return true;
  if (intent && sample.length < Math.max(2, Math.floor(minTitles / 2))) return true;
  return false;
}

export function llmFillCoverageNudge(channel: LiveLlmFillChannel): string {
  if (!llmFillCoverageThin(channel)) return "";
  return "Coverage looks thin — reopen chat with the curator to refresh this channel’s lineup.";
}
