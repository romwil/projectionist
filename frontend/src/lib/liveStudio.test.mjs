import assert from "node:assert/strict";
import { describe, it, test } from "node:test";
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
import * as L from "./liveStudio.ts";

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

import {
  hoursLabel,
  matchLabel,
  previewMoments,
  runtimeLabel,
  seasonRangeLabel,
  sourceRuleChips,
  sourceShares,
  weightName,
} from "./liveStudio.ts";

describe("liveStudio pool helpers", () => {
  const sources = [
    { id: "a", weight: 4 },
    { id: "b", weight: 2 },
    { id: "c", weight: 2 },
  ];

  it("splits the all-day mix by weight", () => {
    const shares = sourceShares(sources, []);
    assert.equal(Math.round(shares.get("a").share * 100), 50);
    assert.equal(Math.round(shares.get("b").share * 100), 25);
    // Half of 14 days of airtime, in minutes.
    assert.equal(Math.round(shares.get("a").minutes14d), 7 * 1440);
  });

  it("gives a source no block uses 0%", () => {
    const blocks = [{ days: "1111111", start_min: 0, end_min: 1440, source_ids: ["a", "b"] }];
    const shares = sourceShares(sources, blocks);
    assert.equal(shares.get("c").share, 0);
    assert.equal(Math.round(shares.get("a").share * 100), 67);
  });

  it("counts blocks that cross midnight and whole-pool blocks", () => {
    const blocks = [
      { days: "0000100", start_min: 20 * 60, end_min: 2 * 60, source_ids: ["c"] },
      { days: "1111111", start_min: 9 * 60, end_min: 10 * 60, source_ids: [] },
    ];
    const shares = sourceShares(sources, blocks);
    const total = 6 * 60 + 7 * 60;
    assert.equal(shares.get("c").share.toFixed(3), ((6 * 60 + 7 * 60 * 0.25) / total).toFixed(3));
  });

  it("labels weights, hours, runtimes and counts", () => {
    assert.deepEqual([1, 2, 3, 4, 10].map(weightName), ["low", "normal", "high", "high", "high"]);
    assert.equal(hoursLabel(61 * 60 + 10), "61 h");
    assert.equal(hoursLabel(45), "45 m");
    assert.equal(runtimeLabel(88 * 60000), "1h 28m");
    assert.equal(runtimeLabel(48 * 60000), "48m");
    assert.equal(
      matchLabel({ kind: "show", match_count: 36, match_minutes: 29 * 60 }),
      "36 episodes · 29 h",
    );
    assert.equal(
      matchLabel({ kind: "filter", match_count: 112, match_minutes: 171 * 60 }),
      "112 matches · 171 h",
    );
    assert.equal(matchLabel({ kind: "list", match_count: 1, match_minutes: 90 }), "1 title · 2 h");
  });

  it("writes rule chips and season ranges", () => {
    assert.deepEqual(sourceRuleChips({ kind: "show", rules: { order: "in_order" } }), [
      "In order, continuing",
    ]);
    assert.deepEqual(sourceRuleChips({ kind: "show", rules: {} }), ["Shuffle"]);
    assert.deepEqual(
      sourceRuleChips({ kind: "filter", rules: { order: "shuffle", no_repeat_days: 30 } }),
      ["Shuffle", "Don't repeat 30 days"],
    );
    assert.deepEqual(sourceRuleChips({ kind: "list", rules: {} }, { order: "rotate" }), ["Rotate"]);
    assert.equal(seasonRangeLabel(1, 3, 5), "Seasons 1–3 of 5");
    assert.equal(seasonRangeLabel(undefined, undefined, 5), "All 5 seasons");
    assert.equal(seasonRangeLabel(2, 2), "Season 2");
  });
});

describe("liveStudio preview moments", () => {
  const H = 3600_000;
  // Wednesday 16 Dec 2026, 7:42 pm local.
  const now = new Date(2026, 11, 16, 19, 42).getTime();
  const air = (startH, hours, kind = "content", id = String(startH)) => ({
    id,
    kind,
    starts_at_ms: new Date(2026, 11, 16, 0, 0).getTime() + startH * H,
    ends_at_ms: new Date(2026, 11, 16, 0, 0).getTime() + (startH + hours) * H,
  });

  it("finds on now, tonight at 8 and Saturday 9:00", () => {
    const airings = [
      air(19, 1.25, "content", "now"),
      air(20.25, 0.25, "flex"),
      air(20.5, 2, "content", "eight"),
    ];
    // Saturday 19 Dec, 9:00 = day 3 + 9 h.
    airings.push(air(3 * 24 + 8.5, 1, "content", "sat"));
    const moments = previewMoments(airings, now);
    assert.deepEqual(
      moments.map((m) => [m.key, m.airing?.id]),
      [
        ["now", "now"],
        ["tonight", "eight"],
        ["saturday", "sat"],
      ],
    );
    assert.equal(moments[0].label, "On now · 7:42 pm");
    assert.equal(moments[1].label, "Tonight at 8");
  });

  it("says tomorrow after 11 pm", () => {
    const late = new Date(2026, 11, 16, 23, 30).getTime();
    assert.equal(previewMoments([], late)[1].label, "Tomorrow at 8");
  });
});

