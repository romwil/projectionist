import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  airingTitle,
  channelBlurb,
  channelColour,
  healthTone,
  logoText,
  moveId,
  rebuildAtLabel,
  renumbered,
  tonightLine,
} from "./liveStudio.ts";

describe("liveStudio board helpers", () => {
  it("makes logo text from initials or the saved text", () => {
    assert.equal(logoText({ name: "Friday Noir", look: {} }), "FN");
    assert.equal(logoText({ name: "Sci-Fi Hour", look: {} }), "SF");
    assert.equal(logoText({ name: "Weather", look: {} }), "WE");
    assert.equal(logoText({ name: "Weather Channel", look: { logo_text: "wx" } }), "WX");
  });

  it("keeps a saved colour and picks a stable one otherwise", () => {
    assert.equal(channelColour({ id: "a", look: { colour: 3 } }), 3);
    const picked = channelColour({ id: "abc123", look: {} });
    assert.ok(picked >= 1 && picked <= 6);
    assert.equal(channelColour({ id: "abc123", look: { colour: 9 } }), picked);
  });

  it("describes a channel's pool the way the board does", () => {
    const one = {
      source_count: 1,
      sources_brief: [{ kind: "list", label: "Deep Space Picks" }],
      block_count: 0,
      block_patterns: [],
    };
    assert.equal(channelBlurb(one), "List: Deep Space Picks");
    const shows = {
      source_count: 3,
      sources_brief: [
        { kind: "show", label: "Show A" },
        { kind: "show", label: "Show B" },
        { kind: "show", label: "Show C" },
      ],
      block_count: 1,
      block_patterns: ["pairs"],
    };
    assert.equal(channelBlurb(shows), "3 shows · Pairs");
    const two = {
      source_count: 2,
      sources_brief: [
        { kind: "list", label: "Watchlists" },
        { kind: "recently_added", label: "Recently added" },
      ],
      block_count: 0,
      block_patterns: [],
    };
    assert.equal(channelBlurb(two), "Watchlists · Recently added");
    assert.equal(
      channelBlurb({ ...shows, source_count: 5, block_count: 2 }),
      "5 sources · 2 blocks",
    );
    assert.equal(
      channelBlurb({ source_count: 0, sources_brief: [], block_count: 0, block_patterns: [] }),
      "No sources yet",
    );
  });

  it("titles episodes with season and episode", () => {
    assert.equal(
      airingTitle({ title: "Ep", show_title: "Show A", season: 1, episode: 9 }),
      "Show A S1 E9",
    );
    assert.equal(
      airingTitle({ title: "Movie A", show_title: null, season: null, episode: null }),
      "Movie A",
    );
  });

  it("writes the tonight cell", () => {
    const at = new Date(2026, 11, 16, 20, 0).getTime();
    const base = { enabled: true, youth_safe: false, rules: {} };
    const feature = {
      starts_at_ms: at,
      title: "Movie A",
      show_title: null,
      kind: "content",
      block_pattern: "feature",
    };
    assert.equal(tonightLine({ ...base, tonight: feature }), "8:00 Feature: Movie A");
    assert.equal(
      tonightLine({ ...base, tonight: null, youth_safe: true, rules: { youth_max_rating: "PG" } }),
      "Youth-safe · PG",
    );
    assert.equal(tonightLine({ ...base, enabled: false, tonight: feature }), "Off air");
  });

  it("maps health to a pill tone and formats the rebuild time", () => {
    assert.equal(healthTone({ state: "ok" }), "ok");
    assert.equal(healthTone({ state: "warn" }), "warn");
    assert.equal(healthTone({ state: "empty" }), "err");
    assert.equal(healthTone({ state: "off" }), "mut");
    assert.equal(rebuildAtLabel("04:00"), "4:00 AM");
    assert.equal(rebuildAtLabel("21:30"), "9:30 PM");
  });

  it("moves and renumbers like the board note (106 → 105)", () => {
    const channels = [
      { id: "wx", number: 1 },
      { id: "sm", number: 105 },
      { id: "ns", number: 106 },
    ];
    const order = moveId(["wx", "sm", "ns"], 2, 1);
    assert.deepEqual(order, ["wx", "ns", "sm"]);
    const numbers = renumbered(channels, order);
    assert.equal(numbers.get("ns"), 105);
    assert.equal(numbers.get("sm"), 106);
    assert.equal(numbers.get("wx"), 1);
  });
});
