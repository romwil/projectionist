import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  curatorToneModifier,
  resolveActiveCuratorId,
  resolveProfileCuratorView,
} from "./curatorSettings.ts";

const ROSTER = {
  default_curator_id: "classic-curator",
  default_youth_curator_id: "enthusiastic-scout",
  curators: [
    {
      id: "classic-curator",
      name: "The Steward",
      preset_name: "Classic Curator",
      tagline: "Warm film buff",
      personality: "Warm film-buff energy.",
      voice: "Warm film-buff energy.",
      sample_note: "Two crisp ninety-minute mysteries.",
      youth_friendly: true,
      avatar: "S",
      avatar_key: "classic-curator",
      accent_tone: "accent",
    },
    {
      id: "enthusiastic-scout",
      name: "Spark",
      preset_name: "Enthusiastic Scout",
      tagline: "Upbeat adventure guide",
      personality: "Bright, encouraging picks.",
      voice: "Bright, encouraging picks.",
      sample_note: "Found an upbeat adventure tucked in the collection.",
      youth_friendly: true,
      avatar: "S",
      avatar_key: "enthusiastic-scout",
      accent_tone: "success",
    },
    {
      id: "night-owl-host",
      name: "The Host",
      preset_name: "Night Owl Host",
      tagline: "Late-night double feature",
      personality: "Easygoing late-night voice.",
      voice: "Easygoing late-night voice.",
      sample_note: "Credits rolling well before midnight.",
      youth_friendly: false,
      avatar: "H",
      avatar_key: "night-owl-host",
      accent_tone: "rose",
    },
  ],
};

describe("curatorSettings", () => {
  it("resolves explicit choice, adult default, and youth default", () => {
    assert.equal(
      resolveActiveCuratorId({
        userCuratorId: "night-owl-host",
        isYouth: false,
        defaultCuratorId: ROSTER.default_curator_id,
        defaultYouthCuratorId: ROSTER.default_youth_curator_id,
        curators: ROSTER.curators,
      }),
      "night-owl-host",
    );
    assert.equal(
      resolveActiveCuratorId({
        userCuratorId: null,
        isYouth: false,
        defaultCuratorId: ROSTER.default_curator_id,
        defaultYouthCuratorId: ROSTER.default_youth_curator_id,
        curators: ROSTER.curators,
      }),
      "classic-curator",
    );
    assert.equal(
      resolveActiveCuratorId({
        userCuratorId: null,
        isYouth: true,
        defaultCuratorId: ROSTER.default_curator_id,
        defaultYouthCuratorId: ROSTER.default_youth_curator_id,
        curators: ROSTER.curators,
      }),
      "enthusiastic-scout",
    );
  });

  it("normalizes unknown accent tones back to accent", () => {
    assert.equal(curatorToneModifier("rose"), "rose");
    assert.equal(curatorToneModifier("SUCCESS"), "success");
    assert.equal(curatorToneModifier("unknown-tone"), "accent");
    assert.equal(curatorToneModifier(undefined), "accent");
  });

  it("shows chosen curator on Profile when set and falls back to household persona otherwise", () => {
    const chosen = resolveProfileCuratorView({
      user: { curator_id: "night-owl-host", is_youth: false },
      roster: ROSTER,
      householdPersona: { curator_name: "Placeholder", persona_identity: "A patient guide" },
    });
    assert.equal(chosen.name, "The Host");
    assert.equal(chosen.subtitle, "Late-night double feature");
    assert.equal(chosen.note, "Credits rolling well before midnight.");
    assert.equal(chosen.tone, "rose");

    const fallbackPersona = resolveProfileCuratorView({
      user: { curator_id: null, is_youth: false },
      roster: ROSTER,
      householdPersona: { curator_name: "Placeholder", persona_identity: "A patient guide" },
    });
    assert.equal(fallbackPersona.name, "Placeholder");
    assert.equal(fallbackPersona.subtitle, "A patient guide");
  });

  it("puts the curator's name into a household persona that leaves room for it", () => {
    const view = resolveProfileCuratorView({
      user: { curator_id: null, is_youth: false },
      roster: ROSTER,
      householdPersona: {
        curator_name: "Placeholder",
        persona_identity: "I am {curator_name}. Ask {curator_name}.",
      },
    });
    assert.equal(view.subtitle, "I am Placeholder. Ask Placeholder.");
  });
});