test("schedule: day masks, ranges and segments", () => {
  assert.equal(L.daysLabel("1111000"), "Mon–Thu");
  assert.equal(L.daysLabel("0000100"), "Fri");
  assert.equal(L.daysLabel("1111111"), "Every day");
  assert.equal(L.daysLabel("1101011"), "Mon, Tue, Thu, Sat, Sun");
  assert.equal(L.toggleDay("0000100", 0), "1000100");
  assert.equal(L.minuteRangeLabel(1200, 1320), "8:00–10:00 pm");
  assert.equal(L.minuteRangeLabel(480, 780), "8:00 am–1:00 pm");
  assert.equal(L.minuteLabel(0), "12:00 am");
  assert.equal(L.minuteToInput(1230), "20:30");
  assert.equal(L.inputToMinute("20:30"), 1230);
  assert.equal(L.inputToMinute("nope"), null);
  assert.equal(L.snapMinutes(1207), 1200);
  assert.equal(L.snapMinutes(1208), 1215);
  // Sunday 10 pm to 2 am wraps into Monday.
  assert.deepEqual(L.blockSegments({ days: "0000001", start_min: 1320, end_min: 120 }), [
    { day: 6, start: 1320, end: 1440, continued: false },
    { day: 0, start: 0, end: 120, continued: true },
  ]);
  assert.equal(L.blockMinutesPerDay({ start_min: 1320, end_min: 120 }), 240);
  assert.equal(L.weekdayIndex(new Date(2026, 11, 20)), 6);
});

test("schedule: block names and source labels", () => {
  const sources = [
    { id: "a", label: "Noir films" },
    { id: "b", label: "Show A" },
    { id: "c", label: "Show B" },
  ];
  assert.equal(
    L.blockSourcesLabel({ pattern: "mix", source_ids: [], feature_source_id: "" }, sources),
    "Whole pool",
  );
  assert.equal(
    L.blockSourcesLabel({ pattern: "feature", source_ids: [], feature_source_id: "a" }, sources),
    "Noir films, then pool",
  );
  assert.equal(
    L.blockSourcesLabel(
      { pattern: "pairs", source_ids: ["b", "c"], feature_source_id: "" },
      sources,
    ),
    "Show A & Show B",
  );
  assert.equal(L.blockName({ label: "", pattern: "marathon", days: "0000010" }), "Sat marathon");
  assert.equal(
    L.blockName({ label: "Friday Feature", pattern: "feature", days: "0000100" }),
    "Friday Feature",
  );
});

test("programme: airing lines, swap fit, save-bar summary and replay order", () => {
  const at = new Date(2026, 11, 17, 19, 5).getTime();
  const movie = {
    kind: "content",
    title: "Movie A",
    show_title: "",
    season: null,
    episode: null,
    year: 1951,
    starts_at_ms: at,
    ends_at_ms: at + 82 * 60000,
  };
  assert.equal(L.airingMeta(movie), "1951 · 1h 22m");
  assert.equal(L.airingHeadline(movie), "Movie A");
  const ep = { ...movie, title: "The Pier", show_title: "Show A", season: 2, episode: 4, ends_at_ms: at + 47 * 60000 };
  assert.equal(L.airingMeta(ep), "S2 E4 · The Pier · 47m");
  assert.equal(L.airingHeadline(ep), "Show A");
  assert.equal(L.clockAmPm(at), "7:05 pm");
  assert.equal(L.swapFitLabel({ original: true, delta_ms: 0, ends_at_ms: at }), "original");
  assert.equal(L.swapFitLabel({ original: false, delta_ms: -13 * 60000, ends_at_ms: at }), "pads 13 min");
  assert.equal(L.swapFitLabel({ original: false, delta_ms: 3 * 60000, ends_at_ms: at }), "fits to 7:05");
  const twoAm = new Date(2026, 11, 18, 2, 0).getTime();
  const late = new Date(2026, 11, 18, 3, 50).getTime();
  assert.equal(
    L.editsSummary([
      { label: "Swap", at_ms: late },
      { label: "Special", at_ms: twoAm },
    ]),
    "Special at 2:00 am, Swap at 3:50 am.",
  );
  assert.deepEqual(
    L.replayOrder([{ at_ms: 1 }, { at_ms: 3 }, { at_ms: 2 }]).map((e) => e.at_ms),
    [3, 2, 1],
  );
  const days = L.programmeDays(at, 14);
  assert.equal(days.length, 14);
  assert.equal(days[0].weekday, "Thu");
  assert.equal(days[0].date, 17);
  assert.equal(days[13].date, 30);
  assert.equal(days[1].start, days[0].end);
});

