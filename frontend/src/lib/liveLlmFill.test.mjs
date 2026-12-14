import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  buildLiveLlmFillSeed,
  channelIsDefinedForLlmFill,
  isHouseholdLlmConfigured,
  liveLlmFillChatHref,
  liveLlmFillPrompt,
  lineupSampleFromChannel,
  llmFillCoverageNudge,
  llmFillCoverageThin,
} from "./liveLlmFill.ts";

describe("live LLM fill handoff", () => {
  const channel = {
    id: "ch-noir",
    name: "Noir Nights",
    number: 4,
    motif: "noir",
    craft_filters: { genres: ["Crime"], decade: 1940, themes: ["Noir"] },
    programming_mode: "shuffle",
    media_scope: "movies",
    programs: [
      { title: "Heat", start: 1, stop: 2 },
      { title: "Heat", start: 3, stop: 4 },
      { title: "Chinatown", start: 5, stop: 6 },
      { title: "Between", isFlex: true, start: 7, stop: 8 },
    ],
  };

  it("requires a defined channel", () => {
    assert.equal(channelIsDefinedForLlmFill({}), false);
    assert.equal(channelIsDefinedForLlmFill({ id: "x" }), false);
    assert.equal(channelIsDefinedForLlmFill(channel), true);
  });

  it("seeds Chat with craft + lineup sample and llm_curator source", () => {
    const seed = buildLiveLlmFillSeed(channel);
    assert.ok(seed);
    assert.equal(seed.channel_id, "ch-noir");
    assert.equal(seed.name, "Noir Nights");
    assert.equal(seed.number, 4);
    assert.equal(seed.publish_source, "llm_curator");
    assert.deepEqual(seed.constraints.genres, ["Crime"]);
    assert.equal(seed.constraints.decade, 1940);
    assert.deepEqual(seed.lineup_sample, ["Heat", "Chinatown"]);
    assert.match(String(seed.theme), /Noir|Crime|1940/i);
  });

  it("builds a prompt that keeps the channel payload", () => {
    const seed = buildLiveLlmFillSeed(channel);
    const prompt = liveLlmFillPrompt(seed);
    assert.match(prompt, /Noir Nights/);
    assert.match(prompt, /llm_curator/);
    assert.match(prompt, /"channel_id": "ch-noir"/);
    assert.match(prompt, /off-theme/i);
  });

  it("deeplinks Chat without a token", () => {
    const href = liveLlmFillChatHref("ch-noir");
    assert.equal(href, "/chat?live_fill=1&channel=ch-noir");
    assert.doesNotMatch(href, /token|session|auth/i);
  });

  it("dedupes lineup sample titles", () => {
    assert.deepEqual(lineupSampleFromChannel(channel, 8), ["Heat", "Chinatown"]);
  });

  it("nudges when LLM fill is on but coverage is thin", () => {
    assert.equal(llmFillCoverageThin({ llm_fill: false, programs: [] }), false);
    assert.equal(llmFillCoverageThin({ llm_fill: true, programs: [] }), true);
    assert.match(llmFillCoverageNudge({ llm_fill: true, programs: [] }), /Coverage looks thin/);
    assert.equal(
      llmFillCoverageThin({
        llm_fill: true,
        llm_fill_intent: "noir crime 1940s",
        programs: [
          { title: "Heat" },
          { title: "Chinatown" },
          { title: "The Big Sleep" },
          { title: "Laura" },
        ],
      }),
      false,
    );
  });

  it("detects household LLM availability from masked /api/settings payloads", () => {
    assert.equal(isHouseholdLlmConfigured(null), false);
    assert.equal(
      isHouseholdLlmConfigured({ llm_provider: "anthropic", llm_api_key: "", llm_api_key_set: false }),
      false,
    );
    assert.equal(
      isHouseholdLlmConfigured({ llm_provider: "anthropic", llm_api_key: "", llm_api_key_set: true }),
      true,
    );
    assert.equal(
      isHouseholdLlmConfigured({ llm_provider: "ollama", llm_api_key: "", llm_api_key_set: false }),
      true,
    );
    assert.equal(isHouseholdLlmConfigured({ llm_configured: true }), true);
    assert.equal(
      isHouseholdLlmConfigured({ llm_configured: false }, { llm: { certified: true } }),
      false,
    );
    assert.equal(
      isHouseholdLlmConfigured({ features: { llm_configured: true } }),
      true,
    );
    assert.equal(
      isHouseholdLlmConfigured({}, { llm: { certified: true } }),
      true,
    );
  });
});
