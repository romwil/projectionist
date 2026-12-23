import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  antennaFilterCounts,
  antennaFormat,
  antennaGuideLabel,
  antennaSignal,
  filterAntennaLineup,
  agoLabel,
  guideDaysLeft,
  guideProviderStatus,
  guideSuggestionLabel,
  hdChannelIds,
  subchannelIds,
  antennaLogoInitials,
  formatStreamUptime,
  streamViewersLabel,
} from "./liveAntennaAdmin.ts";

const ch = (id, number, extra = {}) => ({
  id,
  display_number: number,
  sort_key: number.split(".").map(Number),
  name: id,
  enabled: true,
  state: "ok",
  sources: [{ tuner_id: "t", state: "present", is_hd: true, video_codec: "h264", audio_codec: "ac3", last_signal: 70 }],
  guide: { provider_id: "psip", until: 0, via: "psip" },
  ...extra,
});

const lineup = [
  ch("a", "6.1"),
  ch("b", "6.2", { guide: null }),
  ch("c", "10.1", { enabled: false }),
  ch("d", "12.1", { state: "missing", enabled: false }),
];

describe("antenna lineup helpers", () => {
  it("counts and filters", () => {
    assert.deepEqual(antennaFilterCounts(lineup), { all: 4, on: 2, off: 2, missing: 1, noGuide: 1 });
    assert.deepEqual(filterAntennaLineup(lineup, "no_guide").map((c) => c.id), ["b"]);
    assert.deepEqual(filterAntennaLineup(lineup, "off").map((c) => c.id), ["c", "d"]);
  });

  it("bulk targets: HD channels to turn on, subchannels to turn off", () => {
    assert.deepEqual(hdChannelIds(lineup), ["c"]);
    assert.deepEqual(subchannelIds(lineup), ["b"]);
  });

  it("labels guide, signal and format", () => {
    assert.deepEqual(antennaGuideLabel(lineup[0]), { provider: "Broadcast (PSIP)", how: "from the signal" });
    assert.equal(antennaGuideLabel(lineup[1]), null);
    assert.equal(antennaSignal(lineup[0]), 70);
    assert.equal(antennaSignal(ch("x", "1.1", { sources: [] })), null);
    assert.equal(antennaFormat(lineup[0]), "HD · H.264 · AC-3");
  });
});

it("logo initials, stream uptime and viewers", () => {
  assert.equal(antennaLogoInitials({ callsign: "KAAA-HD" }), "KA");
  assert.equal(antennaLogoInitials({ name: "", display_number: "6.1" }), "6.1");
  assert.equal(formatStreamUptime(40), "40 s");
  assert.equal(formatStreamUptime(12 * 60), "12 min");
  assert.equal(formatStreamUptime(3900), "1 h 05 min");
  const label = { high: "High", medium: "Medium" };
  assert.equal(
    streamViewersLabel([{ name: "Sam", quality: "high" }, { name: "", quality: "medium", remote: true }], label),
    "Sam (High), A member away (Medium)",
  );
  assert.equal(streamViewersLabel([], label), "Nobody (stopping)");
});

describe("guide sources", () => {
  const now = Date.UTC(2026, 11, 10, 12, 0, 0);
  const base = { id: "schedules_direct:1", kind: "schedules_direct", name: "Schedules Direct", enabled: true };

  it("says how long ago", () => {
    assert.equal(agoLabel(now / 1000 - 30, now), "just now");
    assert.equal(agoLabel(now / 1000 - 7200, now), "2 h ago");
    assert.equal(agoLabel(now / 1000 - 3 * 86400, now), "3 days ago");
    assert.equal(agoLabel(null, now), "never");
    assert.equal(guideDaysLeft(now / 1000 + 14.5 * 86400, now), 14);
  });

  it("shows a healthy source through its last day", () => {
    const s = guideProviderStatus(
      { ...base, last_status: "ok", last_refresh_at: now / 1000 - 7200, guide_until: now / 1000 + 14 * 86400 },
      now,
    );
    assert.equal(s.tone, "ok");
    assert.match(s.pill, /^Through /);
    assert.equal(s.detail, "14 days · refreshed 2 h ago");
  });

  it("keeps the last good guide when a refresh fails", () => {
    const s = guideProviderStatus(
      {
        ...base,
        last_status: "failed",
        last_error: "boom",
        last_refresh_at: now / 1000 - 7200,
        guide_until: now / 1000 + 3 * 86400,
      },
      now,
    );
    assert.equal(s.tone, "warn");
    assert.equal(s.detail, "Guide refresh failed 2 h ago: boom · 3 days left");
  });

  it("not entitled, off, waiting", () => {
    assert.equal(guideProviderStatus({ ...base, kind: "hdhomerun", last_status: "not_entitled" }, now).pill, "Not entitled");
    assert.equal(guideProviderStatus({ ...base, enabled: false }, now).pill, "Off");
    assert.equal(guideProviderStatus({ ...base }, now).pill, "Waiting");
  });

  it("labels a suggestion", () => {
    const label = guideSuggestionLabel({
      ...ch("x", "6.3"),
      guide_suggestion: { provider_id: "schedules_direct:1", guide_channel_id: "1", method: "callsign" },
    });
    assert.deepEqual(label, { provider: "Schedules Direct", how: "suggested · call sign" });
    assert.equal(guideSuggestionLabel(ch("y", "6.1")), null);
  });
});