test("look & health: counts, durations and the missing line", () => {
  assert.equal(L.healthCounts([{ tone: "err" }, { tone: "warn" }]), "1 to fix · 1 to watch");
  assert.equal(L.healthCounts([]), "");
  assert.equal(L.hoursMinutes(580 * 60000), "9 h 40 m");
  assert.equal(L.hoursMinutes(45 * 60000), "45 m");
  assert.equal(
    L.missingLine([
      { source_label: "Example List", title: "A" },
      { source_label: "Example List", title: "B" },
      { source_label: "Example List", title: "C" },
      { source_label: "Example List", title: "D" },
    ]),
    "On “Example List” but not in Plex: A, B, C and 1 more",
  );
});

test("draft block line names the block, days, times, pattern and sources", () => {
  const line = L.draftBlockLine(
    { label: "Mornings", days: "1111111", start_min: 360, end_min: 720, pattern: "mix", source_ids: ["#0"] },
    [{ label: "Show A", kind: "show" }],
  );
  assert.match(line, /^Mornings · .+ · Mix · Show A$/);
  assert.match(
    L.draftBlockLine({ days: "0000011", start_min: 0, end_min: 60, pattern: "pairs", source_ids: [] }, []),
    /Pairs · Whole pool$/,
  );
});

test("a takeover-only source gets no share of the whole-pool mix and says so", () => {
  const shares = L.sourceShares(
    [
      { id: "a", weight: 2 },
      { id: "h", weight: 2, rules: { takeover_only: true } },
    ],
    [],
  );
  assert.equal(shares.get("a").share, 1);
  assert.equal(shares.get("h").share, 0);
  assert.ok(
    L.sourceRuleChips({ id: "h", kind: "holiday", label: "x", rules: { takeover_only: true } }).includes(
      "Holiday evenings only",
    ),
  );
});

describe("Between programmes rules (phase 4)", () => {
  it("defaults: no station IDs, every filler folder, no breaks", () => {
    assert.deepEqual(L.stationIdRule({}), { enabled: false, every: "programme" });
    assert.deepEqual(L.fillerRule(undefined), { mode: "clips", folders: null, trailers: false });
    assert.equal(L.breakStyle({ breaks: "loud" }), "none");
  });

  it("reads saved rules", () => {
    assert.deepEqual(L.stationIdRule({ station_ids: { enabled: true, every: "hour" } }), {
      enabled: true,
      every: "hour",
    });
    assert.deepEqual(L.fillerRule({ filler: { mode: "card", folders: ["commercials"], trailers: true } }), {
      mode: "card",
      folders: ["commercials"],
      trailers: true,
    });
    assert.equal(L.breakStyle({ breaks: "classic" }), "classic");
    assert.match(L.BREAK_COPY.classic, /two-minute/);
  });
});

describe("Viewing insights copy (phase 4)", () => {
  it("names the busiest hour", () => {
    const hours = Array(24).fill(0);
    hours[21] = 4;
    hours[8] = 2;
    assert.equal(L.busiestHourLine(hours), "Busiest around 9 pm.");
    assert.equal(L.busiestHourLine(Array(24).fill(0)), "No tune-ins yet.");
    assert.equal(L.hourLabel(0), "12 am");
    assert.equal(L.hourLabel(12), "12 pm");
  });

  it("says how many stay, or that it can't tell yet", () => {
    assert.equal(L.stayedLine({ rate: 0.62, counted: 8 }), "62% stay for the next programme (of 8).");
    assert.match(L.stayedLine({ rate: null, counted: 0 }), /Not enough/);
  });
});

describe("Who can watch (phase 4)", () => {
  it("reads the rule: none is everyone", () => {
    assert.equal(L.audienceIds({}), null);
    assert.deepEqual(L.audienceIds({ audience: { user_ids: ["u-1"] } }), ["u-1"]);
  });

  it("says who can watch", () => {
    const members = [{ id: "u-1", display_name: "Member One" }];
    assert.match(L.audienceLine(null, members), /^Everyone/);
    assert.equal(L.audienceLine([], members), "Only owners can watch it until you choose members.");
    assert.equal(
      L.audienceLine(["u-1"], members),
      "Owners and Member One can watch it. It's hidden from everyone else's guide.",
    );
  });
});
