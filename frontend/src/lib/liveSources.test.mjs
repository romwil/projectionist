import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { channelNumberLabel, channelSource, guideChannelLabel, normalizeGuide } from "./liveChannels.ts";
import {
  filterLiveChannels,
  liveSourceCounts,
  nextLiveSourceFilter,
  showLiveSourceFilter,
} from "./liveSources.ts";

const channels = [
  { id: "ch-2", number: 2, name: "Matinee" },
  { id: "ota:hdhr-1:3.1", number: 3, number_display: "3.1", source: "ota", name: "KAAA" },
  { id: "holiday-1", number: 4, source: "holiday", name: "Holiday" },
  { id: "ota:hdhr-1:6.2", number: 6, number_display: "6.2", source: "ota", name: "WBBB-2" },
];

describe("live sources", () => {
  it("counts each source; holiday rows are Projectionist", () => {
    assert.deepEqual(liveSourceCounts(channels), { all: 4, projectionist: 2, ota: 2 });
  });

  it("shows the filter only when both sources have channels", () => {
    assert.equal(showLiveSourceFilter(liveSourceCounts(channels)), true);
    assert.equal(showLiveSourceFilter(liveSourceCounts(channels.slice(0, 1))), false);
    assert.equal(showLiveSourceFilter(liveSourceCounts([channels[1]])), false);
  });

  it("filters and cycles All → Projectionist → Antenna", () => {
    assert.deepEqual(filterLiveChannels(channels, "ota").map((c) => c.id), ["ota:hdhr-1:3.1", "ota:hdhr-1:6.2"]);
    assert.equal(filterLiveChannels(channels, "all").length, 4);
    assert.equal(nextLiveSourceFilter("all"), "projectionist");
    assert.equal(nextLiveSourceFilter("projectionist"), "ota");
    assert.equal(nextLiveSourceFilter("ota"), "all");
  });

  it("keeps broadcast minors in labels", () => {
    assert.equal(channelNumberLabel(channels[1]), "3.1");
    assert.equal(channelNumberLabel(channels[0]), "2");
    assert.equal(channelSource({ id: "ota:x:9.1" }), "ota");
    assert.equal(guideChannelLabel({ numberDisplay: "6.2", number: 6, name: "WBBB-2" }), "6.2 WBBB-2");
  });

  it("normalizes antenna guide rows and live-broadcast bars", () => {
    const model = normalizeGuide({
      enabled: true,
      ready: true,
      generated_at: 1000,
      window_seconds: 3600,
      channels: [
        {
          ...channels[3],
          sort_key: [6, 2],
          affiliate: "ABC",
          programs: [{ title: "Live broadcast", start: 1000, stop: 4600, is_live_broadcast: true }],
        },
      ],
    });
    const row = model.channels[0];
    assert.equal(row.source, "ota");
    assert.equal(row.numberDisplay, "6.2");
    assert.deepEqual(row.sortKey, [6, 2]);
    assert.equal(row.affiliate, "ABC");
    assert.equal(row.programs[0].isLiveBroadcast, true);
  });
});
