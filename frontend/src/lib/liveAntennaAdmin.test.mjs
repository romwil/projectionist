import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  antennaFilterCounts,
  antennaFormat,
  antennaGuideLabel,
  antennaSignal,
  filterAntennaLineup,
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
